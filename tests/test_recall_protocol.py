from datetime import UTC, datetime

import pytest

from harness.common import BENCH_TUNING, algorithm_specs
from mpp_sdk.reports import passes as ps
from mpp_sdk.reports import plain
from mpp_sdk.runs.loop import _algorithm_params
from mpp_sdk.sessions import naming
from mpp_sdk.sessions.protocol import Plan, get_protocol, plan_session

pytest.importorskip("fastapi")  # run_exec belongs to the workbench server (mpp-sdk[web])
from scripts.curve_tracer.run_exec import check_algorithm_params  # noqa: E402

LAMP = {"power": 0.59}


def _plan(protocol_id):
    return plan_session(get_protocol(protocol_id), seed=7, lamp=LAMP)


def _runs(plan, block):
    return [i for i in plan.items if i.kind == "run" and i.block == block]


@pytest.mark.parametrize(
    ("protocol_id", "blocks"),
    [
        ("recall", ["rec57"]),
        ("comparison-recall-two-peaks-first", ["b57", "dyn57", "rec57", "b90", "dyn90"]),
        ("comparison-recall", ["b90", "dyn90", "b57", "dyn57", "rec57"]),
    ],
)
def test_recall_presets_order_and_duty_floor(protocol_id, blocks):
    plan = _plan(protocol_id)
    assert list(dict.fromkeys(i.block for i in plan.items if i.kind != "operator")) == blocks
    assert len({i.id for i in plan.items}) == len(plan.items)
    for item in plan.items:
        assert item.min_duty == (0.05 if item.kind == "run" and item.block == "rec57" else None)
        assert ("min_duty" in item.to_dict()) == (item.min_duty is not None)
    assert Plan.from_dict(plan.to_dict()) == plan


def test_recall_runs():
    runs = _runs(_plan("recall"), "rec57")
    arms = {"AEE", "AEE no memory", "PSO", "Scan&Track", "P&O"}
    assert len(runs) == 35
    for k in range(7):
        turn = runs[5 * k : 5 * k + 5]
        assert {r.algorithm for r in turn} == arms
        assert all(r.name.endswith(f"-r{k + 1}") for r in turn)
    assert {r.duration_s for r in runs} == {25.0}
    levels = [p["power"] for p in runs[0].lamp_profile]
    assert levels[0] == levels[2] > levels[1] == levels[3]
    refs = [p["curve_ref"] for p in runs[0].lamp_profile]
    assert refs[0] == refs[2] != refs[1] == refs[3]
    assert ps.angle_of("rec57") == 57


def test_comparison_recall_keeps_every_comparison_item():
    def key(plan, skip):
        return sorted(
            (i.id.split("-run-")[0], i.algorithm or i.kind) for i in plan.items if i.block != skip
        )

    assert key(_plan("comparison-recall-two-peaks-first"), "rec57") == key(
        _plan("comparison-two-peaks-first"), None
    )


@pytest.mark.parametrize(
    "protocol_id", ["recall", "comparison-recall", "comparison-recall-two-peaks-first"]
)
def test_record_labels_fit(protocol_id):
    prefix = naming.session_prefix(protocol_id, datetime(2026, 12, 25, 23, 59, tzinfo=UTC))
    for item in _plan(protocol_id).items:
        naming.record_label(prefix, item)


def test_recall_table_splits_first_and_return_visits():
    steps = [{"light": light, "change": "x"} for light in ("59 %", "35 %") * 6]
    columns = plain._visits(steps)
    assert [(s["light"], s["change"], ks) for s, ks in columns] == [
        ("35 %", "first visit", [1]),
        ("35 %", "return visits", [3, 5, 7, 9, 11]),
    ]


def test_no_memory_arm_reaches_the_tracker_and_the_record():
    server = {s.label: s for s in algorithm_specs(**BENCH_TUNING, ablation=True)}
    aee = _algorithm_params(server["AEE"].make(0.5, min_duty=0.05))
    none = _algorithm_params(server["AEE no memory"].make(0.5, min_duty=0.05))
    assert (aee["memory_size"], none["memory_size"]) == (
        BENCH_TUNING["params"]["AEE"]["memory_size"],
        0,
    )
    assert aee | {"memory_size": 0} == none
    assert "AEE no memory" not in {s.label for s in algorithm_specs(**BENCH_TUNING)}


def test_new_levels_block_is_balanced_and_does_not_repeat_a_level():
    plan = _plan("recall-new-levels")
    runs = _runs(plan, "new57")

    assert len(runs) == 28
    for k in range(7):
        turn = runs[4 * k : 4 * k + 4]
        assert {r.algorithm for r in turn} == {"AEE", "AEE no memory", "PSO", "Scan&Track"}
    levels = [p["power"] for p in runs[0].lamp_profile]
    assert len(set(levels)) == 5
    assert {(r.duration_s, r.min_duty) for r in runs} == {(25.0, 0.05)}
    assert sum(i.kind == "sweep" for i in plan.items) == 10


def test_replication_cycles_the_start_duty_of_p_and_o():
    runs = _runs(_plan("replication"), "b57")

    assert len(runs) == 32
    d0 = [r.initial_duty for r in runs if r.algorithm == "P&O"]
    assert sorted(d0) == sorted((0.12, 0.35, 0.50, 0.70) * 2)
    assert {(r.duration_s, r.min_duty) for r in runs} == {(15.0, None)}


def test_pairs_are_by_round_and_only_the_others_share_holm():
    def arm(*values):
        return [{"round": str(k), "energy_pct": v} for k, v in enumerate(values, 1)]

    base = (90, 91, 92, 93, 94, 95, 96)
    good = {
        "AEE": arm(*base),
        "AEE no memory": arm(*(v - 1 - 0.1 * k for k, v in enumerate(base))),
        "PSO": list(reversed(arm(*(v - 2 - 0.1 * k for k, v in enumerate(base))))),
        "Scan&Track": arm(*(v - 3 - 0.1 * k for k, v in enumerate(base))),
    }
    first, second, _ = plain._paired_sentences(good, good).split(". AEE minus ")

    assert "AEE no memory: median +1.3 points" in first
    assert "p = 0.016" in first and "main test" in first
    assert "PSO: median +2.3 points" in second
    assert "p = 0.031" in second and "Holm" in second


def test_no_memory_arm_accepts_restart_parameters():
    check_algorithm_params("AEE no memory", {"restart_threshold": 0.3, "restart_samples": 3})


def test_a_missing_run_drops_its_round_from_every_pair():
    def arm(*rounds):
        return [{"round": str(k), "energy_pct": 90 + k} for k in rounds]

    good = {"AEE": arm(1, 2, 3), "AEE no memory": arm(1, 2, 3), "PSO": arm(1, 3)}

    assert plain._paired_sentences(good, good).count("over 2 paired rounds") == 2
    assert plain._paired_sentences(good, [*good, "P&O"]) == ""


def test_aee_v2_keeps_the_frozen_settings_but_the_two_changes():
    server = {s.label: s for s in algorithm_specs(**BENCH_TUNING, ablation=True)}
    old, new = server["AEE"].make(0.5), server["AEE v2"].make(0.5)
    step = BENCH_TUNING["params"]["AEE"]["track_step"]

    assert (old._two_sided, new._two_sided) == (False, True)
    assert (old._track_step, new._track_step) == (step, 2 * step)
    assert _algorithm_params(new) == _algorithm_params(old) | {
        "two_sided_accept": True,
        "track_step": 2 * step,
    }
    check_algorithm_params("AEE v2", {"restart_threshold": 0.3, "restart_samples": 3})


def test_aee_v2_preset_takes_turns_with_the_frozen_one():
    plan = _plan("aee-v2")

    for block, rounds, duration in (("b57", 11, 15.0), ("rec57", 7, 25.0)):
        runs = _runs(plan, block)
        assert len(runs) == 2 * rounds
        assert {r.duration_s for r in runs} == {duration}
        for k in range(rounds):
            assert {r.algorithm for r in runs[2 * k : 2 * k + 2]} == {"AEE", "AEE v2"}
    prefix = naming.session_prefix("aee-v2", datetime(2026, 12, 25, 23, 59, tzinfo=UTC))
    for item in plan.items:
        naming.record_label(prefix, item)


def test_the_new_version_against_the_old_one_is_the_main_test():
    def arm(*values):
        return [{"round": str(k), "energy_pct": v} for k, v in enumerate(values, 1)]

    good = {"AEE": arm(90, 91, 92), "AEE v2": arm(92, 93.5, 95)}

    text = plain._paired_sentences(good, good)

    assert "AEE v2 minus AEE: median +2.5 points" in text
    assert "main test" in text and "Holm" not in text
