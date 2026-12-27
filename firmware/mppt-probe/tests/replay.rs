//! Replays Python traces of `ProbeAndTrack` on simulated shaded strings.
//! Equality is exact: duties are whole u16 counts and powers are whole mV * mA.

use mppt_probe::{Config, ProbeAndTrack};

/// A file holds one or more traces. A `# name` line starts a new controller.
/// Returns the number of rows and of searches that began after a tracking phase.
fn replay(cfg: Config, csv: &str) -> (usize, usize) {
    let mut pt = ProbeAndTrack::new(cfg);
    let (mut name, mut row, mut total, mut restarts) = ("", 0, 0, 0);
    for line in csv.lines().skip(1) {
        if let Some(rest) = line.strip_prefix("# ") {
            pt = ProbeAndTrack::new(cfg);
            (name, row) = (rest, 0);
            continue;
        }
        let f: Vec<u16> = line.split(',').map(|x| x.parse().unwrap()).collect();
        let tracked = !pt.searching();
        assert_eq!(pt.step(f[0], f[1]), f[2], "{name} row {row}");
        restarts += usize::from(tracked && pt.searching());
        row += 1;
        total += 1;
    }
    (total, restarts)
}

fn check(cfg: Config, csv: &str) {
    let (rows, restarts) = replay(cfg, csv);
    assert!(rows > 1000, "fixture too short");
    assert!(restarts > 5, "too few restarts: {restarts}");
}

#[test]
fn simulated_bench_settings() {
    check(Config::BENCH, include_str!("fixtures/probe_sim_bench.csv"));
}

#[test]
fn simulated_default_settings() {
    check(
        Config::DEFAULT,
        include_str!("fixtures/probe_sim_default.csv"),
    );
}

#[test]
fn simulated_periodic_search() {
    let cfg = Config {
        rescan_period: 25,
        ..Config::BENCH
    };
    check(cfg, include_str!("fixtures/probe_sim_rescan.csv"));
}

#[test]
fn bad_config_does_not_panic() {
    let mut pt = ProbeAndTrack::new(Config {
        initial_duty: 100,
        min_duty: 200,
        max_duty: 50,
        restart_samples: 0,
        ..Config::BENCH
    });
    for _ in 0..20 {
        assert_eq!(pt.step(u16::MAX, u16::MAX), 50);
    }
}
