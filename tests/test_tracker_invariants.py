"""Tracker invariants on the real Python classes, under changing light.

No Quint needed. The panels are the integer tables of ``quint/mppt/env.qnt`` in
volts and amperes. Each scenario family is either enumerated completely (every
case of a small finite set) or sampled with fixed seeds. Neither is a proof:
other panels, levels, times and tracker states are not covered.

A violation is a strict xfail, because the trackers are frozen for the bench
data. The table is in ``docs/quint.md``.
"""

import math
import random
from functools import cache
from itertools import product

import numpy as np
import pytest

from harness.common import AEE_V2, AEE_V2_CHANGES, BENCH_TUNING
from mpp_sdk.algorithms import (
    AdaptivePerturbAndObserve,
    AntExploreExploit,
    FuzzyLogic,
    IncrementalConductance,
    ParticleSwarm,
    PerturbAndObserve,
    ProbeAndTrack,
    ScanAndTrack,
)

CLASSES = {
    "P&O": PerturbAndObserve,
    "Adaptive P&O": AdaptivePerturbAndObserve,
    "InCond": IncrementalConductance,
    "Fuzzy": FuzzyLogic,
    "Scan&Track": ScanAndTrack,
    "PSO": ParticleSwarm,
    "AEE": AntExploreExploit,
    AEE_V2: AntExploreExploit,
    "Probe&Track": ProbeAndTrack,
}
LOCAL = ("P&O", "Adaptive P&O", "InCond", "Fuzzy")
# Known defect of these trackers. A new local tracker that does not have it is not listed here.
STUCK_AT_UPPER_LIMIT = ("P&O", "Adaptive P&O", "InCond", "Fuzzy")
GLOBAL = ("Scan&Track", "PSO", "AEE", AEE_V2, "Probe&Track")
PARAMS = {
    **BENCH_TUNING["params"],
    AEE_V2: {**BENCH_TUNING["params"]["AEE"], **AEE_V2_CHANGES},
}

MIN_D, MAX_D = 0.1, 0.9
VOLTS = (39.0, 36.0, 34.0, 30.0, 24.0, 17.0, 15.0, 9.0, 3.0)
ONE_PEAK = (0.0, 0.08, 0.2, 0.4, 0.52, 0.56, 0.57, 0.575, 0.578)
LOW_V = (0.0, 0.1, 0.15, 0.165, 0.17, 0.3, 0.48, 0.5, 0.505)
HIGH_V = (0.0, 0.15, 0.27, 0.28, 0.285, 0.35, 0.48, 0.5, 0.505)
DARK = (0.02, 0.001)

# A light is (shade, level). Shade 0 is one peak. Shades 1 to 2 are the moving
# shade, from "best peak at low V" to "best peak at high V". Level 0 is dark.
SHADES = (0.0, 1.0, 2.0)
LEVELS = (1.0, 0.6, 0.2)


@cache
def _amps(shade):
    if shade == 0.0:
        return ONE_PEAK
    mix = shade - 1.0
    return tuple(a + (b - a) * mix for a, b in zip(LOW_V, HIGH_V, strict=True))


def _read(duty, light):
    shade, level = light
    if level == 0.0:
        return DARK
    x = min(max((duty - MIN_D) * 10.0, 0.0), 8.0)
    k = min(int(x), 7)
    amps = _amps(shade)
    v = VOLTS[k] + (VOLTS[k + 1] - VOLTS[k]) * (x - k)
    return v, (amps[k] + (amps[k + 1] - amps[k]) * (x - k)) * level


@cache
def _peak(light):
    return max(math.prod(_read(float(d), light)) for d in np.linspace(MIN_D, MAX_D, 801))


def _make(label, start):
    return CLASSES[label](initial_duty=start, min_duty=MIN_D, max_duty=MAX_D, **PARAMS[label])


def _searching(t):
    return (
        getattr(t, "scanning", False)
        or getattr(t, "optimizing", False)
        or getattr(t, "searching", False)
    )


def _search_bound(label):
    p = PARAMS[label]
    if label == "Scan&Track":
        return math.ceil((MAX_D - MIN_D) / p["scan_step"]) + 1
    if label == "PSO":
        return p["n_particles"] * p["max_iterations"]
    if label == "Probe&Track":
        # Three probes, each with one settle period at most.
        return 2 * 3 + 1
    if label in ("AEE", AEE_V2):
        # Up to 10 settle steps and two ticks for each of 20 points.
        return 10 + 2 * 20
    raise KeyError(f"no search bound for {label}")


def _check_step(label, t, duty, run):
    """Invariants that must hold after every step, in any light."""
    assert MIN_D <= duty <= MAX_D
    if label == "Adaptive P&O":
        p = PARAMS[label]
        assert p["min_step"] <= t.last_step <= p["max_step"]
    if label in GLOBAL:
        run = run + 1 if _searching(t) else 0
        assert run <= _search_bound(label)
    if label in ("AEE", AEE_V2):
        assert len(t.memory) <= PARAMS[label]["memory_size"]
        assert len(t._points) <= 20
    return run


def _drive(label, lights, start=0.5):
    """Run one tracker over a light per tick. Returns (tracker, duties)."""
    t = _make(label, start)
    duty, run, duties = t.duty, 0, []
    for light in lights:
        duty = t.step(*_read(duty, light))
        run = _check_step(label, t, duty, run)
        duties.append(duty)
    return t, duties


def _fraction(duty, light):
    return math.prod(_read(duty, light)) / _peak(light)


# -- Scenario families ---------------------------------------------------------

HOLD = 200
ALL_LIGHTS = [*product(SHADES, LEVELS), (0.0, 0.0)]


def _steps():
    """Exhaustive: every change between the 10 lights, at every tick below 30.

    Changes into dark are left out: a dark panel has no peak to judge.
    """
    for a, b in product(ALL_LIGHTS, ALL_LIGHTS):
        if a != b and b[1] > 0.0:
            for at in range(30):
                yield [a] * at + [b] * HOLD


def _ramps():
    """Exhaustive: each shade, dawn and dusk, four ramp lengths, from the start or later."""
    for shade, ticks, (lo, hi), wait in product(
        SHADES, (10, 40, 150, 600), ((0.05, 1.0), (1.0, 0.2), (0.2, 0.6)), (0, 80)
    ):
        ramp = [(shade, lo + (hi - lo) * k / ticks) for k in range(ticks + 1)]
        yield [ramp[0]] * wait + ramp + [ramp[-1]] * HOLD


def _moving_shade():
    """Exhaustive: both directions, three levels, four speeds."""
    for level, ticks, (a, b) in product(LEVELS, (10, 40, 150, 600), ((1.0, 2.0), (2.0, 1.0))):
        move = [(a + (b - a) * k / ticks, level) for k in range(ticks + 1)]
        yield [move[0]] * 80 + move + [move[-1]] * HOLD


def _long_runs():
    """Sampled: 20 seeds, about 5000 ticks of steps, drift, shade and dark."""
    for seed in range(20):
        rng = random.Random(seed)
        shade, level = 1.0, 1.0
        lights = []
        while len(lights) < 5000:
            kind = rng.choice(("step", "drift", "shade", "dark"))
            if kind == "step":
                shade, level = rng.choice(SHADES), rng.choice((1.0, 0.8, 0.6, 0.4, 0.2))
            for _ in range(rng.randint(20, 120)):
                if kind == "drift":
                    level = min(1.0, max(0.05, level + rng.uniform(-0.03, 0.03)))
                elif kind == "shade" and shade >= 1.0:
                    shade = min(2.0, max(1.0, shade + rng.uniform(-0.03, 0.03)))
                lights.append((shade, 0.0 if kind == "dark" else level))
        last = (rng.choice(SHADES), rng.choice(LEVELS))
        yield lights + [last] * HOLD


FAMILIES = {
    "steps": _steps,
    "ramps": _ramps,
    "shade": _moving_shade,
    "long": _long_runs,
}


# Local trackers only climb, so their result depends on the start. 0.5 is next
# to the single peak (0.48); the others are away from it.
STARTS = (0.1, 0.3, 0.5, 0.7, 0.9)


class NearPeakViolationError(Exception):
    """Some runs end below 85 % of the best power."""


def _judge(label, family, start):
    """``(runs that end below 85 %, runs judged)`` with all per-step checks.

    "End" is the last light after it held for ``HOLD`` ticks. A local tracker is
    judged only where that light has one peak.
    """
    bad = judged = 0
    for lights in FAMILIES[family]():
        light = lights[-1]
        if label in LOCAL and light[0] != 0.0:
            continue
        _, duties = _drive(label, lights, start)
        judged += 1
        # Each of the last 20 ticks, so a passing visit does not count.
        bad += min(_fraction(d, light) for d in duties[-20:]) < 0.85
    return bad, judged


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("label", CLASSES)
def test_safety(label, family):
    """Duty and step in bounds, search ends, memory bounded."""
    for lights in FAMILIES[family]():
        _drive(label, lights)


def _limit_cases():
    cases = []
    for label, target, start in product(LOCAL, (MIN_D, MAX_D), (MIN_D, 0.11, 0.5, 0.89, MAX_D)):
        marks = []
        # The first step goes up, so at the upper limit it changes nothing.
        if target == MIN_D and start == MAX_D and label in STUCK_AT_UPPER_LIMIT:
            marks = [pytest.mark.xfail(strict=True, reason="dP == 0 at the upper limit")]
        cases.append(pytest.param(label, target, start, marks=marks))
    return cases


@pytest.mark.parametrize(("label", "target", "start"), _limit_cases())
def test_local_tracker_is_held_at_a_limit(label, target, start):
    """A made-up source whose power always rises toward one duty limit."""
    t = _make(label, start)
    duty, reached = t.duty, False
    for _ in range(600):
        v = 40.0 * (1.0 - duty)
        power = 40.0 * (duty if target == MAX_D else 1.0 - duty)
        duty = t.step(v, power / v)
        assert MIN_D <= duty <= MAX_D
        reached = reached or duty == target
    assert reached


@pytest.mark.parametrize("label", GLOBAL)
def test_no_restart_in_steady_light(label):
    """9 lit lights, 5 starts, 600 ticks each."""
    for light, start in product(product(SHADES, LEVELS), (0.1, 0.35, 0.5, 0.7, 0.9)):
        t, began = _make(label, start), 0
        duty, was = t.duty, _searching(t)
        for _ in range(600):
            duty = t.step(*_read(duty, light))
            began += _searching(t) and not was
            was = _searching(t)
        # The first search of every global tracker is already on at the start.
        assert began == 0, (light, start)


# Runs that end below 85 %, as in docs/quint.md. The test asserts each count, so
# a changed tracker or scenario set cannot leave the table stale.
_STUCK = "dP == 0 at the upper duty limit holds for ever"
_STEP = "a light step is missed: during a search, or the restart detector does not fire"
_RAMP = "light in small steps is missed, with or without a new search"
_SHADE = "a moving shade does not trigger a restart"
_RECALL = "a remembered point is accepted away from the peak"
_BASIN = "the best peak is in a basin that no probe falls in"
BAD: dict[tuple[str, str, float], tuple[int, str]] = {
    ("P&O", "steps", 0.9): (723, _STUCK),
    ("Adaptive P&O", "steps", 0.9): (723, _STUCK),
    ("InCond", "steps", 0.9): (288, _STUCK),
    ("Fuzzy", "steps", 0.9): (723, _STUCK),
    ("P&O", "ramps", 0.9): (24, _STUCK),
    ("Adaptive P&O", "ramps", 0.9): (24, _STUCK),
    ("InCond", "ramps", 0.9): (8, _STUCK),
    ("Fuzzy", "ramps", 0.9): (24, _STUCK),
    ("Scan&Track", "steps", 0.5): (363, _STEP),
    ("PSO", "steps", 0.5): (415, _STEP),
    ("AEE", "steps", 0.5): (412, _STEP),
    ("Scan&Track", "ramps", 0.5): (8, _RAMP),
    ("PSO", "ramps", 0.5): (5, _RAMP),
    ("AEE", "ramps", 0.5): (2, _RAMP),
    ("Scan&Track", "shade", 0.5): (24, _SHADE),
    ("PSO", "shade", 0.5): (24, _SHADE),
    ("AEE", "shade", 0.5): (24, _SHADE),
    ("AEE", "long", 0.5): (1, _RECALL),
    (AEE_V2, "steps", 0.5): (318, _STEP),
    (AEE_V2, "ramps", 0.5): (3, _RAMP),
    (AEE_V2, "shade", 0.5): (24, _SHADE),
    ("Probe&Track", "steps", 0.5): (755, _BASIN),
    # 16 runs of the basin kind, one with no new search.
    ("Probe&Track", "ramps", 0.5): (17, _BASIN),
    ("Probe&Track", "shade", 0.5): (12, _BASIN),
    ("Probe&Track", "long", 0.5): (5, _BASIN),
}


def _near_peak_cases():
    cases = []
    for label, family in product(CLASSES, FAMILIES):
        # The moving shade has two peaks, where a local tracker is not judged.
        if label in LOCAL and family == "shade":
            continue
        for start in STARTS if label in LOCAL else (0.5,):
            count, reason = BAD.get((label, family, start), (0, ""))
            marks = []
            if count:
                marks = [
                    pytest.mark.xfail(strict=True, raises=NearPeakViolationError, reason=reason)
                ]
            name = f"{label}-{family}-{start}"
            cases.append(pytest.param(label, family, start, count, marks=marks, id=name))
    return cases


@pytest.mark.parametrize(("label", "family", "start", "count"), _near_peak_cases())
def test_ends_near_the_peak(label, family, start, count):
    bad, _ = _judge(label, family, start)
    # A plain assert: a wrong count fails the test, also under the xfail mark.
    assert bad == count
    if bad:
        raise NearPeakViolationError(bad)
