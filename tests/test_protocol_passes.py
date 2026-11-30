"""Planning by passes: each pass has one run of each treatment, in random
order, between two reference sweeps."""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mpp_sdk.sessions import Plan, PlanItem, get_protocol, plan_session
from mpp_sdk.sessions import protocol as proto
from mpp_sdk.sessions.naming import LABEL_MAX_LEN, record_label, session_prefix
from mpp_sdk.sessions.scan import find_private_text, is_auto_label

BENCH = Path(__file__).resolve().parent.parent / "data" / "bench" / "two_panels_50R_20261017"
PASSES = get_protocol("two-panel-static-passes")
PILOT = get_protocol("two-panel-pilot-passes")
LAMP = {"alpha_deg": 60}
LOCAL = ("P&O", "InCond", "Fuzzy")
D0 = (0.20, 0.35, 0.50)
ALL = (*LOCAL, "Scan&Track", "PSO")


def _eight(passes: int = 12) -> proto.Protocol:
    """Eight treatments in a pass: two fixed start duties for each local
    algorithm, plus Scan&Track and PSO. No preset has this design."""
    algorithms = (
        *(proto.AlgoPlan(a, (0.20, 0.50), passes) for a in LOCAL),
        proto.AlgoPlan("Scan&Track", (0.5,), passes),
        proto.AlgoPlan("PSO", (0.5,), passes, uses_seed=True),
    )
    scenario = proto.Scenario("S2", "Eight treatments", algorithms, 40.0, passes=passes)
    return proto.Protocol("eight", "Eight", 1, (), (proto.Block(45, scenario),))


def _runs(plan, block=None):
    return [i for i in plan.items if i.kind == "run" and (block is None or i.block == block)]


def _sweeps(plan, block):
    return [i for i in plan.items if i.kind == "sweep" and i.block == block]


def _by_pass(plan, block):
    out: dict[int, list[PlanItem]] = {}
    for r in _runs(plan, block):
        out.setdefault(r.pass_no, []).append(r)
    return out


def test_each_pass_has_each_treatment_once():
    plan = plan_session(PASSES, seed=1)
    for block in ("b90", "b45"):
        passes = _by_pass(plan, block)
        assert sorted(passes) == list(range(1, 13))
        for runs in passes.values():
            assert sorted(r.algorithm for r in runs) == sorted(ALL)
    assert plan.counts() == {"sweep": 26, "run": 120, "operator": 2}
    assert PASSES.n_runs == 120


def test_sweep_count_is_passes_plus_one():
    plan = plan_session(PASSES, seed=1)
    assert len(_sweeps(plan, "b90")) == proto.PASSES_S1 + 1
    assert len(_sweeps(plan, "b45")) == proto.PASSES_S2 + 1
    assert len(_sweeps(plan_session(PILOT, seed=1), "b90")) == proto.PILOT_PASSES + 1


def test_both_references_are_the_sweeps_around_the_pass():
    plan = plan_session(PASSES, seed=1)
    items = plan.items
    pos = {i.id: n for n, i in enumerate(items)}
    for r in _runs(plan):
        n = pos[r.id]
        before = max(k for k in range(n) if items[k].kind == "sweep")
        after = min(k for k in range(n + 1, len(items)) if items[k].kind == "sweep")
        assert r.curve_ref == items[before].id
        assert r.curve_ref_after == items[after].id
        assert items[before].block == items[after].block == r.block


def test_pass_number_of_runs_and_sweeps():
    plan = plan_session(PASSES, seed=1)
    for block in ("b90", "b45"):
        sweeps = _sweeps(plan, block)
        assert sweeps[0].id == f"{block}-sweep-before" and sweeps[0].pass_no is None
        assert [s.pass_no for s in sweeps[1:]] == list(range(1, 13))
        assert [s.name for s in sweeps[1:]] == [f"sweep-{block}-after-r{p}" for p in range(1, 13)]
    assert all(i.pass_no is None for i in plan.items if i.kind == "operator")


def test_seed_reproducible_and_changes_order():
    a = plan_session(PASSES, seed=1)
    assert a == plan_session(PASSES, seed=1)
    b = plan_session(PASSES, seed=2)
    assert [i.name for i in a.items] != [i.name for i in b.items]


@pytest.mark.parametrize("seed", [1, 2, 99])
def test_start_duty_comes_from_the_pass_number_only(seed):
    plan = plan_session(PASSES, seed=seed)
    for block in ("b90", "b45"):
        for p, runs in _by_pass(plan, block).items():
            local = {r.initial_duty for r in runs if r.algorithm in LOCAL}
            assert local == {D0[(p - 1) % 3]}
            assert {r.initial_duty for r in runs if r.algorithm not in LOCAL} == {0.5}
        for algo in LOCAL:
            duties = Counter(r.initial_duty for r in _runs(plan, block) if r.algorithm == algo)
            assert duties == {0.20: 4, 0.35: 4, 0.50: 4}


def test_one_shuffle_per_pass_is_the_only_draw():
    # The start duty must not use the generator: the order is the one of a
    # generator that only shuffles the treatments of each pass.
    seed = 7
    plan = plan_session(PASSES, seed=seed)
    rng = random.Random(seed)
    expected = []
    for block in PASSES.blocks:
        for _ in range(block.scenario.passes):
            order = list(ALL)
            rng.shuffle(order)
            expected.extend(order)
    assert [r.algorithm for r in _runs(plan)] == expected


def test_repeats_must_equal_passes():
    with pytest.raises(ValueError, match="repeats must equal passes"):
        proto.Scenario("S", "s", (proto.AlgoPlan("P&O", (0.5,), 5),), 30.0, passes=4)
    with pytest.raises(ValueError, match="repeats must equal passes"):
        proto.Scenario(
            "S",
            "s",
            (proto.AlgoPlan("P&O", D0, 4, cycle_d0=True), proto.AlgoPlan("PSO", (0.5,), 3)),
            30.0,
            passes=4,
        )


def test_cycling_algorithms_need_the_same_duties_and_no_offset():
    with pytest.raises(ValueError, match="same start duties and no offset"):
        proto.Scenario(
            "S",
            "s",
            tuple(
                proto.AlgoPlan(a, D0, 4, cycle_d0=True, d0_offset=i) for i, a in enumerate(LOCAL)
            ),
            30.0,
            passes=4,
        )
    with pytest.raises(ValueError, match="same start duties and no offset"):
        proto.Scenario(
            "S",
            "s",
            (
                proto.AlgoPlan("P&O", D0, 4, cycle_d0=True),
                proto.AlgoPlan("InCond", (0.20, 0.50), 4, cycle_d0=True),
            ),
            30.0,
            passes=4,
        )


def test_bad_pass_scenarios_are_refused():
    with pytest.raises(ValueError, match="same treatment twice"):
        proto.Scenario(
            "S",
            "s",
            (proto.AlgoPlan("P&O", (0.5,), 4), proto.AlgoPlan("P&O", (0.5,), 4)),
            30.0,
            passes=4,
        )
    with pytest.raises(ValueError, match="dynamic"):
        proto.Scenario(
            "S", "s", (proto.AlgoPlan("P&O", (0.5,), 4),), 40.0, (1.0, 0.5), 20.0, passes=4
        )
    with pytest.raises(ValueError, match="passes"):
        proto.Scenario("S", "s", (), 30.0, passes=-1)


def test_ids_and_names_unique_and_json_round_trip():
    plan = plan_session(PASSES, seed=5, lamp={"alpha_deg": 60, "warmup_s": 4})
    for values in ([i.id for i in plan.items], [i.name for i in plan.items]):
        assert len(set(values)) == len(values)
    again = Plan.from_dict(json.loads(json.dumps(plan.to_dict())))
    assert again == plan
    run = next(i for i in again.items if i.kind == "run")
    assert run.pass_no == 1 and run.curve_ref_after == "b90-sweep-after-r1"


@pytest.mark.parametrize("protocol", [PASSES, PILOT, _eight()], ids=lambda p: p.id)
def test_names_pass_the_scanner_and_the_length_limit(protocol):
    prefix = session_prefix(protocol.id, datetime(2026, 11, 29, 14, 23, tzinfo=UTC))
    # A three-digit angle is the longest block id.
    angles = tuple(135 for _ in protocol.blocks[:1]) + tuple(b.b_angle for b in protocol.blocks[1:])
    for plan in (plan_session(protocol, seed=1), plan_session(protocol, seed=1, b_angles=angles)):
        for item in plan.items:
            label = record_label(prefix, item)
            assert len(label) <= LABEL_MAX_LEN, label
            assert is_auto_label(label), label
            assert find_private_text(label) == [], label
            assert proto._SAFE.fullmatch(item.name), item.name


def test_names_use_the_repeat_token_for_the_pass():
    names = {i.name for i in plan_session(PASSES, seed=1).items}
    assert {"incond-b45-d035-r2", "incond-b45-d020-r10", "scan-b45-r12", "pso-b90-r1"} <= names
    assert "sweep-b45-after-r12" in names and "sweep-b45-before" in names


def test_block_is_the_same_as_the_current_preset():
    current = plan_session(get_protocol("two-panel-static"), seed=1)
    plan = plan_session(PASSES, seed=1)
    assert {i.block for i in plan.items} == {i.block for i in current.items} == {"b90", "b45"}
    assert [i.id for i in plan.items if i.kind == "operator"] == [
        i.id for i in current.items if i.kind == "operator"
    ]
    assert {i.block for i in plan_session(PILOT, seed=1).items} == {"b90"}


def test_plan_without_the_new_fields_still_loads():
    d = plan_session(PASSES, seed=1).to_dict()
    for item in d["items"]:
        item.pop("pass_no", None)
        item.pop("curve_ref_after", None)
    old = Plan.from_dict(json.loads(json.dumps(d)))
    assert all(i.pass_no is None and i.curve_ref_after is None for i in old.items)
    # A plan without passes does not write the fields, so older code reads it.
    current = plan_session(get_protocol("two-panel-static"), seed=1).to_dict()
    assert all("pass_no" not in i and "curve_ref_after" not in i for i in current["items"])
    assert all(i.pass_no is None for i in Plan.from_dict(current).items)


def test_new_fields_survive_the_export(tmp_path):
    from mpp_sdk.reports import load_from_directory
    from mpp_sdk.sessions.export import export_session_bundle

    session, curves, runs = load_from_directory(BENCH)
    plan = plan_session(PILOT, seed=1)
    session = replace(session, plan=plan.to_dict(), protocol_id=PILOT.id)
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    items = json.loads((out / "session.json").read_text())["plan"]["items"]
    assert [(i.get("pass_no"), i.get("curve_ref_after")) for i in items] == [
        (i.pass_no, i.curve_ref_after) for i in plan.items
    ]


def test_lamp_safety():
    for protocol in (PASSES, PILOT, _eight()):
        plan = plan_session(protocol, seed=1, lamp=LAMP)
        assert plan.lamp_problems() == []
        assert all(i.lamp for i in plan.items if i.kind != "operator")


def test_pso_seeds_distinct_and_others_none():
    runs = _runs(plan_session(PASSES, seed=3))
    seeds = [r.seed for r in runs if r.algorithm == "PSO"]
    assert len(seeds) == 24 and len(set(seeds)) == 24
    assert all(r.seed is None for r in runs if r.algorithm != "PSO")


# Computed on commit 1e2840b, before planning by passes existed. Only the
# fields that fix the order and the identity of an item, so a change of the
# time estimates does not break this.
_BEFORE = {
    "single-panel": "42e73506ba8c003e915068e9a2e76b3b9f5df00543fe08b4203a775b7d578c94",
    "two-panel-static": "35d8da45bf39aac33bc726f4a7e52a9d708e47e0ea0bacbd1c0d48031b38de1c",
    "two-panel-dynamic": "43568347ae9b3195e2a78cfdc0cb860a88d3fe6bd653bd6cce655c5e35a133ca",
    "two-panel-full": "a37bd26fcb30a363937d3e01ad433eb1667c6ee748f01a44fc0552b6c36afdfe",
}
_HASHED = ("id", "name", "kind", "algorithm", "initial_duty", "seed", "curve_ref")


@pytest.mark.parametrize("protocol_id", sorted(_BEFORE))
def test_presets_without_passes_give_the_same_plan_as_before(protocol_id):
    protocol = get_protocol(protocol_id)
    plan = plan_session(protocol, seed=1, lamp=LAMP if protocol.needs_lamp else None)
    rows = [[getattr(i, k) for k in _HASHED] for i in plan.items]
    text = json.dumps(rows, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(text.encode()).hexdigest() == _BEFORE[protocol_id]
    assert all(i.pass_no is None and i.curve_ref_after is None for i in plan.items)


def test_eight_treatments_in_a_pass():
    protocol = _eight()
    assert protocol.n_runs == 96
    plan = plan_session(protocol, seed=1)
    assert plan.counts() == {"sweep": 13, "run": 96, "operator": 1}
    expected = sorted(
        [(a, d) for a in LOCAL for d in (0.20, 0.50)] + [("Scan&Track", 0.5), ("PSO", 0.5)]
    )
    for runs in _by_pass(plan, "b45").values():
        assert sorted((r.algorithm, r.initial_duty) for r in runs) == expected
    names = [i.name for i in plan.items]
    assert len(set(names)) == len(names)
    assert {"po-b45-d020-r12", "po-b45-d050-r12", "scan-b45-r12"} <= set(names)
    assert plan != plan_session(protocol, seed=2)


def test_pilot_is_sweep_run_sweep():
    plan = plan_session(PILOT, seed=1)
    assert plan.counts() == {"sweep": 11, "run": 10, "operator": 1}
    kinds = [i.kind for i in plan.items]
    assert kinds == ["operator", "sweep", *(["run", "sweep"] * 10)]
    runs = _runs(plan)
    assert {r.algorithm for r in runs} == {"P&O"}
    assert {r.initial_duty for r in runs} == set(proto.PILOT_D0)
    assert [r.name for r in runs] == [f"po-b90-r{p}" for p in range(1, 11)]
