//! Replays the traces of the Quint model (`quint/mppt/probe_and_track.qnt`). The fixtures come
//! from `scripts/quint_mppt.py`, and the same traces check the Python class.

use mppt_probe::{Config, ProbeAndTrack};

fn replay(name: &str, csv: &str) {
    let mut lines = csv.lines();
    assert_eq!(
        lines.next(),
        Some("initial,p0,p1,p2,track_step,min_duty,max_duty,th,samples,rescan")
    );
    let c = numbers(lines.next().unwrap());
    assert_eq!(lines.next(), Some("v_mv,i_ma,duty_u16"));
    let mut pt = ProbeAndTrack::new(Config {
        initial_duty: c[0],
        probes: [c[1], c[2], c[3]],
        track_step: c[4],
        min_duty: c[5],
        max_duty: c[6],
        restart_threshold: c[7],
        restart_samples: c[8],
        rescan_period: c[9].into(),
    });
    let mut rows = 0;
    for (n, line) in lines.enumerate() {
        let f = numbers(line);
        assert_eq!(pt.step(f[0], f[1]), f[2], "{name} row {n}");
        rows += 1;
    }
    assert!(rows >= 50, "{name}: fixture too short");
}

fn numbers(line: &str) -> Vec<u16> {
    line.split(',').map(|x| x.parse().unwrap()).collect()
}

#[test]
fn bench() {
    replay("bench", include_str!("fixtures/quint_probe_bench.csv"));
}

#[test]
fn fast_light_changes() {
    replay("fast", include_str!("fixtures/quint_probe_fast.csv"));
}

#[test]
fn arbitrary_readings() {
    replay("chaos", include_str!("fixtures/quint_probe_chaos.csv"));
}

#[test]
fn drifting_light() {
    replay("drift", include_str!("fixtures/quint_probe_drift.csv"));
}
