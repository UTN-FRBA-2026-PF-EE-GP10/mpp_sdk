"""The preset for all panel B angles (planned by passes)."""

from __future__ import annotations

import pytest

from mpp_sdk.io.dimmer import BOARD_LAMP_POWER
from mpp_sdk.sessions import get_protocol, plan_session

ANGLES = get_protocol("two-panel-angles-passes")


def _runs(plan):
    return [i for i in plan.items if i.kind == "run"]


def test_default_plan_has_three_angles_and_ten_passes():
    plan = plan_session(ANGLES, seed=1)
    assert plan.counts() == {"sweep": 33, "run": 150, "operator": 3}
    assert [i.block for i in plan.items if i.kind == "operator"] == ["b90", "b75", "b57"]
    assert plan.items[0].text == "Set panel B to 90 degrees, then press Continue. The lamp is off."
    assert {r.initial_duty for r in _runs(plan)} == {0.5}
    assert {(r.block, r.duration_s) for r in _runs(plan)} == {
        ("b90", 40.0),
        ("b75", 40.0),
        ("b57", 40.0),
    }
    assert all(r.lamp["power"] == BOARD_LAMP_POWER for r in _runs(plan))
    assert all(r.curve_ref and r.curve_ref_after for r in _runs(plan))
    assert plan.lamp_problems() == []


def test_each_pass_has_each_algorithm_once():
    runs = _runs(plan_session(ANGLES, seed=2, b_angles=(88, 47), passes=3))
    assert len(runs) == 30
    for block in ("b88", "b47"):
        for p in (1, 2, 3):
            algos = [r.algorithm for r in runs if (r.block, r.pass_no) == (block, p)]
            assert sorted(algos) == sorted(["P&O", "InCond", "Fuzzy", "Scan&Track", "PSO"])
    assert len({r.seed for r in runs if r.algorithm == "PSO"}) == 6


@pytest.mark.parametrize(
    "kwargs",
    [
        {"b_angles": ()},
        {"b_angles": (90, 90)},
        {"b_angles": (91,)},
        {"b_angles": (-1,)},
        {"b_angles": (None,)},
        {"b_angles": tuple(range(7))},
        {"passes": 0},
        {"passes": 21},
    ],
)
def test_bad_values_are_refused(kwargs):
    with pytest.raises(ValueError):
        plan_session(ANGLES, seed=1, **kwargs)


def test_other_presets_refuse_passes():
    with pytest.raises(ValueError, match="fixed number of passes"):
        plan_session(get_protocol("two-panel-static"), seed=1, passes=2)
