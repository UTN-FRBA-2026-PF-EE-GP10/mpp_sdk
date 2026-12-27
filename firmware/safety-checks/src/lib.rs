//! Pure, dependency-free safety-cutoff arithmetic shared with
//! `mpp-firmware`'s curve tracer (`mode_curve_tracer.rs`). Extracted into
//! its own crate so it can be unit-tested with plain `cargo test`: the
//! firmware crate is `#![no_std]`/`#![no_main]`, forces the
//! `thumbv6m-none-eabi` target via its own `.cargo/config.toml`, and pulls
//! in ARM-only dependencies (`embassy-rp`, `cortex-m`) - none of which can
//! build for a host test target. This crate has none of those
//! constraints, so it defaults to the host target and supports `cargo
//! test` normally. `#![no_std]` is still asserted for non-test builds so
//! it stays safe to depend on from the `no_std` firmware crate.
#![cfg_attr(not(test), no_std)]

/// Safety cutoff: current. Bench-chosen envelope for the tracer load
/// (~23 V x 0.7 A), below the INA229's own 1 A full scale
/// (`ina229::I_MAX_MA`) so the sensor can still resolve a breach rather
/// than saturating at it.
pub const TRACER_I_MAX_MA: u16 = 700;

/// Safety cutoff: power, in milliwatts - the 23 V x 0.7 A envelope above.
///
/// This is dissipated **linearly in Q3** (TO-220, see
/// `mode_curve_tracer.rs`'s `TRACER_PWM_MAX`), not in a resistor, and a
/// sweep's worst case is the panel's own MPP since that is where V*I
/// peaks. Two panels in series at full sun is ~20 W
/// (`docs/general_information.md`), so this bounds the sweep below what
/// the array can deliver. Tolerable because a sweep is seconds, not
/// continuous - the ESP32-C3 reference device's `LESSONS.md` flags MOSFET
/// heating during repeated sweeps as a real effect on its own
/// (unheatsinked) build, so back-to-back sweeps at this limit want a
/// heatsink on Q3 and an eye on how hot it gets.
pub const TRACER_P_MAX_MW: u32 = 16_100;

/// True if `(v_mv, i_ma)` breaches either cutoff above. Moved here
/// verbatim from `CurveTracer::breach` - no behavior change, extraction
/// only.
pub fn breach(v_mv: u16, i_ma: u16) -> bool {
    let p_mw = v_mv as u32 * i_ma as u32 / 1000;
    i_ma > TRACER_I_MAX_MA || p_mw > TRACER_P_MAX_MW
}

/// Highest output voltage the gate may run at, whatever the input cutoff is:
/// the board's design limit.
pub const VOUT_CUTOFF_CEILING_MV: u16 = 40000;

/// Output cutoff for the configured voltage cutoff `vmax_mv`: the same value,
/// but never above the design limit.
pub fn vout_cutoff_mv(vmax_mv: u16) -> u16 {
    vmax_mv.min(VOUT_CUTOFF_CEILING_MV)
}

/// True if the output voltage must trip the cutoff. A saturated reading
/// (`adc_raw`) also trips: on `Low` jumpers the channel tops out near 27.5 V,
/// below the design limit, and the real voltage is then unknown.
pub fn vout_trips(v_out_mv: u16, adc_raw: u16, vmax_mv: u16) -> bool {
    adc_raw >= ADC_SATURATED_RAW || v_out_mv > vout_cutoff_mv(vmax_mv)
}

/// Below this input voltage the ADC error is too large to tell the ranges apart.
pub const RANGE_DETECT_MIN_MV: u16 = 5000;
/// A raw ADC code from here up is saturated: the real voltage is unknown.
pub const ADC_SATURATED_RAW: u16 = 4090;
/// Accepted error around a nominal divider ratio. The nominal ratios are far
/// enough apart that the accepted bands do not overlap.
const RANGE_DETECT_TOLERANCE_PCT: u32 = 10;

/// Which divider range the jumpers really have, from the INA229 bus voltage
/// against the `ADC_PWR` pin voltage of the same node.
///
/// `ratios_x100` holds the divider ratios in the order of the `0xC1` encoding
/// (Full, Mid, Low); the result uses the same encoding. `None` when the
/// reading cannot tell.
pub fn detect_divider_range(
    ina_mv: u16,
    adc_raw: u16,
    pin_mv: u16,
    ratios_x100: [u32; 3],
) -> Option<u8> {
    if ina_mv < RANGE_DETECT_MIN_MV || adc_raw >= ADC_SATURATED_RAW || pin_mv == 0 {
        return None;
    }
    let ratio_x100 = ina_mv as u32 * 100 / pin_mv as u32;
    ratios_x100
        .iter()
        .position(|&nominal| {
            ratio_x100.abs_diff(nominal) * 100 <= nominal * RANGE_DETECT_TOLERANCE_PCT
        })
        .map(|index| index as u8)
}

/// Gate-loop ticks (~1 ms each) without a new INA229 sample before the
/// sensor counts as stale.
pub const INA_STALE_TICKS: u32 = 50;

/// Follows the INA229 sample counter, one `tick` per gate-loop pass.
pub struct InaWatch {
    last_count: u32,
    stale_ticks: u32,
}

impl InaWatch {
    /// Starts stale: nothing has been measured until `count` moves.
    pub const fn new(count: u32) -> Self {
        Self {
            last_count: count,
            stale_ticks: INA_STALE_TICKS,
        }
    }

    /// Returns `true` while the sensor is stale.
    pub fn tick(&mut self, count: u32) -> bool {
        if count != self.last_count {
            self.last_count = count;
            self.stale_ticks = 0;
        } else {
            self.stale_ticks = self.stale_ticks.saturating_add(1);
        }
        self.stale_ticks >= INA_STALE_TICKS
    }
}

/// What drives the SEPIC gate on this tick.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Drive {
    Off,
    /// The duty the Pi commands.
    Host,
    /// The PowerSupply closed loop.
    Supply,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Gate {
    pub drive: Drive,
    /// The supply loop must start cold the next time it drives.
    pub restart_supply: bool,
}

pub fn gate(holds_panel: bool, tripped: bool, ina_stale: bool, supply_mode: bool) -> Gate {
    // A stale INA229 also blinds the current cutoff, in both modes.
    let drive = if holds_panel || tripped || ina_stale {
        Drive::Off
    } else if supply_mode {
        Drive::Supply
    } else {
        Drive::Host
    };
    Gate {
        drive,
        restart_supply: drive == Drive::Off,
    }
}

/// Why the on-board tracker stopped. The values are part of the SPI status
/// frame: `mpp_sdk/io/spi_mcu.py` names them.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
#[repr(u8)]
pub enum TrackerStop {
    NeverStarted = 0,
    Host = 1,
    LinkLost = 2,
    Cutoff = 3,
    SensorStale = 4,
    PanelTaken = 5,
    SupplyMode = 6,
    NoMeasurement = 7,
}

impl TrackerStop {
    /// Only a host duty takes over the gate. Every other stop sets it to 0.
    pub fn zeroes_duty(self) -> bool {
        self != TrackerStop::Host
    }
}

/// Periods without a measurement before the tracker gives up.
pub const TRACKER_MAX_MISSES: u8 = 3;

/// Counts the periods in a row without a measurement.
#[derive(Default)]
pub struct Misses(u8);

impl Misses {
    /// Call once per period. True when the tracker must stop.
    pub fn tick(&mut self, measured: bool) -> bool {
        self.0 = if measured {
            0
        } else {
            self.0.saturating_add(1)
        };
        self.0 >= TRACKER_MAX_MISSES
    }
}

/// A tracker may only run while the gate follows `DUTY`. The reason to stop it
/// when [`gate`] takes the gate away, in the same order of priority.
pub fn tracker_stop(
    holds_panel: bool,
    tripped: bool,
    ina_stale: bool,
    supply_mode: bool,
) -> Option<TrackerStop> {
    if holds_panel {
        Some(TrackerStop::PanelTaken)
    } else if tripped {
        Some(TrackerStop::Cutoff)
    } else if ina_stale {
        Some(TrackerStop::SensorStale)
    } else if supply_mode {
        Some(TrackerStop::SupplyMode)
    } else {
        None
    }
}

/// Current fields of the telemetry frame from hundredths of a mA: whole mA, and
/// the rest (0..=99) with an odd parity bit on top. Firmware that does not send
/// the rest leaves the byte at 0, which has even parity.
pub fn current_fields(cma: u32) -> (u16, u8) {
    let ma = (cma / 100).min(u16::MAX as u32) as u16;
    let rest = (cma % 100) as u8;
    let parity = if rest.count_ones().is_multiple_of(2) {
        0x80
    } else {
        0
    };
    (ma, rest | parity)
}

/// Mean of `n` current samples in hundredths of a mA, rounded to whole mA.
pub fn mean_ma(sum_cma: u32, n: u32) -> u16 {
    ((sum_cma / n + 50) / 100).min(u16::MAX as u32) as u16
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn current_fields_split_and_parity() {
        assert_eq!(current_fields(4912), (49, 12 | 0x80));
        assert_eq!(current_fields(4913), (49, 13));
        assert_eq!(current_fields(0), (0, 0x80));
        for cma in 0..100 {
            assert_eq!(current_fields(cma).1.count_ones() % 2, 1);
        }
    }

    #[test]
    fn mean_ma_rounds_to_nearest() {
        assert_eq!(mean_ma(4 * 3149, 4), 31);
        assert_eq!(mean_ma(4 * 3150, 4), 32);
    }

    #[test]
    fn tracker_runs_only_while_the_host_duty_drives_the_gate() {
        for bits in 0..16u8 {
            let [panel, tripped, stale, supply] = [1, 2, 4, 8].map(|bit| bits & bit != 0);
            let drives = gate(panel, tripped, stale, supply).drive == Drive::Host;
            assert_eq!(
                tracker_stop(panel, tripped, stale, supply).is_none(),
                drives,
                "{bits:04b}"
            );
        }
    }

    #[test]
    fn only_a_host_duty_keeps_the_duty() {
        use TrackerStop::*;
        assert!(!Host.zeroes_duty());
        for stop in [
            LinkLost,
            Cutoff,
            SensorStale,
            PanelTaken,
            SupplyMode,
            NoMeasurement,
        ] {
            assert!(stop.zeroes_duty(), "{stop:?}");
        }
    }

    #[test]
    fn three_missed_measurements_in_a_row_stop_the_tracker() {
        let mut misses = Misses::default();
        let seen = [false, false, true, false, false, false].map(|m| misses.tick(m));
        assert_eq!(seen, [false, false, false, false, false, true]);
    }

    #[test]
    fn under_both_thresholds_does_not_breach() {
        assert!(!breach(20_000, 500));
    }

    #[test]
    fn current_at_threshold_does_not_breach() {
        assert!(!breach(1_000, TRACER_I_MAX_MA));
    }

    #[test]
    fn current_just_over_threshold_breaches() {
        assert!(breach(1_000, TRACER_I_MAX_MA + 1));
    }

    #[test]
    fn power_at_threshold_does_not_breach() {
        // v_mv * i_ma / 1000 == TRACER_P_MAX_MW exactly, current alone
        // under its own limit.
        let i_ma = 500u16;
        let v_mv = 32_200u16;
        assert_eq!(v_mv as u32 * i_ma as u32 / 1000, TRACER_P_MAX_MW);
        assert!(!breach(v_mv, i_ma));
    }

    #[test]
    fn power_just_over_threshold_breaches_even_under_current_limit() {
        // 32_201 mV still truncates to exactly 16_100 mW, so use 32_202
        // to cross the integer-arithmetic boundary by one reported mW.
        let i_ma = 500u16;
        let v_mv = 32_202u16;
        assert!(v_mv as u32 * i_ma as u32 / 1000 > TRACER_P_MAX_MW);
        assert!(i_ma <= TRACER_I_MAX_MA);
        assert!(breach(v_mv, i_ma));
    }

    #[test]
    fn vout_cutoff_stays_at_the_design_limit() {
        assert!(!vout_trips(40_000, 0, 45_000));
        assert!(vout_trips(40_001, 0, 45_000));
        assert!(vout_trips(40_001, 0, u16::MAX));
    }

    #[test]
    fn vout_cutoff_follows_a_tighter_limit() {
        assert!(!vout_trips(20_000, 0, 20_000));
        assert!(vout_trips(20_001, 0, 20_000));
        // Low jumpers: the reading tops out under the limit.
        assert!(!vout_trips(27_500, 4089, 45_000));
        assert!(vout_trips(27_500, 4090, 45_000));
    }

    const RATIOS: [u32; 3] = [2_350, 1_600, 850];

    #[test]
    fn each_divider_ratio_is_detected() {
        for (pin_mv, range) in [(1_000, 0), (1_469, 1), (2_765, 2)] {
            assert_eq!(
                detect_divider_range(23_500, 2_000, pin_mv, RATIOS),
                Some(range)
            );
        }
    }

    #[test]
    fn an_unusable_reading_detects_nothing() {
        // Ratio between two bands, input too low, ADC saturated, no pin voltage.
        for (ina_mv, raw, pin_mv) in [
            (12_000, 2_000, 1_000),
            (4_999, 700, 588),
            (52_000, 4_095, 3_237),
            (20_000, 0, 0),
        ] {
            assert_eq!(detect_divider_range(ina_mv, raw, pin_mv, RATIOS), None);
        }
    }

    #[test]
    fn zero_current_never_breaches() {
        assert!(!breach(u16::MAX, 0));
    }

    #[test]
    fn max_inputs_do_not_overflow() {
        // v_mv and i_ma are both u16; the u32 intermediate product must
        // not overflow (65535 * 65535 fits in u32, but this pins that
        // assumption so a future type change gets caught here).
        let _ = breach(u16::MAX, u16::MAX);
    }

    #[test]
    fn a_stale_sensor_stops_the_supply_loop() {
        assert_eq!(gate(false, false, true, true).drive, Drive::Off);
    }

    #[test]
    fn the_supply_loop_restarts_after_any_gate_hold() {
        // Else it comes back at the duty it had wound up to.
        assert!(gate(false, true, false, true).restart_supply);
        assert!(gate(false, false, true, true).restart_supply);
        assert!(!gate(false, false, false, true).restart_supply);
    }

    #[test]
    fn the_gate_is_held_until_the_first_sample() {
        let mut watch = InaWatch::new(0);
        assert!(watch.tick(0));
        assert!(!watch.tick(1));
    }
}
