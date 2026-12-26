//! Replays the P&O traces of the Quint model (`quint/mppt`). The fixtures come
//! from `scripts/quint_mppt.py`, and the same traces check the Python class.

use mppt_po::{Config, PerturbAndObserve};

fn replay(name: &str, csv: &str) {
    let mut lines = csv.lines();
    assert_eq!(lines.next(), Some("step,min_duty,max_duty,initial_duty"));
    let cfg = numbers(lines.next().unwrap());
    assert_eq!(lines.next(), Some("v_mv,i_ma,duty_u16"));
    let mut po = PerturbAndObserve::new(Config {
        step: cfg[0],
        min_duty: cfg[1],
        max_duty: cfg[2],
        initial_duty: cfg[3],
    });
    let mut rows = 0;
    for (n, line) in lines.enumerate() {
        let f = numbers(line);
        assert_eq!(po.step(f[0], f[1]), f[2], "{name} row {n}");
        rows += 1;
    }
    assert!(rows >= 50, "{name}: fixture too short");
}

fn numbers(line: &str) -> Vec<u16> {
    line.split(',').map(|x| x.parse().unwrap()).collect()
}

#[test]
fn panel() {
    replay("panel", include_str!("fixtures/quint_local_panel.csv"));
}

#[test]
fn wide_step_hits_the_limits() {
    replay("wide", include_str!("fixtures/quint_local_wide.csv"));
}

#[test]
fn arbitrary_readings() {
    replay("chaos", include_str!("fixtures/quint_local_chaos.csv"));
}

#[test]
fn drifting_light() {
    replay("drift", include_str!("fixtures/quint_local_drift.csv"));
}
