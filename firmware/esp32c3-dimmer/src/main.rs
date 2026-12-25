//! Phase-control firmware for the 220 Vac halogen dimmer.
//!
//! - ZC (GPIO3): H11AA1 output with the internal pull-up. It is low while the
//!   mains voltage is high and pulses high around every zero crossing, so the
//!   middle of each pulse is the true zero crossing.
//! - FIRE (GPIO4): drives the MOC3052 LED through Q1. High fires the TRIAC.
//!
//! Safety behaviour:
//! - The lamp is off at every boot, and the level is never stored.
//! - Firing needs `LOCK_HALF_CYCLES` consecutive valid zero crossings. Any
//!   invalid or missing crossing stops firing until the lock is regained.
//! - A firing pulse is skipped rather than sent late, so a delayed pulse can
//!   never spill into the next half-cycle.
//! - Exposure limit: the time the lamp is commanded on fills a leaky bucket
//!   (`dimmer_link::exposure`). When it is full the lamp is forced off and
//!   on-commands are refused until it has cooled and the host sent an explicit
//!   OFF. It is RAM only, so a reset clears it (the lamp is off at boot anyway).
//!
//! Control is over I2C from the Pico (slave at `I2C_ADDRESS`) only. If valid I2C
//! commands stop, the lamp goes off (deadman).
//!
//! The Wi-Fi update code (`ota`) is switched off, so the radio never starts.

mod i2c_slave;
mod ota;

use std::ffi::c_void;
use std::ptr;
use std::sync::atomic::{AtomicBool, AtomicPtr, AtomicU32, AtomicU8, Ordering::Relaxed};
use std::sync::Mutex;
use std::thread;
use std::time::Duration;

use anyhow::Result;
use dimmer_link::interlock::{Interlock, CONFIRM_DEADLINE_MS};
use dimmer_link::ramp::ramp_step;
use dimmer_link::slave::{applied_alpha, command_timed_out};
use dimmer_link::{
    alpha_to_fraction, decode_command, encode_status, exposure::Exposure, flags, limit_fraction,
    Command, Status, ALPHA_OFF, COMMAND_LEN, COMMAND_TIMEOUT_MS, FRACTION_FULL, FRACTION_OFF,
    I2C_ADDRESS, PROTOCOL_VERSION,
};
use esp_idf_svc::sys::{self, esp};
use i2c_slave::{Event, I2cSlave};
use log::info;

const ZC_GPIO: i32 = 3;
const FIRE_GPIO: i32 = 4;
/// SuperMini blue LED (active low): flashes on I2C traffic, so a live link shows without a
/// USB cable.
const LED_GPIO: i32 = 8;

/// Accepted ZC pulse width (µs). On the first board the H11AA1 switches very close to
/// zero and the pulses are only 30–100 µs wide (the design estimate was 2.2 ms).
const ZC_WIDTH_US: (u32, u32) = (10, 5_000);
/// Accepted half-period between zero crossings (µs): 40 to 62.5 Hz mains.
const HALF_PERIOD_US: (u32, u32) = (8_000, 12_500);
/// A pulse dropped as stray this close after the accepted one (µs) puts the accepted one in
/// doubt: a stray at least a shortest half-period after a crossing is this close to the next.
const STRAY_TAIL_US: u32 = 2_500;
/// A half-period that differs from the one before by more than this gets no shot (µs): one
/// of the two ends on a pulse that was not a zero crossing. Mains jitter is far below it.
const HALF_STEP_US: u32 = 1_000;
/// Consecutive valid half-cycles needed before firing.
const LOCK_HALF_CYCLES: u32 = 8;
/// The ZC level is sampled this many times, `ZC_SAMPLE_US` apart, after every edge;
/// the majority decides the level, so short noise spikes are ignored.
const ZC_SAMPLES: u32 = 4;
const ZC_SAMPLE_US: u32 = 2;
/// No ZC edge for this long means mains is gone (µs).
const ZC_TIMEOUT_US: u32 = 30_000;

/// Earliest firing after the zero crossing (µs). The crossing is only known
/// when the ZC pulse ends; this also leaves margin for a wider pulse on another board.
const MIN_DELAY_US: u32 = 1_400;
/// Latest firing, measured back from the next zero crossing (µs).
const MIN_TAIL_US: u32 = 1_500;
/// Lamp power in percent at the earliest accepted angle (`ALPHA_MIN_APPLIED`, 30 degrees).
/// Percent of a resistive load; a halogen lamp takes more (see `ALPHA_MIN_APPLIED`).
const CAP_PERCENT: u32 = 97;
/// A pulse that would start later than this before the next crossing is dropped (µs).
const LATE_LIMIT_US: u32 = 1_000;
/// MOC3052 LED pulse length (µs).
const FIRE_PULSE_US: u32 = 150;

// Firing delay as a fraction of the half-period, 0..=65536 (constants from dimmer-link).
// `FRACTION_OFF` never fires; `FRACTION_FULL` keeps FIRE high while locked.
static FRACTION: AtomicU32 = AtomicU32::new(FRACTION_OFF);
/// Fraction the ZC interrupt fires with now: the soft start between off and `FRACTION`.
static RAMP: AtomicU32 = AtomicU32::new(FRACTION_OFF);
static LEVEL: AtomicU32 = AtomicU32::new(0);
/// Exposure limiter. The lock is only held for short non-blocking work, never across a
/// blocking call.
static EXPOSURE: Mutex<Exposure> = Mutex::new(Exposure::new());

/// Lamp against radio. Lock it after `EXPOSURE`, never before.
static RADIO: Mutex<Interlock> = Mutex::new(Interlock::new());

/// Set by the first valid I2C `SetAlpha`; from then on the deadman is armed.
static ARMED: AtomicBool = AtomicBool::new(false);
/// Lamp was switched off by the deadman, until the next valid `SetAlpha`.
static TIMED_OUT: AtomicBool = AtomicBool::new(false);
/// Milliseconds clock (wrapping) at the last valid `SetAlpha`.
static LAST_COMMAND_MS: AtomicU32 = AtomicU32::new(0);
/// Rejected I2C frames (wraps).
static BAD_FRAMES: AtomicU8 = AtomicU8::new(0);
/// Time of the last I2C write or read, in microseconds. The LED flashes after each one.
static LAST_I2C_US: AtomicU32 = AtomicU32::new(0);

// Zero-cross state. Written only by the ZC interrupt (and reset by the watchdog).
static RISE_US: AtomicU32 = AtomicU32::new(0);
/// Accepted (debounced) ZC level.
static ZC_HIGH: AtomicBool = AtomicBool::new(false);
static LAST_ZERO_US: AtomicU32 = AtomicU32::new(0);
static HALF_US: AtomicU32 = AtomicU32::new(0);
static WIDTH_US: AtomicU32 = AtomicU32::new(0);
static GOOD: AtomicU32 = AtomicU32::new(0);
static EDGES: AtomicU32 = AtomicU32::new(0);
/// Pulses at least `ZC_WIDTH_US.0` wide: real zero-cross pulses, not probe glitches.
static PULSES: AtomicU32 = AtomicU32::new(0);
static LAST_PULSE_US: AtomicU32 = AtomicU32::new(0);
/// Edges whose level did not change after sampling (noise) and pulses rejected as invalid.
static NOISE: AtomicU32 = AtomicU32::new(0);
static INVALID: AtomicU32 = AtomicU32::new(0);
static MISSED: AtomicU32 = AtomicU32::new(0);
/// Plausible pulses dropped because they came too soon after the last zero crossing.
static STRAY: AtomicU32 = AtomicU32::new(0);
/// Extremes over the current one-second window, reset by the main loop.
static WIN_WIDTH: (AtomicU32, AtomicU32) = (AtomicU32::new(u32::MAX), AtomicU32::new(0));
static WIN_HALF: (AtomicU32, AtomicU32) = (AtomicU32::new(u32::MAX), AtomicU32::new(0));
/// Last completed one-second window, as a JSON fragment for the status log.
static ZC_STATS: std::sync::Mutex<String> = std::sync::Mutex::new(String::new());
static FIRED: AtomicU32 = AtomicU32::new(0);
static SKIPPED: AtomicU32 = AtomicU32::new(0);

/// The zero crossing the pending firing timer belongs to. A callback that runs after a
/// newer crossing (a delayed esp_timer task) sees a mismatch and does not fire.
static TARGET_ZERO_US: AtomicU32 = AtomicU32::new(0);

static FIRE_TIMER: AtomicPtr<sys::esp_timer> = AtomicPtr::new(ptr::null_mut());

fn now_us() -> u32 {
    // Truncated to 32 bits; all arithmetic below is wrapping, so this wraps safely every 71 min.
    unsafe { sys::esp_timer_get_time() as u32 }
}

fn now_ms() -> u32 {
    (unsafe { sys::esp_timer_get_time() } / 1_000) as u32
}

fn fire(on: bool) {
    unsafe { sys::gpio_set_level(FIRE_GPIO, on as u32) };
}

fn led(on: bool) {
    unsafe { sys::gpio_set_level(LED_GPIO, !on as u32) };
}

fn locked() -> bool {
    GOOD.load(Relaxed) >= LOCK_HALF_CYCLES
}

/// Time since the last real zero-cross pulse. The clock is read after the pulse time, so a
/// pulse that lands in between cannot give a negative age that wraps to a huge one: that
/// made the watchdog unlock on healthy mains.
fn pulse_age_us() -> u32 {
    let last = LAST_PULSE_US.load(Relaxed);
    now_us().wrapping_sub(last)
}

/// Zero-cross pulses are arriving.
fn mains_present() -> bool {
    PULSES.load(Relaxed) > 0 && pulse_age_us() < ZC_TIMEOUT_US
}

/// Stops firing immediately and forgets the zero-cross lock.
fn unlock() {
    GOOD.store(0, Relaxed);
    RAMP.store(FRACTION_OFF, Relaxed);
    let timer = FIRE_TIMER.load(Relaxed);
    if !timer.is_null() {
        unsafe { sys::esp_timer_stop(timer) };
    }
    fire(false);
}

/// ZC edge interrupt.
unsafe extern "C" fn zc_isr(_: *mut c_void) {
    let now = now_us();
    EDGES.fetch_add(1, Relaxed);

    let mut ones = 0;
    for _ in 0..ZC_SAMPLES {
        ones += sys::gpio_get_level(ZC_GPIO) as u32;
        sys::esp_rom_delay_us(ZC_SAMPLE_US);
    }
    let high = 2 * ones > ZC_SAMPLES;
    if ZC_HIGH.swap(high, Relaxed) == high {
        // The level did not really change: a spike or a bounce on a slow edge.
        NOISE.fetch_add(1, Relaxed);
        return;
    }
    if high {
        RISE_US.store(now, Relaxed);
        return;
    }

    // Falling edge: the pulse just ended; its middle is the zero crossing.
    let width = now.wrapping_sub(RISE_US.load(Relaxed));
    WIN_WIDTH.0.fetch_min(width, Relaxed);
    WIN_WIDTH.1.fetch_max(width, Relaxed);
    if width < ZC_WIDTH_US.0 {
        // Too short to be a zero-cross pulse: switching noise on a slow edge. Ignore it.
        return;
    }
    let zero = RISE_US.load(Relaxed).wrapping_add(width / 2);
    // A pulse far too soon after the last zero crossing, while locked, is a stray one (a
    // spike on the mains with a plausible width). Drop it as noise: it must not move the
    // reference or the watchdog, and it must not cost the lock, as the next real pulse
    // then measures a normal half period from the last real crossing.
    let gap = zero.wrapping_sub(LAST_ZERO_US.load(Relaxed));
    if locked() && gap < HALF_PERIOD_US.0 {
        NOISE.fetch_add(1, Relaxed);
        STRAY.fetch_add(1, Relaxed);
        // So soon after the accepted pulse, the accepted one may be the stray and this one
        // the real crossing. The shot timed from it would fire far too early: cancel it.
        if gap < STRAY_TAIL_US {
            let timer = FIRE_TIMER.load(Relaxed);
            if !timer.is_null() {
                sys::esp_timer_stop(timer);
            }
        }
        return;
    }
    LAST_PULSE_US.store(now, Relaxed);
    PULSES.fetch_add(1, Relaxed);
    let half = zero.wrapping_sub(LAST_ZERO_US.swap(zero, Relaxed));
    WIDTH_US.store(width, Relaxed);
    WIN_HALF.0.fetch_min(half, Relaxed);
    WIN_HALF.1.fetch_max(half, Relaxed);

    // One missed pulse doubles the measured half-period. The zero crossing just seen is
    // still real, so keep the lock and use half of it.
    let in_range = |h: u32| (HALF_PERIOD_US.0..=HALF_PERIOD_US.1).contains(&h);
    let half = if locked() && !in_range(half) && in_range(half / 2) {
        MISSED.fetch_add(1, Relaxed);
        half / 2
    } else {
        half
    };
    let previous = HALF_US.swap(half, Relaxed);
    // A shot still pending here belongs to an old half-cycle. It would also make the next
    // `esp_timer_start_once` fail and then fire that shot at the old time.
    let timer = FIRE_TIMER.load(Relaxed);
    if !timer.is_null() {
        sys::esp_timer_stop(timer);
    }
    let valid = width <= ZC_WIDTH_US.1 && in_range(half);
    if !valid {
        INVALID.fetch_add(1, Relaxed);
        unlock();
        return;
    }
    let good = GOOD.load(Relaxed);
    if good < LOCK_HALF_CYCLES {
        GOOD.store(good + 1, Relaxed);
        fire(false);
        return;
    }

    let fraction = ramp_step(RAMP.load(Relaxed), FRACTION.load(Relaxed));
    RAMP.store(fraction, Relaxed);
    match fraction {
        FRACTION_OFF => fire(false),
        FRACTION_FULL => fire(true),
        fraction => {
            fire(false);
            let delay = ((fraction as u64 * half as u64) >> 16) as u32;
            let delay = delay.clamp(MIN_DELAY_US, half - MIN_TAIL_US);
            let elapsed = now.wrapping_sub(zero);
            // A stray pulse taken as a crossing makes this half-period look long, and a
            // late delay computed from it would land after the next real crossing.
            if half.abs_diff(previous) <= HALF_STEP_US && delay > elapsed + 100 {
                TARGET_ZERO_US.store(zero, Relaxed);
                sys::esp_timer_start_once(FIRE_TIMER.load(Relaxed), (delay - elapsed) as u64);
            } else {
                SKIPPED.fetch_add(1, Relaxed);
            }
        }
    }
}

/// Firing timer callback (esp_timer task, high priority).
unsafe extern "C" fn fire_cb(_: *mut c_void) {
    let zero = LAST_ZERO_US.load(Relaxed);
    let since_zero = now_us().wrapping_sub(zero);
    let half = HALF_US.load(Relaxed);
    let fraction = FRACTION.load(Relaxed);
    let stale = zero != TARGET_ZERO_US.load(Relaxed);
    if !locked()
        || fraction == FRACTION_OFF
        || stale
        || since_zero > half.saturating_sub(LATE_LIMIT_US)
    {
        SKIPPED.fetch_add(1, Relaxed);
        return;
    }
    fire(true);
    sys::esp_rom_delay_us(FIRE_PULSE_US);
    fire(false);
    FIRED.fetch_add(1, Relaxed);
}

/// Power fraction (0..=1) of a resistive load fired at angle `alpha` (radians).
fn power_at(alpha: f64) -> f64 {
    use std::f64::consts::PI;
    1.0 - alpha / PI + (2.0 * alpha).sin() / (2.0 * PI)
}

fn exposure() -> std::sync::MutexGuard<'static, Exposure> {
    // The state is plain data, so a poisoned lock is still usable.
    EXPOSURE.lock().unwrap_or_else(|e| e.into_inner())
}

fn radio() -> std::sync::MutexGuard<'static, Interlock> {
    RADIO.lock().unwrap_or_else(|e| e.into_inner())
}

/// True when the output is off and an update may start. From then on the lamp stays off.
fn begin_update() -> bool {
    // The same lock as `set_fraction`, so an on-command cannot slip between check and state.
    let _limiter = exposure();
    radio().begin_update(FRACTION.load(Relaxed) == FRACTION_OFF)
}

/// The one place that changes the firing fraction, for the host and for the
/// deadman and limiter. Returns false when an on-fraction was refused (the lamp is then off).
///
/// `explicit_off` is true only for an OFF the host asked for (I2C `SetAlpha(ALPHA_OFF)`). The deadman and the limiter's own forced off pass false: they must not
/// count as the acknowledgment that clears a trip.
fn set_fraction(percent: u32, fraction: u32, explicit_off: bool) -> bool {
    // The power cap comes first, so full on and early angles can never reach the stores,
    // the firing code or the status. The logged percent follows the cap.
    let limited = limit_fraction(fraction);
    let percent = if limited == fraction {
        percent
    } else {
        percent.min(CAP_PERCENT)
    };
    let fraction = limited;
    // The decision and the stores share one lock, so a trip in the main loop cannot slip
    // between them and leave the lamp on. `apply` first counts the time of the previous
    // state, so a short on-time between two loop ticks is not lost.
    let mut limiter = exposure();
    // An on-command while the radio is up stays off, and closes the update window.
    let (percent, fraction) = if fraction != FRACTION_OFF && !radio().lamp_request() {
        (0, FRACTION_OFF)
    } else {
        (percent, fraction)
    };
    let prev_on = FRACTION.load(Relaxed) != FRACTION_OFF;
    let applied = limiter.apply(now_ms(), prev_on, fraction != FRACTION_OFF, explicit_off);
    let (percent, fraction) = if applied {
        (percent, fraction)
    } else {
        (0, FRACTION_OFF)
    };
    LEVEL.store(percent, Relaxed);
    FRACTION.store(fraction, Relaxed);
    if fraction == FRACTION_OFF {
        // Also here, so an OFF and a new on command between two crossings still ramps.
        RAMP.store(FRACTION_OFF, Relaxed);
        fire(false);
    }
    applied
}

/// The fraction to report: where the soft start is now, and off at once after OFF.
fn firing_fraction() -> u32 {
    let (target, ramp) = (FRACTION.load(Relaxed), RAMP.load(Relaxed));
    if target == FRACTION_OFF || ramp == FRACTION_OFF {
        FRACTION_OFF
    } else {
        ramp.max(target)
    }
}

/// Sets the firing angle in 0.01 degree (the I2C unit): 0 = full on, 18000 = off.
fn set_alpha(alpha: u16) {
    let alpha_rad = alpha as f64 / ALPHA_OFF as f64 * std::f64::consts::PI;
    let percent = (power_at(alpha_rad) * 100.0).round().clamp(0.0, 100.0) as u32;
    // The reply to a refused command is the status frame, so the result is not needed here.
    set_fraction(percent, alpha_to_fraction(alpha), alpha >= ALPHA_OFF);
}

fn setup_gpio() -> Result<()> {
    unsafe {
        // FIRE first, as an output driven low, before anything else starts.
        esp!(sys::gpio_config(&sys::gpio_config_t {
            pin_bit_mask: 1 << FIRE_GPIO,
            mode: sys::gpio_mode_t_GPIO_MODE_OUTPUT,
            pull_up_en: sys::gpio_pullup_t_GPIO_PULLUP_DISABLE,
            pull_down_en: sys::gpio_pulldown_t_GPIO_PULLDOWN_ENABLE,
            intr_type: sys::gpio_int_type_t_GPIO_INTR_DISABLE,
        }))?;
        fire(false);

        esp!(sys::gpio_config(&sys::gpio_config_t {
            pin_bit_mask: 1 << LED_GPIO,
            mode: sys::gpio_mode_t_GPIO_MODE_OUTPUT,
            pull_up_en: sys::gpio_pullup_t_GPIO_PULLUP_DISABLE,
            pull_down_en: sys::gpio_pulldown_t_GPIO_PULLDOWN_DISABLE,
            intr_type: sys::gpio_int_type_t_GPIO_INTR_DISABLE,
        }))?;
        led(false);

        esp!(sys::gpio_config(&sys::gpio_config_t {
            pin_bit_mask: 1 << ZC_GPIO,
            mode: sys::gpio_mode_t_GPIO_MODE_INPUT,
            pull_up_en: sys::gpio_pullup_t_GPIO_PULLUP_ENABLE,
            pull_down_en: sys::gpio_pulldown_t_GPIO_PULLDOWN_DISABLE,
            intr_type: sys::gpio_int_type_t_GPIO_INTR_ANYEDGE,
        }))?;
        ZC_HIGH.store(sys::gpio_get_level(ZC_GPIO) == 1, Relaxed);

        let mut timer: sys::esp_timer_handle_t = ptr::null_mut();
        esp!(sys::esp_timer_create(
            &sys::esp_timer_create_args_t {
                callback: Some(fire_cb),
                arg: ptr::null_mut(),
                dispatch_method: sys::esp_timer_dispatch_t_ESP_TIMER_TASK,
                name: c"fire".as_ptr(),
                skip_unhandled_events: true,
            },
            &mut timer,
        ))?;
        FIRE_TIMER.store(timer, Relaxed);

        esp!(sys::gpio_install_isr_service(0))?;
        esp!(sys::gpio_isr_handler_add(
            ZC_GPIO,
            Some(zc_isr),
            ptr::null_mut()
        ))?;
    }
    Ok(())
}

fn status_json() -> String {
    let half = HALF_US.load(Relaxed);
    let mains = mains_present();
    let fraction = firing_fraction();
    let delay_us = match fraction {
        FRACTION_OFF | FRACTION_FULL => 0,
        f if mains && half >= HALF_PERIOD_US.0 => {
            (((f as u64 * half as u64) >> 16) as u32).clamp(MIN_DELAY_US, half - MIN_TAIL_US)
        }
        _ => 0,
    };
    let freq = if mains && half > 0 {
        500_000.0 / half as f32
    } else {
        0.0
    };
    let (tripped, budget_s) = {
        let limiter = exposure();
        (limiter.tripped(), limiter.budget_s())
    };
    format!(
        "{{\"tripped\":{tripped},\"budget_s\":{budget_s},\"level\":{},\"mains\":{},\"locked\":{},\"freq_hz\":{:.2},\"zc_width_us\":{},\"delay_us\":{},\"fired\":{},\"skipped\":{},{}}}",
        LEVEL.load(Relaxed),
        mains,
        mains && locked(),
        freq,
        if mains { WIDTH_US.load(Relaxed) } else { 0 },
        delay_us,
        FIRED.load(Relaxed),
        SKIPPED.load(Relaxed),
        match ZC_STATS.lock().unwrap().as_str() {
            "" => "\"zc\":null",
            stats => stats,
        },
    )
}

/// What the master reads after `RequestStatus`.
fn i2c_status() -> Status {
    let half = HALF_US.load(Relaxed);
    let mains = mains_present();
    let mut status_flags = 0;
    if mains {
        status_flags |= flags::MAINS;
    }
    if mains && locked() {
        status_flags |= flags::LOCKED;
    }
    if TIMED_OUT.load(Relaxed) {
        status_flags |= flags::TIMED_OUT;
    }
    let (tripped, budget_s) = {
        let limiter = exposure();
        (limiter.tripped(), limiter.budget_s())
    };
    if tripped {
        status_flags |= flags::TRIPPED;
    }
    Status {
        flags: status_flags,
        alpha_applied: applied_alpha(
            firing_fraction(),
            half,
            mains && locked(),
            MIN_DELAY_US,
            MIN_TAIL_US,
        ),
        freq_centi_hz: if mains && half > 0 {
            (50_000_000 / half).min(u16::MAX as u32) as u16
        } else {
            0
        },
        bad_frames: BAD_FRAMES.load(Relaxed),
        version: PROTOCOL_VERSION,
        budget_s,
    }
}

fn count_bad_frame() {
    BAD_FRAMES.fetch_add(1, Relaxed);
}

/// Receives command frames. The lamp deadman is not here but in the main loop, so a stalled
/// driver cannot keep the lamp on.
fn i2c_task(slave: I2cSlave) {
    loop {
        let event = slave.next();
        if event.is_some() {
            LAST_I2C_US.store(now_us(), Relaxed);
        }
        match event {
            Some(Event::Write {
                bytes,
                len: COMMAND_LEN,
            }) => match decode_command(&bytes) {
                Ok(Command::SetAlpha(alpha)) => {
                    set_alpha(alpha);
                    LAST_COMMAND_MS.store(now_ms(), Relaxed);
                    ARMED.store(true, Relaxed);
                    TIMED_OUT.store(false, Relaxed);
                }
                // The read that follows gets a fresh status.
                Ok(Command::RequestStatus) => {}
                Err(_) => count_bad_frame(),
            },
            Some(Event::Write { .. }) => count_bad_frame(),
            Some(Event::Read) => slave.reply(&encode_status(&i2c_status())),
            None => {}
        }
    }
}

fn main() -> Result<()> {
    esp_idf_svc::sys::link_patches();
    // Log with `info!`, never `println!`: without a USB host the USB serial console
    // returns an error, and `println!` panics on it (a reset loop on a phone charger).
    esp_idf_svc::log::EspLogger::initialize_default();

    setup_gpio()?;
    // Three quick flashes mark a boot, so repeated resets (a weak supply) are easy to see.
    for _ in 0..3 {
        led(true);
        thread::sleep(Duration::from_millis(80));
        led(false);
        thread::sleep(Duration::from_millis(120));
    }
    // Boot state: lamp off. Not a host OFF in any way that matters: nothing is tripped yet.
    set_fraction(0, FRACTION_OFF, true);

    // Both before the I2C task starts, so no on-command can get in ahead of them.
    radio().set_unconfirmed(ota::on_trial());
    let update_window = ota::wanted();
    if update_window {
        radio().open();
    }

    let slave = I2cSlave::new()?;
    thread::Builder::new()
        .stack_size(4096)
        .spawn(move || i2c_task(slave))?;
    info!("I2C slave at 0x{I2C_ADDRESS:02X} on IO6 (SDA) and IO7 (SCL)");
    if update_window {
        ota::spawn()?;
    }

    // Watchdog: losing the zero-cross signal stops firing within ZC_TIMEOUT_US.
    let mut last_print = 0u32;
    let mut last_window = 0u32;
    let mut was_tripped = false;
    let mut counts = [0u32; 6];
    // A hung main loop loses the deadman and the limiter: panic, and the reset boots to off.
    esp!(unsafe { sys::esp_task_wdt_add(ptr::null_mut()) })?;
    loop {
        unsafe { sys::esp_task_wdt_reset() };
        let now = now_us();
        // A new image that cannot take the next update is not kept.
        if radio().unconfirmed() && now_ms() >= CONFIRM_DEADLINE_MS {
            info!("new image not confirmed: rebooting into the old one");
            // SAFETY: never returns. An on-trial image never lit the lamp.
            unsafe { sys::esp_restart() };
        }
        // Judged on real pulses: noise edges alone must not keep the lock alive.
        if locked() && pulse_age_us() > ZC_TIMEOUT_US {
            unlock();
            info!("zero-cross lost: firing stopped");
        }
        // Deadman: here and not in the I2C task, so a stalled I2C driver cannot keep the lamp on.
        // Off sets FRACTION_OFF and drives FIRE low, which also releases full on.
        if command_timed_out(
            ARMED.load(Relaxed),
            LAST_COMMAND_MS.load(Relaxed),
            now_ms(),
            COMMAND_TIMEOUT_MS,
        ) && !TIMED_OUT.swap(true, Relaxed)
        {
            set_fraction(0, FRACTION_OFF, false);
            info!("no I2C command for {COMMAND_TIMEOUT_MS} ms: lamp off");
        }
        // Exposure limiter: the bucket follows the commanded state. While tripped the lamp is
        // forced off on every pass, not only at the trip, so a command that raced the trip
        // cannot leave it on.
        let tripped = {
            let mut limiter = exposure();
            limiter.tick(now_ms(), FRACTION.load(Relaxed) != FRACTION_OFF);
            limiter.tripped()
        };
        if tripped && FRACTION.load(Relaxed) != FRACTION_OFF {
            set_fraction(0, FRACTION_OFF, false);
        }
        if tripped != was_tripped {
            was_tripped = tripped;
            if tripped {
                info!("exposure limit reached: lamp forced off");
            } else {
                info!("exposure limit cleared");
            }
        }
        if now.wrapping_sub(last_window) >= 1_000_000 {
            last_window = now;
            let total = [
                EDGES.load(Relaxed),
                PULSES.load(Relaxed),
                NOISE.load(Relaxed),
                INVALID.load(Relaxed),
                MISSED.load(Relaxed),
                STRAY.load(Relaxed),
            ];
            let d: Vec<u32> = total
                .iter()
                .zip(counts)
                .map(|(t, c)| t.wrapping_sub(c))
                .collect();
            counts = total;
            let ext = |w: &(AtomicU32, AtomicU32)| {
                let (lo, hi) = (w.0.swap(u32::MAX, Relaxed), w.1.swap(0, Relaxed));
                if hi == 0 {
                    (0, 0)
                } else {
                    (lo, hi)
                }
            };
            let (w, h) = (ext(&WIN_WIDTH), ext(&WIN_HALF));
            *ZC_STATS.lock().unwrap() = format!(
                "\"zc\":{{\"edges\":{},\"pulses\":{},\"noise\":{},\"invalid\":{},\"missed\":{},\"stray\":{},\"width_min\":{},\"width_max\":{},\"half_min\":{},\"half_max\":{}}}",
                d[0], d[1], d[2], d[3], d[4], d[5], w.0, w.1, h.0, h.1
            );
        }
        // The LED flashes only after an I2C write or read, so a steady flicker shows a live link.
        led(now.wrapping_sub(LAST_I2C_US.load(Relaxed)) < 30_000);
        if now.wrapping_sub(last_print) > 2_000_000 {
            last_print = now;
            info!("{}", status_json());
        }
        thread::sleep(Duration::from_millis(10));
    }
}
