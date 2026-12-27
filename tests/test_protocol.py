import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mpp_sdk.sessions import (
    Plan,
    SessionRecord,
    get_protocol,
    list_protocols,
    plan_session,
    run_label,
)
from mpp_sdk.sessions import protocol as proto

ROOT = Path(__file__).resolve().parent.parent
TWO = get_protocol("two-panel-static")


def _runs(plan, block=None):
    return [i for i in plan.items if i.kind == "run" and (block is None or i.block == block)]


def test_counts():
    plan = plan_session(TWO, seed=1)
    assert len(_runs(plan, "b90")) == 55
    assert len(_runs(plan, "b45")) == 50
    assert plan.counts() == {"sweep": 4, "run": 105, "operator": 2}
    assert TWO.n_runs == 105
    single = plan_session(get_protocol("single-panel"), seed=1)
    assert single.counts() == {"sweep": 2, "run": 55, "operator": 0}


def test_sweeps_surround_each_block_and_operator_comes_first():
    items = plan_session(TWO, seed=1).items
    for block in ("b90", "b45"):
        idx = [n for n, i in enumerate(items) if i.block == block]
        assert items[idx[0]].kind == "operator"
        assert items[idx[1]].id == f"{block}-sweep-before"
        assert items[idx[-1]].id == f"{block}-sweep-after"
    assert "45 degrees" in items[[i.id for i in items].index("b45-operator")].text


def test_seed_reproducible_and_changes_order():
    a = plan_session(TWO, seed=1)
    assert a == plan_session(TWO, seed=1)
    b = plan_session(TWO, seed=2)
    assert [i.name for i in a.items] != [i.name for i in b.items]


def test_pso_seeds_distinct_and_others_none():
    runs = _runs(plan_session(TWO, seed=3))
    seeds = [r.seed for r in runs if r.algorithm == "PSO"]
    assert len(seeds) == 15 and len(set(seeds)) == 15
    assert all(r.seed is None for r in runs if r.algorithm != "PSO")


def test_curve_ref_points_to_earlier_sweep():
    plan = plan_session(TWO, seed=1)
    pos = {i.id: n for n, i in enumerate(plan.items)}
    for r in _runs(plan):
        assert plan.items[pos[r.curve_ref]].kind == "sweep"
        assert pos[r.curve_ref] < pos[r.id]
        assert r.control_period_ms == 100.0


def test_labels_unique_and_safe():
    plan = plan_session(TWO, seed=1)
    names = [i.name for i in plan.items]
    assert len(set(names)) == len(names)
    assert all(re.fullmatch(r"[a-z0-9][a-z0-9_-]*", n) for n in names)
    assert run_label("P&O", "b45", 0.35, 2) == "po-b45-d035-r2"


def test_json_round_trip():
    plan = plan_session(TWO, seed=5, lamp={"alpha_deg": 60, "warmup_s": 4})
    again = Plan.from_dict(json.loads(json.dumps(plan.to_dict())))
    assert again == plan


def test_lamp_safety():
    assert plan_session(TWO, seed=1, lamp={"power": 0.5}).lamp_problems() == []
    assert plan_session(TWO, seed=1).lamp_problems() == []
    long = proto.Protocol(
        "x",
        "x",
        1,
        (),
        (proto.Block(None, proto.Scenario("S", "S", (proto.AlgoPlan("P&O", (0.5,), 1),), 120.0)),),
    )
    with pytest.raises(ValueError, match="lamp limits"):
        plan_session(long, seed=1, lamp={"power": 0.5})
    with pytest.raises(ValueError):
        plan_session(TWO, seed=1, lamp={"power": 0.5, "alpha_deg": 10})


def test_lamp_constants_match_server_limits():
    text = (ROOT / "scripts/curve_tracer/limits.py").read_text()
    for name, value in (
        ("_LAMP_STEP_MAX_ON_S", proto.LAMP_STEP_MAX_ON_S),
        ("_LAMP_STEP_MARGIN_S", proto.LAMP_STEP_MARGIN_S),
        ("_LAMP_WARMUP_DEFAULT_S", proto.LAMP_WARMUP_DEFAULT_S),
        ("_LAMP_WARMUP_MAX_S", proto.LAMP_WARMUP_MAX_S),
    ):
        assert float(re.search(rf"^{name} = ([\d.]+)", text, re.M).group(1)) == value


def test_b_angles_override():
    plan = plan_session(TWO, seed=1, b_angles=(90, 30))
    assert {i.block for i in plan.items} == {"b90", "b30"}
    with pytest.raises(ValueError):
        plan_session(TWO, seed=1, b_angles=(90,))


def test_registry():
    assert {p.id for p in list_protocols()} == {
        "single-panel",
        "two-panel-static",
        "two-panel-dynamic",
        "two-panel-full",
        "two-panel-static-passes",
        "two-panel-pilot-passes",
        "two-panel-angles-passes",
        "one-hour",
        "one-hour-two-peaks-first",
        "comparison",
        "comparison-two-peaks-first",
        "rehearsal",
        "rehearsal-two-peaks",
        "recall",
        "comparison-recall",
        "comparison-recall-two-peaks-first",
        "recall-new-levels",
        "aee-v2",
        "replication",
    }
    with pytest.raises(KeyError, match="unknown protocol"):
        get_protocol("nope")
    for p in list_protocols():
        assert {s.check for s in p.setup if s.check} <= set(proto.CHECK_KEYS)


def _record(**extra) -> dict:
    now = datetime.now(UTC).isoformat()
    return {
        "schema": 1,
        "id": "s1",
        "title": "t",
        "template_id": "x",
        "template_version": 1,
        "setup": "full",
        "created_at": now,
        "updated_at": now,
        "fields": {},
        "steps": [],
        **extra,
    }


def test_session_record_with_and_without_protocol():
    old = SessionRecord.from_dict(_record())
    assert old.protocol_id is None and old.plan is None
    assert "plan" not in old.to_dict() and "protocol_id" not in old.to_dict()
    plan = plan_session(TWO, seed=1).to_dict()
    new = SessionRecord.from_dict(_record(protocol_id=TWO.id, plan=plan))
    assert SessionRecord.from_dict(new.to_dict()) == new
    assert new.to_dict()["plan"] == plan


def _run_protocol(duration):
    return proto.Protocol(
        "x",
        "x",
        1,
        (),
        (
            proto.Block(
                None, proto.Scenario("S", "S", (proto.AlgoPlan("P&O", (0.5,), 1),), duration)
            ),
        ),
    )


def test_lamp_margin_boundary():
    lamp = {"power": 0.5, "warmup_s": 3.0}
    assert plan_session(_run_protocol(102.0), seed=1, lamp=lamp).lamp_problems() == []
    with pytest.raises(ValueError, match="lamp limits"):
        plan_session(_run_protocol(102.1), seed=1, lamp=lamp)


@pytest.mark.parametrize(
    "lamp",
    [
        {"alpha_deg": 180},
        {"alpha_deg": -1},
        {"power": 0},
        {"power": 1.1},
        {"power": 0.5, "warmup_s": -0.1},
        {"power": 0.5, "warmup_s": 30.1},
        {},
    ],
)
def test_bad_lamp_refused(lamp):
    with pytest.raises(ValueError):
        plan_session(TWO, seed=1, lamp=lamp)


@pytest.mark.parametrize(
    "lamp",
    [
        {"alpha_deg": 0},
        {"alpha_deg": 179.9},
        {"power": 1},
        {"power": 0.01},
        {"power": 0.5, "warmup_s": 0},
        {"power": 0.5, "warmup_s": 30},
    ],
)
def test_edge_lamp_accepted(lamp):
    assert plan_session(TWO, seed=1, lamp=lamp).items[0].kind == "operator"


def test_s2_start_duties_balanced():
    from collections import Counter

    runs = _runs(plan_session(TWO, seed=1), "b45")
    for algo in ("P&O", "InCond", "Fuzzy"):
        assert sorted(Counter(r.initial_duty for r in runs if r.algorithm == algo).values()) == [
            3,
            3,
            4,
        ]
    total = Counter(r.initial_duty for r in runs if r.algorithm in ("P&O", "InCond", "Fuzzy"))
    assert set(total.values()) == {10}


@pytest.mark.parametrize(("preset", "angle"), [("rehearsal", 90), ("rehearsal-two-peaks", 57)])
def test_the_rehearsal_runs_each_tracker_once_at_one_angle(preset, angle):
    plan = plan_session(get_protocol(preset), seed=1)
    runs = [i for i in plan.items if i.kind == "run"]
    assert {i.b_angle for i in runs} == {angle}
    for block in {i.block for i in runs}:
        here = [i.algorithm for i in runs if i.block == block]
        assert len(here) == len(set(here)) == 7
    assert len(runs) == 14
    # The operator sets panel B once, and no lamp limit is broken.
    assert len([i for i in plan.items if i.kind == "operator"]) == 1
    assert plan.lamp_problems() == []
    assert plan.total_with_cooling_seconds < 20 * 60


@pytest.mark.parametrize(
    ("preset", "first"), [("comparison", 90), ("comparison-two-peaks-first", 57)]
)
def test_the_comparison_presets_measure_every_tracker_in_one_session(preset, first):
    plan = plan_session(get_protocol(preset), seed=1)
    runs = [i for i in plan.items if i.kind == "run"]
    blocks = list(dict.fromkeys(i.block for i in plan.items if i.kind == "run"))
    other = 57 if first == 90 else 90
    assert blocks == [f"b{first}", f"dyn{first}", f"b{other}", f"dyn{other}"]
    assert {i.algorithm for i in runs} == {
        "P&O",
        "Adaptive P&O",
        "InCond",
        "Fuzzy",
        "Scan&Track",
        "PSO",
        "AEE",
    }
    for block in blocks:
        here = [i for i in runs if i.block == block]
        assert len(here) == 7 * (3 if block.startswith("dyn") else 11)
    # Panel B moves only once, and no lamp limit is broken.
    assert len([i for i in plan.items if i.kind == "operator"]) == 2
    assert plan.lamp_problems() == []
