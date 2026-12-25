"""Defects that the Quint models of ``quint/mppt`` found, shown on the real classes.

Each test is a strict xfail: the trackers are frozen for a measurement
campaign. Remove the mark when the tracker is fixed.
"""

import numpy as np
import pytest

from harness.common import BENCH_TUNING
from mpp_sdk.algorithms import (
    AdaptivePerturbAndObserve,
    AntExploreExploit,
    IncrementalConductance,
    ParticleSwarm,
    PerturbAndObserve,
    ScanAndTrack,
)

# The integer panels of quint/mppt/env.qnt, in volts and amperes.
DUTIES = np.linspace(0.1, 0.9, 9)
VOLTS = (39.0, 36.0, 34.0, 30.0, 24.0, 17.0, 15.0, 9.0, 3.0)
AMPS = {
    "one peak": (0.0, 0.08, 0.2, 0.4, 0.52, 0.56, 0.57, 0.575, 0.578),
    "best at low V": (0.0, 0.1, 0.15, 0.165, 0.17, 0.3, 0.48, 0.5, 0.505),
    "best at high V": (0.0, 0.15, 0.27, 0.28, 0.285, 0.35, 0.48, 0.5, 0.505),
}
DARK = (0.02, 0.001)
CLASSES = {"Scan&Track": ScanAndTrack, "PSO": ParticleSwarm, "AEE": AntExploreExploit}


def _read(duty, shape, level):
    v = float(np.interp(duty, DUTIES, VOLTS))
    return v, float(np.interp(duty, DUTIES, AMPS[shape])) * level


def _of_peak(duty, shape, level):
    """Power at ``duty`` as a fraction of the highest power of this light."""
    peak = max(np.prod(_read(d, shape, level)) for d in np.linspace(0.1, 0.9, 801))
    return np.prod(_read(duty, shape, level)) / peak


def _bench(label):
    return CLASSES[label](min_duty=0.1, max_duty=0.9, **BENCH_TUNING["params"][label])


def _run(tracker, ticks, shape, level):
    duty = tracker.duty
    for _ in range(ticks):
        duty = tracker.step(*_read(duty, shape, level))
    return duty


# Shortest sequence found from a Quint counterexample (no_zero_division).
_CRASH = [
    DARK,
    (39.0, 0.0),
    *[(24.0, 0.071)] * 2,
    *[(36.0, 0.09)] * 2,
    *[DARK] * 3,
    (33.779, 0.09),
    *[(34.0, 0.09)] * 2,
    *[(33.779, 0.126)] * 2,
    (33.557, 0.133),
    (33.336, 0.139),
    *[DARK] * 4,
    *[(0.0, 0.0)] * 2,
]


@pytest.mark.xfail(raises=ZeroDivisionError, strict=True, reason="_duty_for with va == vb")
def test_aee_does_not_raise_on_two_equal_voltages():
    tracker = _bench("AEE")
    for v, i in _CRASH:
        tracker.step(v, i)


@pytest.mark.xfail(strict=True, reason="first deposit into an empty memory has no floor")
def test_aee_does_not_store_a_dark_panel():
    tracker = _bench("AEE")
    for _ in range(40):
        tracker.step(*DARK)
    _run(tracker, 60, "one peak", 1.0)
    assert all(v > 1.0 for v, _, _ in tracker.memory)


@pytest.mark.xfail(strict=True, reason="a brighter light confirms any remembered point")
@pytest.mark.parametrize(
    ("before", "d0", "shape"),
    # A dark entry, and a real peak of another shading in dimmer light.
    [(None, 0.35, "best at low V"), (("best at low V", 0.42), 0.5, "best at high V")],
    ids=["dark entry", "old shading"],
)
def test_aee_does_not_accept_a_stale_recall(before, d0, shape):
    tracker = AntExploreExploit(
        initial_duty=d0, min_duty=0.1, max_duty=0.9, **BENCH_TUNING["params"]["AEE"]
    )
    if before is None:
        for _ in range(40):
            tracker.step(*DARK)
    else:
        _run(tracker, 60, *before)
    duty = _run(tracker, 100, shape, 1.0)
    assert _of_peak(duty, shape, 1.0) >= 0.85


@pytest.mark.xfail(strict=True, reason="the restart detector is blind during a search")
@pytest.mark.parametrize(
    ("label", "shape", "tick"),
    [("Scan&Track", "best at low V", 4), ("PSO", "best at low V", 2), ("AEE", "best at high V", 8)],
)
def test_light_step_during_a_search(label, shape, tick):
    tracker = _bench(label)
    _run(tracker, tick, shape, 1.0)
    duty = _run(tracker, 150, shape, 0.6)
    assert _of_peak(duty, shape, 0.6) >= 0.85


@pytest.mark.xfail(strict=True, reason="dP == 0 at a clamped duty holds for ever")
@pytest.mark.parametrize(
    "cls", [PerturbAndObserve, IncrementalConductance, AdaptivePerturbAndObserve]
)
def test_local_tracker_leaves_the_duty_limit(cls):
    # No noise, and the first step clamps to the duty it started from.
    tracker = cls(initial_duty=0.9, min_duty=0.1, max_duty=0.9)
    duty = 0.9
    for _ in range(20):
        duty = tracker.step(*_read(duty, "best at low V", 1.0))
    assert duty < 0.9
