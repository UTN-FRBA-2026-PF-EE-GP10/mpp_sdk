"""Opt-in tracker fixes: the default path is unchanged and each fix does its job."""

import hashlib
import random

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
from scripts import tracker_fixes_sim
from tests.test_quint_findings import _of_peak, _read, _run
from tests.test_tracker_invariants import (
    FAMILIES,
    _fraction,
    _search_bound,
    _searching,
)
from tests.test_tracker_invariants import _read as _family_read

CLASSES = {
    "P&O": PerturbAndObserve,
    "Adaptive P&O": AdaptivePerturbAndObserve,
    "InCond": IncrementalConductance,
    "Scan&Track": ScanAndTrack,
    "PSO": ParticleSwarm,
    "AEE": AntExploreExploit,
}
# SHA-256 of the duty sequences of `_sequence`, made with the code before the fixes.
BEFORE = {
    "P&O": "a52932495a48e867cce37a3b0a2accd579584239f15a00225c180b568de3462a",
    "Adaptive P&O": "22e7527b0e3bd12d47e8bd136ff6513a84845fa43f40ba6c5f6fc5d2e7ed2109",
    "InCond": "087ee1109afa7238e6797925cd2c8051f15158ff3def301dd30d508c43b3dc72",
    "Scan&Track": "ce5bc35a17f78fcf24915e4032d2f0ba9db8228ba23ea5a24b963a1aad1a572e",
    "PSO": "4493324ebd04aea1fc142effe874b15768dfbd0a89f9206032d0b31448de7caf",
    "AEE": "c33cc150d0ec5f27be155e94946308cc9890aaa5f69872be0ca82461172cc6eb",
}


def _sequence(label: str) -> str:
    """Duties of the frozen and the default settings under steps, dark and noise."""
    digest = hashlib.sha256()
    for params in (BENCH_TUNING["params"][label], {}):
        for start, seed in ((0.1, 1), (0.5, 2), (0.9, 3)):
            tracker = CLASSES[label](initial_duty=start, min_duty=0.1, max_duty=0.9, **params)
            rng = random.Random(seed)
            duty = tracker.duty
            shape, level = "one peak", 1.0
            for k in range(3000):
                if k % 150 == 7:
                    shape = rng.choice(("one peak", "best at low V", "best at high V"))
                    level = rng.choice((1.0, 0.7, 0.4, 0.0))
                v, i = _read(duty, shape, level) if level else (0.02, 0.001)
                # Some stretches without noise, where a duty limit can hold.
                if k % 600 < 300:
                    v, i = v + rng.gauss(0.0, 0.2), i + rng.gauss(0.0, 0.001)
                duty = tracker.step(max(0.0, v), max(0.0, i))
                digest.update(f"{duty:.9f};".encode())
    return digest.hexdigest()


@pytest.mark.parametrize("label", CLASSES)
def test_default_duty_sequence_is_unchanged(label):
    assert _sequence(label) == BEFORE[label]


def _bench(label, start=0.5, **fix):
    return CLASSES[label](
        initial_duty=start, min_duty=0.1, max_duty=0.9, **BENCH_TUNING["params"][label], **fix
    )


def test_two_sided_accept_rejects_a_peak_of_another_shading():
    tracker = _bench("AEE", two_sided_accept=True)
    _run(tracker, 60, "best at low V", 0.42)
    duty = _run(tracker, 100, "best at high V", 1.0)
    assert _of_peak(duty, "best at high V", 1.0) >= 0.85


@pytest.mark.parametrize(
    ("label", "shape", "tick"),
    [("Scan&Track", "best at low V", 4), ("PSO", "best at low V", 2), ("AEE", "best at high V", 8)],
)
def test_verify_sees_a_light_step_during_a_search(label, shape, tick):
    tracker = _bench(label, verify_tolerance=0.1)
    _run(tracker, tick, shape, 1.0)
    duty = _run(tracker, 150, shape, 0.6)
    assert _of_peak(duty, shape, 0.6) >= 0.85


@pytest.mark.parametrize("label", ["Scan&Track", "PSO", "AEE"])
def test_verify_search_ends_while_the_light_keeps_changing(label):
    tracker = _bench(label, verify_tolerance=0.1)
    duty, level = tracker.duty, 1.0
    for _ in range(400):
        level = 0.5 if level == 1.0 else 1.0
        duty = tracker.step(*_read(duty, "one peak", level))
        assert 0.1 <= duty <= 0.9
    duty = _run(tracker, 200, "one peak", 1.0)
    assert _of_peak(duty, "one peak", 1.0) >= 0.85


@pytest.mark.parametrize(
    "cls", [PerturbAndObserve, IncrementalConductance, AdaptivePerturbAndObserve]
)
def test_escape_limits_leaves_the_duty_limit(cls):
    tracker = cls(initial_duty=0.9, min_duty=0.1, max_duty=0.9, escape_limits=True)
    assert _run(tracker, 20, "best at low V", 1.0) < 0.9


SEARCHERS = ["Scan&Track", "PSO", "AEE"]


@pytest.mark.parametrize("label", SEARCHERS)
def test_verify_bounds_the_search_length(label):
    """Random light on every step: at most two searches again, then track."""
    tracker = _bench(label, verify_tolerance=0.1)
    rng = random.Random(0)
    duty, length = tracker.duty, 0
    for _ in range(2000):
        duty = tracker.step(*_read(duty, "one peak", rng.uniform(0.2, 1.0)))
        length = length + 1 if _searching(tracker) else 0
        # Three searches and four checks; a check can wait 10 steps to settle.
        assert length <= 3 * (_search_bound(label) + 2) + 4 * 10


def _search_lengths(tracker, ticks):
    duty, lengths, length = tracker.duty, [], 0
    for _ in range(ticks):
        duty = tracker.step(*_read(duty, "best at high V", 1.0))
        if _searching(tracker):
            length += 1
        elif length:
            lengths.append(length)
            length = 0
    return lengths


def test_two_sided_accept_still_accepts_an_unchanged_point():
    default = _search_lengths(_bench("AEE", rescan_period=50), 400)
    fixed = _search_lengths(_bench("AEE", rescan_period=50, two_sided_accept=True), 400)
    assert fixed == default
    # A search that accepts a remembered point is much shorter than the first.
    assert fixed[1] < fixed[0] / 2


@pytest.mark.parametrize(
    "cls", [PerturbAndObserve, IncrementalConductance, AdaptivePerturbAndObserve]
)
def test_escape_limits_leaves_the_lower_duty_limit(cls):
    tracker = cls(initial_duty=0.1, min_duty=0.1, max_duty=0.9, escape_limits=True)
    tracker.step(20.0, 0.5)
    # Less power after the step up: back down to the limit.
    assert tracker.step(19.0, 0.5) == pytest.approx(0.1)
    assert tracker.step(19.0, 0.5) > 0.1


@pytest.mark.parametrize("label", SEARCHERS)
def test_verify_ignores_readings_that_are_still_settling(label):
    """A lagging converter in steady light does not look like a light change."""
    tracker = _bench(label, verify_tolerance=0.1)
    # Each reading moves half of the way to the new point.
    duty, v, i, rechecks = tracker.duty, 0.0, 0.0, 0
    for _ in range(300):
        v_end, i_end = _read(duty, "one peak", 1.0)
        v, i = v + 0.5 * (v_end - v), i + 0.5 * (i_end - i)
        duty = tracker.step(v, i)
        rechecks = max(rechecks, tracker._check._rechecks)

    assert rechecks == 0


@pytest.mark.parametrize("label", SEARCHERS)
def test_verify_sees_a_light_step_in_the_first_search(label):
    """The first check reads the start duty, not the first duty of the search."""
    tracker = _bench(label, verify_tolerance=0.1)
    duty, rechecks = tracker.duty, 0
    for tick in range(300):
        duty = tracker.step(*_read(duty, "one peak", 1.0 if tick < 5 else 0.3))
        rechecks = max(rechecks, tracker._check._rechecks)

    assert rechecks == 1
    # A finished check gives the next search both retries again.
    assert tracker._check._rechecks == 0


@pytest.mark.parametrize("label", SEARCHERS)
def test_verify_starts_fresh_at_a_second_search(label):
    """A restart takes a new first reading, and keeps both retries for itself."""
    tracker = _bench(label, start=0.5, verify_tolerance=0.1)
    _run(tracker, 200, "one peak", 1.0)
    check = tracker._check
    old = check.before

    duty, befores, rechecks = tracker.duty, [], 0
    for _ in range(200):
        duty = tracker.step(*_read(duty, "one peak", 0.4))
        befores.append(check.before)
        rechecks = max(rechecks, check._rechecks)

    assert None in befores  # begin() ran again
    assert check.before < 0.6 * old
    assert rechecks <= 2
    assert check._rechecks == 0


def test_two_sided_accept_fails_only_where_no_memory_fails():
    """A sample of the step family: no run is lost because of a remembered point."""
    lights = list(FAMILIES["steps"]())[::7]

    def bad(**extra):
        lost = set()
        for n, run in enumerate(lights):
            params = {**BENCH_TUNING["params"]["AEE"], **extra}
            tracker = AntExploreExploit(initial_duty=0.5, min_duty=0.1, max_duty=0.9, **params)
            duty, tail = tracker.duty, []
            for light in run:
                duty = tracker.step(*_family_read(duty, light))
                tail.append(_fraction(duty, light))
            if min(tail[-20:]) < 0.85:
                lost.add(n)
        return lost

    no_memory = bad(memory_size=0)
    assert bad(two_sided_accept=True) == no_memory
    assert bad() > no_memory


@pytest.mark.parametrize("label", SEARCHERS)
def test_verify_ignores_a_change_of_a_duty_with_almost_no_power(label):
    """A duty that reads almost no power is noise: it must not start a second search."""
    reads = []

    tracker = _bench(label, start=0.1, verify_tolerance=0.1)
    duty, rechecks = tracker.duty, 0
    for _ in range(200):
        v, i = _read(duty, "one peak", 1.0)
        # The first check reads mid range, whatever the start duty.
        if duty == pytest.approx(0.5):
            reads.append(duty)
            # Little power, in pairs that agree, and different each time.
            v, i = 20.0, 0.001 * (1 + len(reads) // 2)
        duty = tracker.step(v, i)
        rechecks = max(rechecks, tracker._check._rechecks)

    # The check duty was read before the search and after it.
    assert len(reads) >= 4
    assert rechecks == 0


def test_the_family_table_of_the_sim_script_applies_the_options():
    default = tracker_fixes_sim._family(("InCond", {}, "steps"))
    escape = tracker_fixes_sim._family(("InCond", tracker_fixes_sim.ESCAPE, "steps"))
    assert default != escape
