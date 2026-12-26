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
