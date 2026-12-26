"""Naming scheme of the records of an automatic session, and the optional
`title` field that carries the readable text."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mpp_sdk.curves import CurveRecord
from mpp_sdk.runs import RunRecord
from mpp_sdk.sessions import get_protocol, list_protocols, plan_session
from mpp_sdk.sessions.naming import (
    LABEL_MAX_LEN,
    readable_text,
    record_label,
    session_prefix,
)

_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")  # scripts/curve_tracer/limits.py
_WHEN = datetime(2026, 11, 29, 14, 23, tzinfo=UTC)
_BENCH = Path(__file__).resolve().parent.parent / "data" / "bench" / "two_panels_50R_20261017"


def _plans():
    for p in list_protocols():
        lamp = {"alpha_deg": 90.0} if p.needs_lamp else None
        yield p, plan_session(p, seed=3, lamp=lamp)


def test_prefix_has_date_time_and_setup():
    assert session_prefix("single-panel", _WHEN) == "20261129-1423-1p"
    assert session_prefix("two-panel-full", _WHEN) == "20261129-1423-2p"


def test_prefix_changes_with_date():
    later = datetime(2026, 12, 1, 9, 5, tzinfo=UTC)
    assert session_prefix("two-panel-static", later) == "20261201-0905-2p"


def test_every_label_is_safe_unique_and_short_for_every_protocol():
    for p, plan in _plans():
        prefix = session_prefix(p.id, _WHEN)
        labels = [record_label(prefix, i) for i in plan.items if i.kind != "operator"]
        assert len(set(labels)) == len(labels)
        for label in labels:
            assert label.startswith(prefix + "-")
            assert _ID_RE.fullmatch(label)
            assert len(label) <= LABEL_MAX_LEN


def test_labels_of_one_session_sort_together():
    p = get_protocol("two-panel-full")
    plan = plan_session(p, seed=1, lamp={"alpha_deg": 90.0})
    prefix = session_prefix(p.id, _WHEN)
    other = session_prefix(p.id, datetime(2026, 11, 30, 8, 0, tzinfo=UTC))
    mine = sorted(record_label(prefix, i) for i in plan.items if i.kind != "operator")
    both = sorted([*mine, other + "-po-b45-d035-r1"])
    assert both[-1].startswith(other) and both[:-1] == mine


def test_long_or_unsafe_label_is_refused():
    p = get_protocol("single-panel")
    item = next(i for i in plan_session(p, seed=1).items if i.kind == "run")
    with pytest.raises(ValueError, match="longer"):
        record_label("20261129-1423-2p-" + "x" * 20, item)
    with pytest.raises(ValueError, match="unsafe"):
        record_label("2026/11", item)


def test_readable_text_repeat_number_and_angle():
    p = get_protocol("two-panel-static")
    plan = plan_session(p, seed=1, lamp={"alpha_deg": 90.0})
    item = next(i for i in plan.items if i.name == "po-b45-d035-r2")
    assert readable_text(item, plan) == (
        "Perturb & Observe, panel B at 45 degrees, start duty 0.35, run 2 of 10, lamp 50 %"
    )


def test_readable_text_sweep_and_dynamic():
    p = get_protocol("two-panel-dynamic")
    plan = plan_session(p, seed=1, lamp={"alpha_deg": 90.0})
    sweep = next(i for i in plan.items if i.kind == "sweep")
    assert readable_text(sweep, plan).startswith("Reference curve before the runs")
    run = next(i for i in plan.items if i.kind == "run")
    assert "dynamic lamp" in readable_text(run, plan)
    assert re.search(r"run \d of 3", readable_text(run, plan))


def test_after_sweep_of_a_passes_session_names_its_pass():
    plan = plan_session(get_protocol("two-panel-static-passes"), seed=3, lamp={"alpha_deg": 90.0})
    item = next(i for i in plan.items if i.name.endswith("after-r3"))
    assert "after pass 3" in readable_text(item, plan)


def test_titles_of_old_presets_do_not_mention_passes():
    for p, plan in _plans():
        if p.id.endswith("-passes") or p.id.startswith(
            ("one-hour", "comparison", "rehearsal", "replication", "aee-v2")
        ):  # by passes
            continue
        for item in plan.items:
            assert "pass" not in readable_text(item, plan)


def _curve(**kw):
    return CurveRecord(
        captured_at=_WHEN,
        label="x",
        measurement="baseline",
        panels=(),
        points=((0.0, 0.5), (10.0, 0.0)),
        **kw,
    )


def test_same_plan_item_saved_twice_gets_a_suffix_and_keeps_its_label(tmp_path):
    from mpp_sdk import curves

    first = curves.save(
        _curve(title="Reference curve").__class__(
            **{
                **_curve(title="Reference curve").__dict__,
                "label": "20261129-1423-2p-sweep-b45-before",
            }
        ),
        tmp_path,
    )
    again = curves.save(curves.load(first), tmp_path)
    assert first.stem == "20261129-1423-2p-sweep-b45-before"
    assert again.stem == first.stem + "-2"
    assert curves.load(again).label == "20261129-1423-2p-sweep-b45-before"


def test_title_round_trips_and_defaults_to_none():
    assert CurveRecord.from_dict(_curve(title="Reference curve").to_dict()).title == (
        "Reference curve"
    )
    d = _curve().to_dict()
    d.pop("title")
    assert CurveRecord.from_dict(d).title is None
    d["title"] = 5
    with pytest.raises(ValueError, match="title"):
        CurveRecord.from_dict(d)


def test_run_title_round_trips_and_old_run_loads():
    run = RunRecord(captured_at=_WHEN, label="x", algorithm="P&O", samples=(), title="Run 1")
    d = run.to_dict()
    assert RunRecord.from_dict(d).title == "Run 1"
    d.pop("title")
    assert RunRecord.from_dict(d).title is None


def test_committed_bench_records_still_load_without_title():
    files = sorted(_BENCH.glob("*.json"))
    assert files
    for f in files:
        d = json.loads(f.read_text())
        if "samples" in d:
            assert RunRecord.from_dict(d).title is None
        elif "points" in d:
            assert CurveRecord.from_dict(d).title is None
