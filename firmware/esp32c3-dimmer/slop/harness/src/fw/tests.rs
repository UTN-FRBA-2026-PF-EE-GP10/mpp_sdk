//! Each test drives the firmware functions as the interrupts and tasks would.
use super::*;
use crate::sys::world;

/// The firmware state is global: one test at a time.
static SERIAL: Mutex<()> = Mutex::new(());

fn boot() -> std::sync::MutexGuard<'static, ()> {
    let guard = SERIAL.lock().unwrap_or_else(|e| e.into_inner());
    {
        let mut w = world();
        w.now_us = 0;
        w.timer_due = None;
        w.zc_high = false;
        w.rising.clear();
    }
    // Not null, as after `esp_timer_create`: the mock has one timer and ignores the handle.
    FIRE_TIMER.store(ptr::NonNull::dangling().as_ptr(), Relaxed);
    FRACTION.store(FRACTION_OFF, Relaxed);
    RAMP.store(FRACTION_OFF, Relaxed);
    *exposure() = Exposure::default();
    GOOD.store(0, Relaxed);
    ZC_HIGH.store(false, Relaxed);
    LAST_ZERO_US.store(0, Relaxed);
    HALF_US.store(0, Relaxed);
    TARGET_ZERO_US.store(0, Relaxed);
    guard
}

/// Move the clock to `t_us`, running the firing timer if it falls due on the way.
fn run_until(t_us: i64) {
    loop {
        let due = world().timer_due.filter(|d| *d <= t_us);
        let Some(due) = due else { break };
        {
            let mut w = world();
            w.now_us = due.max(w.now_us);
            w.timer_due = None;
        }
        unsafe { fire_cb(ptr::null_mut()) };
    }
    let mut w = world();
    w.now_us = t_us.max(w.now_us);
}

/// One 100 us zero-cross pulse centred on `zero_us`.
fn zc_pulse(zero_us: i64) {
    for (t, high) in [(zero_us - 50, true), (zero_us + 50, false)] {
        run_until(t);
        world().zc_high = high;
        unsafe { zc_isr(ptr::null_mut()) };
    }
}

/// Times of the gate pulses after `from_us`.
fn pulses_after(from_us: i64) -> Vec<i64> {
    let rising = &world().rising;
    rising
        .iter()
        .filter(|(t, pin)| *pin == FIRE_GPIO && *t > from_us)
        .map(|(t, _)| *t)
        .collect()
}

const HALF: i64 = 10_000;

/// Lock on a clean 50 Hz mains. Returns the time of the last crossing.
fn lock(crossings: i64) -> i64 {
    for n in 1..=crossings {
        zc_pulse(n * HALF);
    }
    crossings * HALF
}

#[test]
fn a_dim_command_fires_late_in_every_half_cycle() {
    let _guard = boot();
    set_alpha(17_000); // 170 degrees
    let last = lock(120);
    run_until(last + HALF - 1);
    let pulses = pulses_after(last);
    assert_eq!(pulses.len(), 1, "{pulses:?}");
    assert!((pulses[0] - last - 8_500).abs() <= 100, "{pulses:?}");
}

/// A stray pulse 8.2 ms after a crossing is taken as a crossing. The next half-cycle then
/// looks long, and its firing shot lands after the following real crossing.
#[test]
fn a_stray_pulse_never_makes_a_full_power_half_cycle() {
    let _guard = boot();
    set_alpha(17_000);
    let last = lock(120); // past the soft start
    zc_pulse(last + 8_200); // the stray
    let mut early = Vec::new();
    for n in 1..=8 {
        let zero = last + n * HALF;
        zc_pulse(zero);
        run_until(zero + 1_400);
        early.extend(pulses_after(zero).iter().map(|t| t - zero));
    }
    assert!(
        early.is_empty(),
        "gate pulse {early:?} us after a real crossing"
    );
    // And firing comes back.
    let end = last + 8 * HALF;
    run_until(end + HALF - 1);
    assert_eq!(pulses_after(end).len(), 1);
}

/// The esp_timer task runs late: the shot is still pending at the next crossing.
#[test]
fn a_late_shot_never_fires_into_the_next_half_cycle() {
    let _guard = boot();
    set_alpha(17_000);
    let last = lock(120);
    run_until(last);
    world().timer_due = Some(last + HALF + 300);
    zc_pulse(last + HALF);
    run_until(last + HALF + 1_400);
    assert_eq!(pulses_after(last + HALF), Vec::<i64>::new());
}

/// The zero-cross jitter of the board (a few tens of us) never costs a pulse.
#[test]
fn a_jittery_mains_still_fires_every_half_cycle() {
    let _guard = boot();
    set_alpha(9_000);
    let last = lock(120);
    let mut zero = last;
    for n in 0..50 {
        let next = zero + HALF + if n % 2 == 0 { 25 } else { -17 };
        zc_pulse(next);
        assert_eq!(pulses_after(zero).len(), 1, "half-cycle {n}");
        zero = next;
    }
}

fn wait_ms(ms: i64) {
    world().now_us += ms * 1_000;
}

/// The limiter tick of the main loop.
fn main_loop_tick() {
    let tripped = {
        let mut limiter = exposure();
        limiter.tick(now_ms(), FRACTION.load(Relaxed) != FRACTION_OFF);
        limiter.tripped()
    };
    if tripped && FRACTION.load(Relaxed) != FRACTION_OFF {
        set_fraction(0, FRACTION_OFF, false);
    }
}

fn lamp_on() -> bool {
    FRACTION.load(Relaxed) != FRACTION_OFF
}

/// Trip, OFF, then a host that keeps repeating "on" while the limiter cools down.
#[test]
fn a_repeated_on_after_a_trip_never_relights_by_itself() {
    let _guard = boot();
    set_alpha(9_000);
    wait_ms(120_000);
    main_loop_tick();
    assert!(!lamp_on() && exposure().tripped());
    set_alpha(ALPHA_OFF); // the host acknowledges the trip
    wait_ms(10_000);
    for _ in 0..200 {
        set_alpha(9_000); // the same angle, every 500 ms
        main_loop_tick();
        assert!(!lamp_on(), "relit at {} ms", now_ms());
        wait_ms(500);
    }
    // A new OFF, then on: the normal way back.
    set_alpha(ALPHA_OFF);
    set_alpha(9_000);
    assert!(lamp_on());
}
