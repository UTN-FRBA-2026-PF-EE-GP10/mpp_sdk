//! Replays Python AEE traces: recorded bench runs and simulated scenarios.
//!
//! The expected duty is the unrounded Python duty in u16 counts.
//! The Rust duty is that value rounded to a whole count, on every row.

use mppt_aee::{AntExploreExploit, Config};

/// Half a count of rounding, plus the three decimals of the fixture.
const TOLERANCE: f64 = 0.501;

/// A file holds one or more traces. A `# name` line starts a new controller.
fn replay(cfg: Config, csv: &str) -> usize {
    let mut aee = AntExploreExploit::new(cfg);
    let (mut name, mut row, mut total) = ("", 0, 0);
    let mut worst: f64 = 0.0;
    for line in csv.lines().skip(1) {
        if let Some(rest) = line.strip_prefix("# ") {
            aee = AntExploreExploit::new(cfg);
            (name, row) = (rest, 0);
            continue;
        }
        let mut f = line.split(',');
        let mut next = || f.next().unwrap();
        let v: u16 = next().parse().unwrap();
        let i: u16 = next().parse().unwrap();
        let want: f64 = next().parse().unwrap();
        let got = aee.step(v, i);
        let error = (f64::from(got) - want).abs();
        assert!(
            error <= TOLERANCE,
            "{name} row {row}: V={v} I={i} got {got}, Python {want}"
        );
        worst = worst.max(error);
        row += 1;
        total += 1;
    }
    println!("{total} rows, biggest duty difference {worst:.3} counts");
    total
}

#[test]
fn bench_runs() {
    let rows = replay(Config::BENCH, include_str!("fixtures/aee_bench.csv"));
    assert!(rows > 5000, "fixture too short");
}

#[test]
fn simulated_bench_settings() {
    let rows = replay(Config::BENCH, include_str!("fixtures/aee_sim_bench.csv"));
    assert!(rows > 1000, "fixture too short");
}

#[test]
fn simulated_v2_settings() {
    let rows = replay(Config::BENCH_V2, include_str!("fixtures/aee_sim_v2.csv"));
    assert!(rows > 1000, "fixture too short");
}

#[test]
fn simulated_default_settings() {
    let rows = replay(
        Config::DEFAULT,
        include_str!("fixtures/aee_sim_default.csv"),
    );
    assert!(rows > 1000, "fixture too short");
}

#[test]
fn bad_config_does_not_panic() {
    let mut aee = AntExploreExploit::new(Config {
        min_duty: u64::MAX,
        max_duty: 0,
        memory_size: u8::MAX,
        restart_samples: 0,
        ..Config::BENCH
    });
    for k in 0..100u16 {
        aee.step(k, k);
    }
    assert_eq!(aee.duty(), 0);
}

#[test]
fn huge_track_step_stays_in_limits() {
    let mut aee = AntExploreExploit::new(Config {
        track_step: u64::MAX,
        ..Config::BENCH
    });
    finish_search(&mut aee, 20_000, 500);
    for k in 0..20u16 {
        let duty = aee.step(20_000 - 100 * k, 500 + 10 * k);
        assert!((MIN..=MAX).contains(&duty), "{duty}");
    }
    assert_eq!(aee.duty(), MAX);
}

/// The `BENCH` duty limits in counts. Both are half a count in exact math.
const MIN: u16 = 6553;
const MAX: u16 = 58981;

/// Feeds one reading until P&O tracks.
fn finish_search(aee: &mut AntExploreExploit, v: u16, i: u16) {
    for _ in 0..100 {
        if !aee.searching() {
            return;
        }
        aee.step(v, i);
    }
    panic!("the search did not end");
}

/// Feeds one reading until the duty changes, past the wait after a big jump.
fn next_duty(aee: &mut AntExploreExploit, v: u16, i: u16) -> u16 {
    let before = aee.duty();
    let duty = aee.step(v, i);
    if duty != before { duty } else { aee.step(v, i) }
}

/// Tracks at a steady reading, then changes the light until a new search starts.
fn restart(aee: &mut AntExploreExploit, v: u16, i: u16, new_i: u16) {
    finish_search(aee, v, i);
    for _ in 0..5 {
        aee.step(v, i);
    }
    aee.step(v, new_i);
    aee.step(v, new_i);
    assert!(aee.searching());
}

#[test]
fn tracker_stays_in_both_duty_limits() {
    let mut aee = AntExploreExploit::new(Config {
        track_step: mppt_aee::duty_ppm(70_000),
        restart_threshold: 0,
        ..Config::BENCH
    });
    finish_search(&mut aee, 20_000, 500);
    // Power up with voltage down pushes the duty up. With voltage up, down.
    for (end, rising) in [(MAX, false), (MIN, true)] {
        for k in 0..30u16 {
            let v = if rising {
                10_000 + 100 * k
            } else {
                20_000 - 100 * k
            };
            let i = if rising { 500 + 10 * k } else { 600 + 20 * k };
            let duty = aee.step(v, i);
            assert!((MIN..=MAX).contains(&duty), "{duty}");
        }
        assert_eq!(aee.duty(), end);
    }
}

#[test]
fn unsettled_light_is_waited_for_ten_steps_only() {
    let mut aee = AntExploreExploit::new(Config {
        memory_size: 0,
        ..Config::BENCH
    });
    restart(&mut aee, 20_000, 500, 100);
    let held = aee.duty();
    for k in 1..10u16 {
        assert_eq!(aee.step(20_000, 100 + 100 * (k % 2)), held, "step {k}");
    }
    assert_eq!(aee.step(20_000, 100), MAX);
}

#[test]
fn recalled_voltage_gets_two_more_tries() {
    let mut aee = AntExploreExploit::new(Config {
        track_step: mppt_aee::duty_ppm(100_000),
        ..Config::BENCH
    });
    restart(&mut aee, 20_000, 500, 200);
    // Settles well above the remembered 20 V, then the remembered duty is tried.
    aee.step(30_000, 133);
    let recalled = aee.duty();
    // Far below 20 V with less power: two interpolated duties, then the duty limits.
    for attempt in 1..=2 {
        let duty = next_duty(&mut aee, 10_000, 100);
        assert!(
            duty != MAX && duty != MIN,
            "try {attempt} from {recalled}: {duty}"
        );
    }
    assert_eq!(next_duty(&mut aee, 10_000, 100), MAX);
}

#[test]
fn peak_remembered_in_the_dark_is_not_accepted() {
    // The first reading after the restart is twice the old power, so the old peak is stored.
    // Then the light is 100 times brighter than that peak.
    for (later_i, accepted) in [(500, true), (50_000, false)] {
        let mut aee = AntExploreExploit::new(Config::BENCH);
        restart(&mut aee, 20_000, 500, 1_000);
        aee.step(20_000, later_i);
        aee.step(20_000, later_i);
        aee.step(20_000, later_i);
        assert_eq!(!aee.searching(), accepted, "{later_i} mA");
    }
}
