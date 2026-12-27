"""The one-hour preset: static blocks by passes, then the dynamic lamp block."""

from __future__ import annotations

import pytest

from mpp_sdk.sessions import get_protocol, plan_session

LOCAL = {"P&O", "InCond", "Fuzzy"}


@pytest.fixture(scope="module")
def plan():
    return plan_session(get_protocol("one-hour"), seed=1)


def _runs(plan, block):
    return [i for i in plan.items if i.kind == "run" and i.block == block]


def test_counts_and_order(plan):
    assert plan.counts() == {"sweep": 14, "run": 40, "operator": 2}
    assert list(dict.fromkeys(i.block for i in plan.items)) == ["b90", "dyn", "b57"]
    # Panel B is set once for the 90 degree blocks and moved once to 57.
    assert [i.block for i in plan.items if i.kind == "operator"] == ["b90", "b57"]
    assert [len(_runs(plan, b)) for b in ("b90", "dyn", "b57")] == [15, 10, 15]


def test_57_first_has_the_same_work_and_one_tilt(plan):
    other = plan_session(get_protocol("one-hour-two-peaks-first"), seed=1)
    assert other.counts() == plan.counts()
    assert list(dict.fromkeys(i.block for i in other.items)) == ["b57", "b90", "dyn"]
    assert [i.block for i in other.items if i.kind == "operator"] == ["b57", "b90"]
    assert other.total_with_cooling_seconds <= 3600
    assert other.lamp_problems() == []


@pytest.mark.parametrize("block", ["b57", "b90"])
def test_static_runs_rotate_the_start_duty(plan, block):
    runs = _runs(plan, block)
    assert {r.duration_s for r in runs} == {15.0}
    for algorithm in {r.algorithm for r in runs}:
        duties = {r.pass_no: r.initial_duty for r in runs if r.algorithm == algorithm}
        rotated = {1: 0.35, 2: 0.5, 3: 0.7}
        assert duties == (rotated if algorithm in LOCAL else dict.fromkeys((1, 2, 3), 0.5))


def test_dynamic_runs(plan):
    runs = _runs(plan, "dyn")
    assert len(runs) == 10 and {r.duration_s for r in runs} == {48.0}
    for r in runs:
        assert [p["start_s"] for p in r.lamp_profile] == [0, 12, 24, 36]
        # The dimmer can only fire between 30 and about 153 degrees.
        assert all(30 <= p["alpha_deg"] <= 153 for p in r.lamp_profile)
    # One reference sweep for each level, before and after the runs.
    assert sum(i.kind == "sweep" and i.block == "dyn" for i in plan.items) == 6


@pytest.mark.parametrize("seed", range(5))
def test_fits_in_one_hour_with_cooling(seed):
    plan = plan_session(get_protocol("one-hour"), seed=seed)
    assert plan.estimated_cooling_seconds > 0
    assert plan.total_with_cooling_seconds <= 3600
    assert plan.lamp_problems() == []


def test_dynamic_block_stays_above_the_lamp_floor(plan):
    from mpp_sdk.sessions.protocol import ONE_HOUR_FRACTIONS

    assert ONE_HOUR_FRACTIONS == (1.0, 0.6, 0.42, 1.0)
    # The bench sweep aborts below a lamp power of about 0.19.
    assert 0.59 * min(ONE_HOUR_FRACTIONS) >= 0.2
    assert plan.total_with_cooling_seconds <= 3600
