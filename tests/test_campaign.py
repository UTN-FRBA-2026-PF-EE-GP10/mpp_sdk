"""Campaign statistics on synthetic sessions with a known answer."""

from __future__ import annotations

from dataclasses import replace

import pytest

from mpp_sdk.reports import campaign as camp
from tests.passes_session import build

# Steady-state efficiency [%] put into the runs of each algorithm, plus a small
# change from pass to pass that is the same for all (paired data).
LEVEL = {"P&O": 95.0, "InCond": 95.3, "Fuzzy": 92.0, "Scan&Track": 97.0, "PSO": 98.0}


@pytest.fixture(scope="module")
def session_data():
    """A static passes session whose runs have the efficiencies of `LEVEL`."""
    session, curves, runs = build("two-panel-static-passes")
    for row in camp.run_rows(session, curves, runs):
        power = row.ref.p_mpp * (LEVEL[row.run.algorithm] + 0.01 * row.info.pass_no) / 100
        samples = tuple(replace(s, current=power / s.voltage) for s in row.run.samples)
        runs[row.run_id] = replace(row.run, samples=samples)
    # One run of pass 3 at 45 degrees did not finish: that pass is incomplete.
    lost = next(
        r.run_id
        for r in camp.run_rows(session, curves, runs)
        if r.info.block == "b45" and r.info.pass_no == 3 and r.run.algorithm == "PSO"
    )
    runs[lost] = replace(runs[lost], aborted=True)
    return session, curves, runs


def test_reference_is_interpolated_between_the_two_sweeps(session_data):
    rows = [r for r in camp.run_rows(*session_data) if r.info.block == "b90"]
    first = [r for r in rows if r.info.pass_no == 1]
    powers = [r.ref.p_mpp for r in first]
    # The sweep falls 1 % in the pass, so the reference falls run by run.
    assert first[0].ref.p_before == pytest.approx(6.0, rel=1e-4)
    assert first[0].ref.p_after == pytest.approx(5.94, rel=1e-4)
    assert powers == sorted(powers, reverse=True) and 5.94 < powers[-1] < powers[0] < 6.0
    n = len(first)  # equal planned durations: the middles are evenly spaced
    assert powers[0] == pytest.approx(6.0 - 0.06 * 0.5 / n, rel=1e-4)


def test_tables_and_tests_give_the_known_answer(session_data, monkeypatch):
    monkeypatch.setattr(camp, "PRIMARY_FRIEDMAN", "chi2")  # the exact test takes seconds
    wide, side = camp.analyse(*session_data)
    assert (wide.angle, side.angle) == (90, 45)
    for name, level in LEVEL.items():
        assert wide.summaries[camp.PRIMARY, name].median == pytest.approx(level + 0.065)
    tests = wide.tests[camp.PRIMARY]
    assert (tests.n, tests.dropped) == (12, 0) and tests.friedman.p_value < 0.001
    pairs = {frozenset((p.a, p.b)): p for p in tests.pairs}
    close, far = pairs[frozenset(("P&O", "InCond"))], pairs[frozenset(("P&O", "Fuzzy"))]
    assert abs(close.difference.estimate) == pytest.approx(0.3)
    assert abs(far.difference.estimate) == pytest.approx(3.0)
    assert close.equivalence.equivalent and not far.equivalence.equivalent
    assert far.p_holm < 0.05
    assert not wide.above
    partial = side.tests[camp.PRIMARY]
    assert (partial.n, partial.dropped) == (11, 1)
    # Only the pairs of the algorithm that lost a run lose that pass.
    assert {p.n for p in partial.pairs if "PSO" in (p.a, p.b)} == {11}
    assert {p.n for p in partial.pairs if "PSO" not in (p.a, p.b)} == {12}
    assert all(p.equivalence is None for p in partial.pairs)  # two peaks


def test_a_run_that_never_settles_is_censored_and_small_n_is_flagged():
    session, curves, runs = build("two-panel-static-passes")
    slow = next(rid for rid, run in runs.items() if run.algorithm == "PSO")
    # Low enough never to settle, high enough not to count as a dropout.
    stuck = tuple(replace(s, current=s.current * 0.75) for s in runs[slow].samples)
    runs[slow] = replace(runs[slow], samples=stuck)
    rows = camp.run_rows(session, curves, runs)
    block = next(r.info.block for r in rows if r.run_id == slow)
    few = [r for r in rows if r.info.block == block and r.info.pass_no <= 5]
    res = next(a for a in camp.analyse(session, curves, runs, few) if a.block == block)
    # Five passes: the lost settling time is worst, and no pair can reach 0.05.
    assert res.settled["PSO"] == 4 and res.summaries["settling_s", "PSO"].n == 5
    assert res.tests["settling_s"].n == 5
    assert camp.smallest_holm_p(res.tests[camp.PRIMARY].pairs) == pytest.approx(10 / 16)
