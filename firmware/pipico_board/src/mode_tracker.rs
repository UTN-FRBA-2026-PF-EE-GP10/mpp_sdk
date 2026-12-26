//! On-board tracker: the Pico runs the AEE loop and the host only watches.
//!
//! The host starts it over SPI and must keep the link alive. It stops on a
//! duty frame from the host, a lost link, or when the gate loop takes the
//! gate away, and it never restarts by itself.
//!
//! All tasks share one cooperative executor, so a step cannot be cut in two
//! by a stop.

use core::cell::Cell;

use critical_section::Mutex;
use embassy_time::{Duration, Ticker};
use mppt_aee::{AntExploreExploit, Config, duty_ppm};
use portable_atomic::Ordering;
use safety_checks::{Misses, TrackerStop, tracker_stop};

use crate::{
    CUTOFF_TRIPPED, DUTY, FIRMWARE_MODE, FirmwareMode, MEAS_I_MA, MEAS_TRIGGER_COUNT, MEAS_V_MV,
    MEASURED_TRIGGER, RELAY_ENGAGED, TRACER_ACTIVE, request_measurement,
};

/// The control period of the host loop, so the bench settings keep their
/// meaning.
const PERIOD: Duration = Duration::from_millis(100);

/// The last step, for the status frame.
#[derive(Clone, Copy)]
pub struct TrackerReply {
    /// Counts the steps of this run, wrapping. 0 before the first one.
    pub seq: u8,
    /// Bit 0 running, bit 1 searching, bits 2-4 the [`TrackerStop`] reason.
    pub flags: u8,
    /// Duty commanded after the measurement.
    pub duty: u16,
    pub v_mv: u16,
    pub i_ma: u16,
}

const RUNNING: u8 = 0b01;
const SEARCHING: u8 = 0b10;

struct Run {
    aee: AntExploreExploit,
    trigger: u32,
    misses: Misses,
}

struct State {
    run: Option<Run>,
    reply: TrackerReply,
}

static STATE: Mutex<Cell<Option<State>>> = Mutex::new(Cell::new(None));

const IDLE: TrackerReply = TrackerReply {
    seq: 0,
    flags: 0,
    duty: 0,
    v_mv: 0,
    i_ma: 0,
};

fn with_state<R>(f: impl FnOnce(&mut State) -> R) -> R {
    critical_section::with(|cs| {
        let cell = STATE.borrow(cs);
        let mut state = cell.take().unwrap_or(State {
            run: None,
            reply: IDLE,
        });
        let result = f(&mut state);
        cell.set(Some(state));
        result
    })
}

/// Commands `duty` and returns the trigger of its measurement.
fn command(duty: u16) -> u32 {
    DUTY.store(duty, Ordering::Relaxed);
    request_measurement();
    MEAS_TRIGGER_COUNT.load(Ordering::Relaxed)
}

/// Bit of the start value that asks for `Config::BENCH_V2`. Older firmware
/// refuses such a value, so the host never gets the other version by mistake.
const START_V2: u16 = 0x8000;

/// Starts a run at `permille / 1000` duty. False when the gate cannot follow
/// it now. A start while running changes nothing, so the host can repeat it.
pub fn start(value: u16) -> bool {
    let v2 = value & START_V2 != 0;
    let permille = value & !START_V2;
    let holds_panel =
        TRACER_ACTIVE.load(Ordering::Relaxed) || RELAY_ENGAGED.load(Ordering::Relaxed);
    let supply =
        FirmwareMode::from_u8(FIRMWARE_MODE.load(Ordering::Relaxed)) == FirmwareMode::PowerSupply;
    // A stale sensor is left to the gate loop, which stops the run in 1 ms.
    if tracker_stop(
        holds_panel,
        CUTOFF_TRIPPED.load(Ordering::Relaxed),
        false,
        supply,
    )
    .is_some()
        || permille > 1000
    {
        return false;
    }
    with_state(|state| {
        if state.run.is_some() {
            return;
        }
        let mut config = if v2 { Config::BENCH_V2 } else { Config::BENCH };
        config.initial_duty = duty_ppm(u32::from(permille) * 1000);
        let aee = AntExploreExploit::new(config);
        let duty = aee.duty();
        state.reply = TrackerReply {
            flags: RUNNING | SEARCHING,
            duty,
            ..IDLE
        };
        state.run = Some(Run {
            aee,
            trigger: command(duty),
            misses: Misses::default(),
        });
        defmt::info!("tracker: started at {} permille, v2 {}", permille, v2);
    });
    true
}

/// Ends the run, if there is one. The gate goes to 0 unless the host is about
/// to set its own duty.
pub fn stop(reason: TrackerStop) {
    with_state(|state| {
        if state.run.take().is_none() {
            return;
        }
        if reason.zeroes_duty() {
            DUTY.store(0, Ordering::Relaxed);
        }
        state.reply.flags = (reason as u8) << 2;
        defmt::info!("tracker: stopped, reason {}", reason as u8);
    });
}

pub fn reply() -> TrackerReply {
    with_state(|state| state.reply)
}

fn step() {
    let lost = with_state(|state| {
        let Some(run) = state.run.as_mut() else {
            return false;
        };
        let measured = MEASURED_TRIGGER.load(Ordering::Relaxed) == run.trigger;
        let give_up = run.misses.tick(measured);
        if !measured {
            return give_up;
        }
        let v_mv = MEAS_V_MV.load(Ordering::Relaxed);
        let i_ma = MEAS_I_MA.load(Ordering::Relaxed);
        let duty = run.aee.step(v_mv, i_ma);
        run.trigger = command(duty);
        let searching = if run.aee.searching() { SEARCHING } else { 0 };
        state.reply = TrackerReply {
            seq: state.reply.seq.wrapping_add(1),
            flags: RUNNING | searching,
            duty,
            v_mv,
            i_ma,
        };
        false
    });
    if lost {
        stop(TrackerStop::NoMeasurement);
    }
}

#[embassy_executor::task]
pub async fn tracker_task() {
    let mut ticker = Ticker::every(PERIOD);
    loop {
        ticker.next().await;
        step();
    }
}
