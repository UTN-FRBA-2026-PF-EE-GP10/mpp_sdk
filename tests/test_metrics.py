"""Unit tests for the preliminary MPPT metrics."""

import numpy as np
import pytest

from mpp_sdk import metrics

# ------------------------------------------------------------------
# Validation
# ------------------------------------------------------------------


def test_empty_power_raises():
    with pytest.raises(ValueError):
        metrics.tracking_efficiency([], 10.0)


def test_nonpositive_pmpp_raises():
    with pytest.raises(ValueError):
        metrics.tracking_efficiency([1.0, 2.0], 0.0)


# ------------------------------------------------------------------
# tracking / final efficiency
# ------------------------------------------------------------------


def test_tracking_efficiency_perfect():
    p = [10.0] * 50
    assert metrics.tracking_efficiency(p, 10.0) == pytest.approx(1.0)


def test_tracking_efficiency_includes_transient():
    # ramps 0→10 then holds 10; mean < 10 so η < 1
    p = list(np.linspace(0, 10, 50)) + [10.0] * 50
    eta = metrics.tracking_efficiency(p, 10.0)
    assert 0.5 < eta < 1.0


def test_final_efficiency_ignores_transient():
    p = [0.0] * 100 + [9.9] * 100
    assert metrics.final_efficiency(p, 10.0, last_n=100) == pytest.approx(0.99)


# ------------------------------------------------------------------
# energy efficiency (time-varying reference)
# ------------------------------------------------------------------


def test_energy_efficiency_scalar_matches_tracking_efficiency():
    p = list(np.linspace(0, 10, 50)) + [10.0] * 50
    assert metrics.energy_efficiency(p, 10.0) == pytest.approx(metrics.tracking_efficiency(p, 10.0))


def test_energy_efficiency_time_varying_reference():
    # 5 W captured of 10 W available, then 10 W of 20 W → 15/30 overall
    p = [5.0] * 10 + [10.0] * 10
    ref = [10.0] * 10 + [20.0] * 10
    assert metrics.energy_efficiency(p, ref) == pytest.approx(0.5)


def test_energy_efficiency_perfect_over_profile():
    ref = [10.0] * 10 + [4.0] * 10 + [10.0] * 10
    assert metrics.energy_efficiency(ref, ref) == pytest.approx(1.0)


def test_energy_efficiency_nonpositive_reference_raises():
    with pytest.raises(ValueError):
        metrics.energy_efficiency([1.0, 2.0], [10.0, 0.0])


def test_energy_efficiency_length_mismatch_raises():
    with pytest.raises(ValueError):
        metrics.energy_efficiency([1.0, 2.0, 3.0], [10.0, 10.0])


# ------------------------------------------------------------------
# settling time
# ------------------------------------------------------------------


def test_settling_time_basic():
    # outside band for 30 steps, then inside forever
    p = [5.0] * 30 + [9.8] * 70
    t = metrics.settling_time(p, 10.0, dt=1.0, band=0.05)
    assert t == pytest.approx(30.0)


def test_settling_time_respects_dt():
    p = [5.0] * 30 + [9.8] * 70
    t = metrics.settling_time(p, 10.0, dt=0.001, band=0.05)
    assert t == pytest.approx(0.030)


def test_settling_time_never_settles():
    p = [5.0] * 100  # trapped below band
    assert metrics.settling_time(p, 10.0) is None


def test_settling_time_immediate():
    p = [10.0] * 50
    assert metrics.settling_time(p, 10.0) == pytest.approx(0.0)


def test_settling_time_none_if_outside_at_end():
    p = [9.9] * 50 + [5.0]  # drops out on the last sample
    assert metrics.settling_time(p, 10.0) is None


# ------------------------------------------------------------------
# ripple / overshoot / trap depth
# ------------------------------------------------------------------


def test_steady_state_ripple():
    p = [0.0] * 50 + [9.0, 11.0] * 25  # ±1 around 10 in the tail
    assert metrics.steady_state_ripple(p, last_n=50) == pytest.approx(2.0)


def test_overshoot_present():
    p = [0.0, 12.0] + [10.0] * 100  # spikes to 12, settles at 10
    assert metrics.overshoot(p, last_n=100) == pytest.approx(0.2, abs=1e-3)


def test_overshoot_absent_when_monotonic():
    p = list(np.linspace(0, 10, 100))
    assert metrics.overshoot(p, last_n=10) == pytest.approx(0.0, abs=0.2)


def test_trap_depth_global_found():
    p = [9.95] * 100
    assert metrics.trap_depth(p, 10.0) == pytest.approx(0.995)


def test_trap_depth_trapped():
    p = [8.0] * 100  # stuck on local peak at 80% of global
    assert metrics.trap_depth(p, 10.0) == pytest.approx(0.8)


# ------------------------------------------------------------------
# summarize
# ------------------------------------------------------------------


def test_summarize_keys():
    p = [0.0] * 20 + [10.0] * 80
    out = metrics.summarize(p, 10.0)
    assert set(out) == {
        "tracking_efficiency",
        "final_efficiency",
        "settling_time",
        "steady_state_ripple",
        "overshoot",
    }


# --- core comparison metrics ------------------------------------------------

import json  # noqa: E402
from pathlib import Path  # noqa: E402

from mpp_sdk.metrics import (  # noqa: E402
    gmpp_hit_rate,
    nrmse,
    reacquisition_time,
    settling_time,
    settling_time_steps,
    steady_state_rmse,
    transient_energy_loss,
    voltage_ripple,
)

_BENCH = Path(__file__).resolve().parent.parent / "data" / "bench" / "two_panels_50R_20261017"


def _bench_run(name):
    samples = json.loads((_BENCH / f"run_{name}.json").read_text())["samples"]
    t = np.array([s["t"] for s in samples])
    v = np.array([s["v"] for s in samples])
    i = np.array([s["i"] for s in samples])
    return t, v, v * i


def test_rmse_and_nrmse_on_a_known_tail():
    p = [0.0, 0.0, 9.0, 11.0]
    assert steady_state_rmse(p, 10.0, last_n=2) == pytest.approx(1.0)
    assert nrmse(p, 10.0, last_n=2) == pytest.approx(0.1)
    with pytest.raises(ValueError):
        nrmse(p, 0.0)


def test_settling_time_steps_and_times():
    p = [1.0, 5.0, 9.6, 9.0, 9.7, 10.0]
    assert settling_time_steps(p, 10.0) == 4
    assert settling_time_steps([10.0, 10.0], 10.0) == 0
    assert settling_time_steps([10.0, 1.0], 10.0) is None
    assert settling_time(p, 10.0, dt=2.0) == 8.0  # old behaviour unchanged
    assert settling_time(p, 10.0, times=[0.1, 0.3, 0.4, 0.7, 0.8, 1.0]) == pytest.approx(0.8)


def test_transient_energy_loss_trapezoid_and_never_settles():
    t = [0.0, 1.0, 2.0, 3.0]
    assert transient_energy_loss([0.0, 10.0, 10.0, 10.0], 10.0, t) == pytest.approx(5.0)
    # never settles: whole run, trapezoid of a constant 5 W deficit over 3 s
    assert transient_energy_loss([5.0] * 4, 10.0, t) == pytest.approx(15.0)
    with pytest.raises(ValueError):
        transient_energy_loss([1.0, 2.0], 10.0, [0.0, 1.0, 2.0])


def test_reacquisition_time():
    t = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    p = [10.0, 10.0, 2.0, 3.0, 5.8, 6.0]
    assert reacquisition_time(p, t, 2.0, 6.0) == pytest.approx(2.0)
    assert reacquisition_time([10.0] * 3 + [2.0] * 3, t, 3.0, 6.0) is None
    assert reacquisition_time(p, t, 9.0, 6.0) is None


def test_voltage_ripple_and_hit_rate():
    assert voltage_ripple([0.0, 20.0, 21.0, 19.5], last_n=3) == pytest.approx(1.5)
    assert gmpp_hit_rate([4.29, 4.27, 3.77, 3.79], 4.29) == 0.5


def test_bench_scenario_1_po_matches_the_documented_table():
    t, v, p = _bench_run("po_B90")
    n = round(0.3 * p.size)  # the doc's tail rule
    assert settling_time_steps(p, 7.69) == 44
    assert settling_time(p, 7.69, times=t) == pytest.approx(2.12, abs=0.01)
    assert transient_energy_loss(p, 7.69, t) == pytest.approx(4.54, abs=0.02)
    assert 100 * nrmse(p, 7.69, n) == pytest.approx(0.6, abs=0.1)  # 0.55 before rounding
    assert voltage_ripple(v, n) == pytest.approx(1.27, abs=0.01)


def test_bench_scenario_2_global_and_trap():
    _, _, p = _bench_run("scan_track_B45")
    assert settling_time_steps(p, 4.29) == 24
    t, _, p = _bench_run("po_B45_d045")
    assert settling_time_steps(p, 4.29) is None
    assert transient_energy_loss(p, 4.29, t) == pytest.approx(5.31, abs=0.02)
    assert 100 * nrmse(p, 4.29, round(0.3 * p.size)) == pytest.approx(12.4, abs=0.1)


def test_time_to_hold_ignores_a_scan_and_a_late_dip():
    from mpp_sdk.metrics import time_to_hold

    t = [0.5 * k for k in range(20)]
    p = [0, 10, 0, 0, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 2, 10, 10, 10, 10]
    assert time_to_hold(p, t, 9.5) == 2.0  # not 0.5 (scan) and not 8.0 (after the dip)
    assert time_to_hold(p[:6], t[:6], 9.5) is None  # held for 0.5 s only


def test_time_to_hold_ignores_a_short_dip_only():
    from mpp_sdk.metrics import time_to_hold

    t = [0.1 * k for k in range(60)]
    p = [10.0] * 60
    p[8] = 9.0
    assert time_to_hold(p, t, 9.5) == 0.0
    p[8:12] = [9.0] * 4
    assert time_to_hold(p, t, 9.5) == pytest.approx(1.2)


def test_recovery_time_is_not_instant_without_a_recovery():
    from mpp_sdk.metrics import recovery_time

    t = np.arange(400) * 0.05
    # Single samples at the target do not end a dip.
    spikes = [10.0 if k % 8 == 7 else 1.0 for k in range(400)]
    assert recovery_time(spikes, t, 0.0, 9.0) is None
    # The trace ends inside a dip that is still shorter than `dip_s`.
    assert recovery_time([10.0] * 392 + [0.0] * 8, t, 0.0, 9.0) is None
    # One ripple sample at the end is not a dip.
    assert recovery_time([10.0] * 399 + [8.9], t, 0.0, 9.0) == 0.0
    # Nor is one low sample shortly before the end, with good samples after it.
    assert recovery_time([10.0] * 391 + [8.9] + [10.0] * 4 + [10.0] * 4, t, 0.0, 9.0) == 0.0
    assert recovery_time([10.0] * 395 + [8.9] + [10.0] * 4, t, 0.0, 9.0) == 0.0
    # Short dips with a real hold between them do not add up.
    apart = ([10.0] * 14 + [1.0] * 6) * 20
    assert recovery_time(apart + [10.0] * 20, np.arange(420) * 0.05, 0.0, 9.0) == 0.0
    # A long dip with one good last sample is not a recovery.
    assert recovery_time([10.0] * 391 + [1.0] * 8 + [10.0], t, 0.0, 9.0) is None


def test_recovery_time():
    from mpp_sdk.metrics import recovery_time

    t = [0.5 * k for k in range(20)]
    up = [6] * 4 + [6] * 4 + [10] * 12  # the light rises at 2 s
    assert recovery_time(up, t, 2.0, 9.5) == 2.0
    # Less light at 2 s: the old power is above the new target for a moment.
    down = [10] * 4 + [8, 3, 3, 3] + [5] * 12
    assert recovery_time(down, t, 2.0, 4.75) == 2.0
    assert recovery_time([10] * 20, t, 2.0, 9.5) == 0.0
    assert recovery_time([3] * 20, t, 2.0, 9.5) is None


# ------------------------------------------------------------------
# staircase reference and edge cases
# ------------------------------------------------------------------


def test_energy_efficiency_is_a_ratio_of_sums():
    # A mean of the per-sample ratios would give 0.75 here.
    assert metrics.energy_efficiency([10.0, 1.0], [10.0, 2.0]) == pytest.approx(11.0 / 12.0)


def test_staircase_efficiency_integrates_over_uneven_steps():
    # Held power: 4 W for 1 s, then 8 W for 3 s. The last sample has no duration.
    # The first level also covers the time before its start.
    eff = metrics.staircase_energy_efficiency(
        [4.0, 8.0, 99.0], [0.0, 1.0, 4.0], starts=[0.5, 2.0], levels=[10.0, 20.0]
    )
    assert eff == pytest.approx((4.0 + 24.0) / (10.0 * 2.0 + 20.0 * 2.0))


@pytest.mark.parametrize(
    ("starts", "levels"),
    [([0.0, 0.0], [1.0, 1.0]), ([0.0, 1.0], [1.0, 0.0])],
)
def test_staircase_efficiency_rejects_bad_profiles(starts, levels):
    with pytest.raises(ValueError):
        metrics.staircase_energy_efficiency([1.0, 1.0], [0.0, 1.0], starts, levels)


def test_power_on_the_band_edge_counts_as_settled():
    assert metrics.settling_time_steps([1.0, 9.0, 10.0], 10.0, band=0.1) == 1


def test_times_must_increase():
    with pytest.raises(ValueError):
        metrics.settling_time([1.0, 10.0], 10.0, times=[1.0, 1.0])


def test_reacquisition_time_counts_the_sample_at_the_step():
    assert metrics.reacquisition_time([0.0, 6.0, 6.0], [0.0, 1.0, 2.0], 1.0, 6.0) == 0.0


def test_time_to_hold_needs_the_whole_hold_time():
    assert metrics.time_to_hold([10.0, 10.0, 0.0], [0.0, 1.5, 3.0], 5.0, hold_s=2.0) is None


def test_time_to_hold_ignores_separate_short_dips():
    # Two dips of one sample each, far apart, are not one long dip.
    t = [0.0, 0.1, 0.2, 1.0, 1.1, 2.0, 2.1]
    p = [10.0, 0.0, 10.0, 10.0, 0.0, 10.0, 10.0]
    assert metrics.time_to_hold(p, t, 5.0, hold_s=2.0) == 0.0


def test_overshoot_is_zero_when_the_settled_mean_is_not_positive():
    # Sensor noise with the lamp off can give a mean below zero.
    assert metrics.overshoot([1.0, -3.0], last_n=1) == 0.0
