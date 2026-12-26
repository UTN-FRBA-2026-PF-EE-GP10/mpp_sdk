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

from harness.common import BENCH_TUNING
from mpp_sdk.algorithms import (
    AdaptivePerturbAndObserve,
    AntExploreExploit,
    FuzzyLogic,
    IncrementalConductance,
    ParticleSwarm,
    PerturbAndObserve,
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
}
LOCAL = ("P&O", "Adaptive P&O", "InCond", "Fuzzy")
GLOBAL = ("Scan&Track", "PSO", "AEE")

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
    return CLASSES[label](
        initial_duty=start, min_duty=MIN_D, max_duty=MAX_D, **BENCH_TUNING["params"][label]
    )


def _searching(t):
    return (
        getattr(t, "scanning", False)
        or getattr(t, "optimizing", False)
        or getattr(t, "searching", False)
    )


def _search_bound(label):
    p = BENCH_TUNING["params"][label]
    if label == "Scan&Track":
        return math.ceil((MAX_D - MIN_D) / p["scan_step"]) + 1
    if label == "PSO":
        return p["n_particles"] * p["max_iterations"]
    # AEE: up to 10 settle steps and two ticks for each of 20 points.
    return 10 + 2 * 20


def _check_step(label, t, duty, run):
    """Invariants that must hold after every step, in any light."""
    assert MIN_D <= duty <= MAX_D
    if label == "Adaptive P&O":
        p = BENCH_TUNING["params"][label]
        assert p["min_step"] <= t.last_step <= p["max_step"]
    if label in GLOBAL:
        run = run + 1 if _searching(t) else 0
        assert run <= _search_bound(label)
    if label == "AEE":
        assert len(t.memory) <= BENCH_TUNING["params"][label]["memory_size"]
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
    """Exhaustive: every pair of the 10 lights, changed at every tick below 30."""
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


@cache
def _settled(label, family):
    """Run a family with all per-step checks. Returns the worst end fraction.

    "End" is the last light after it held for ``HOLD`` ticks. A local tracker is
    judged only where that light has one peak.
    """
    worst = 1.0
    for lights in FAMILIES[family]():
        _, duties = _drive(label, lights)
        light = lights[-1]
        if label in GLOBAL or light[0] == 0.0:
            # The lowest of the last 20 ticks, so a passing visit does not count.
            worst = min(worst, *(_fraction(d, light) for d in duties[-20:]))
    return worst


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("label", CLASSES)
def test_safety(label, family):
    """Duty and step in bounds, search ends, memory bounded."""
    _settled(label, family)


@pytest.mark.parametrize("label", GLOBAL)
def test_no_restart_in_steady_light(label):
    for light, start in product(product(SHADES, LEVELS), (0.1, 0.35, 0.5, 0.7, 0.9)):
        t, began = _make(label, start), 0
        duty, was = t.duty, _searching(t)
        for _ in range(600):
            duty = t.step(*_read(duty, light))
            began += _searching(t) and not was
            was = _searching(t)
        # The first search of Scan&Track, PSO and AEE is already on at the start.
        assert began == 0, (light, start)


# (tracker, family) pairs that end below 85 % of the best power.
_STEP = "a light step is missed: during a search, or the restart detector does not fire"
_RAMP = "light that changes in small steps is missed"
_SHADE = "a moving shade does not trigger a restart"
_RECALL = "a remembered point is accepted away from the peak"
VIOLATED: dict[tuple[str, str], str] = {
    **{(label, "steps"): _STEP for label in GLOBAL},
    **{(label, "ramps"): _RAMP for label in GLOBAL},
    **{(label, "shade"): _SHADE for label in GLOBAL},
    ("AEE", "long"): _RECALL,
}


def _near_peak_cases():
    cases = []
    for label, family in product(CLASSES, FAMILIES):
        # The moving shade has two peaks, where a local tracker is not judged.
        if label in LOCAL and family == "shade":
            continue
        reason = VIOLATED.get((label, family))
        marks = [pytest.mark.xfail(strict=True, reason=reason)] if reason else []
        cases.append(pytest.param(label, family, marks=marks, id=f"{label}-{family}"))
    return cases


@pytest.mark.parametrize(("label", "family"), _near_peak_cases())
def test_ends_near_the_peak(label, family):
    assert _settled(label, family) >= 0.85
