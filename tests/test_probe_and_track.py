import pytest

from mpp_sdk import ProbeAndTrack

_LIMITS = {"min_duty": 0.1, "max_duty": 0.9, "track_step": 0.01}


def _run(algo, power_at, steps):
    """Close the loop on a made-up curve. Returns the commanded duties."""
    duty, duties = algo.duty, []
    for _ in range(steps):
        # P&O needs a voltage that falls when the duty rises, as on the SEPIC.
        voltage = 40.0 * (1.0 - duty)
        duty = algo.step(voltage, power_at(duty) / voltage)
        duties.append(duty)
    return duties


def _peak_at(centre):
    return lambda d: max(0.1, 10.0 - 40.0 * abs(d - centre))


def test_probes_in_order_and_waits_after_a_big_jump():
    algo = ProbeAndTrack(initial_duty=0.5, **_LIMITS)
    duties = _run(algo, _peak_at(0.35), 7)
    # 0.5 to 0.15 and 0.15 to 0.35 and 0.35 to 0.55 are big jumps: one extra period each.
    assert duties == [0.15, 0.15, 0.35, 0.35, 0.55, 0.55, 0.35]
    assert not algo.searching


def test_no_wait_after_a_small_jump():
    algo = ProbeAndTrack(initial_duty=0.15, probe_duties=(0.2, 0.25), **_LIMITS)
    assert _run(algo, _peak_at(0.25), 3) == [0.2, 0.25, 0.25]


@pytest.mark.parametrize("centre", [0.18, 0.4, 0.6])
def test_tracks_from_the_best_probe(centre):
    algo = ProbeAndTrack(**_LIMITS)
    duties = _run(algo, _peak_at(centre), 200)
    assert abs(duties[-1] - centre) <= 0.03


def test_probe_duties_are_clamped_to_the_limits():
    algo = ProbeAndTrack(probe_duties=(0.0, 1.0), min_duty=0.2, max_duty=0.8)
    duties = _run(algo, _peak_at(0.5), 20)
    assert min(duties) >= 0.2
    assert max(duties) <= 0.8
    assert duties[0] == 0.2


def test_probes_again_after_a_sustained_power_change():
    algo = ProbeAndTrack(**_LIMITS)
    _run(algo, _peak_at(0.35), 50)
    assert not algo.searching
    duties = _run(algo, lambda d: 0.4 * _peak_at(0.55)(d), 30)
    assert 0.15 in duties
    assert abs(duties[-1] - 0.55) <= 0.03


def test_no_probe_in_steady_power_or_without_detector():
    steady = ProbeAndTrack(**_LIMITS)
    _run(steady, _peak_at(0.35), 50)
    assert 0.15 not in _run(steady, _peak_at(0.35), 100)

    off = ProbeAndTrack(restart_threshold=None, **_LIMITS)
    _run(off, _peak_at(0.35), 50)
    assert 0.15 not in _run(off, lambda d: 0.4 * _peak_at(0.35)(d), 30)


def test_rescan_period_probes_again():
    algo = ProbeAndTrack(rescan_period=20, **_LIMITS)
    assert _run(algo, _peak_at(0.35), 60).count(0.15) > 2


@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_duty": 0.9, "max_duty": 0.1},
        {"track_step": 0.0},
        {"rescan_period": 0},
        {"probe_duties": ()},
        {"probe_duties": (0.2, float("nan"))},
        {"restart_threshold": -1.0},
        {"restart_samples": 0},
    ],
)
def test_rejects_bad_settings(kwargs):
    with pytest.raises(ValueError):
        ProbeAndTrack(**kwargs)
