"""Dynamic report: exact values, orphan runs, static output and edge cases."""

from dataclasses import replace

import numpy as np
import pytest
from dynamic_session import BENCH, build
from test_report_dynamic import _run_of, _stairs

from mpp_sdk.reports import dynamic as dyn
from mpp_sdk.reports import load_from_directory, write_report_sources


def test_e_loss_uses_the_reference_of_its_own_plateau():
    pl, cal = _stairs((4.0, 2.0))
    t = np.arange(0, 20, 0.1)
    p = np.where(t < 10, 4.0, 2.0)
    p = np.where((t >= 10) & (t < 12), 1.0, p)
    r = dyn.analyse_run("r", "i", _run_of(p), pl, cal)
    # 20 intervals of 0.1 s at 1 W below 2 W, the last one half way back.
    assert r.plateaus[1].e_loss_j == pytest.approx(1.95, abs=0.02)
    assert r.plateaus[0].e_loss_j == pytest.approx(0.0, abs=1e-9)


def test_last_plateau_runs_to_the_end_of_the_record():
    pl, cal = _stairs((4.0, 2.0))
    t = np.arange(0, 30, 0.1)
    p = np.select([t < 10, t < 20], [4.0, 2.0], 1.0)  # the lamp stays on after 20 s
    r = dyn.analyse_run("r", "i", _run_of(p), pl, cal)
    assert r.plateaus[1].tail_mean == pytest.approx(1.0)
    assert r.plateaus[1].hit is False


def _static_rows(directory):
    """Text of the table rows that are not of the dynamic section."""
    parts = (directory / "rows.tex").read_text().split("\\defrows{")[1:]
    return "".join(x for x in parts if not x.startswith("dyn"))


def _orphan(samples=None):
    session, curves, runs = build()
    item = next(i for i in dyn.plan_items(session) if dyn.is_dynamic(i))
    results = dict(session.results)
    old = results[item.id]["run_id"]
    results[item.id] = {"status": "failed"}
    runs = dict(runs)
    changes = {"label": item.name, "aborted": True}
    if samples is not None:
        changes["samples"] = samples
    runs[old] = replace(runs[old], **changes)
    return replace(session, results=results), curves, runs, item, old


def test_prefixed_orphan_label_is_matched():
    session, curves, runs, item, old = _orphan()
    runs = dict(runs)
    runs[old] = replace(runs[old], label="20261129-1423-2p-" + item.name)
    runs[old] = replace(runs[old], aborted=False)
    (g,) = dyn.analyse_session(session, curves, runs)
    entry = next(e for e in g.entries if e.item_id == item.id)
    assert entry.run_id == old and entry.result is not None
    assert old in dyn.dynamic_ids(session, runs)[0]


def test_aborted_run_without_run_id_is_listed_once_in_the_dynamic_part(tmp_path):
    session, curves, runs, item, old = _orphan()
    (g,) = dyn.analyse_session(session, curves, runs)
    entry = next(e for e in g.entries if e.item_id == item.id)
    assert entry.run_id == old and entry.result is None
    assert entry.reason.startswith("stopped early")
    assert old in dyn.dynamic_ids(session, runs)[0]
    write_report_sources(session, curves, runs, tmp_path)
    assert "dyn-" not in _static_rows(tmp_path).replace("\\allowbreak{}", "")
    assert "not graded" not in _static_rows(tmp_path)


def test_orphan_without_usable_samples_is_not_graded():
    session, curves, runs, item, _ = _orphan(samples=())
    (g,) = dyn.analyse_session(session, curves, runs)
    entry = next(e for e in g.entries if e.item_id == item.id)
    assert entry.result is None and entry.reason == "no samples"


def test_static_and_dynamic_runs_are_split_in_the_sources(tmp_path):
    session, curves, runs = build()
    write_report_sources(session, curves, runs, tmp_path)
    clean = lambda x: x.replace("\\allowbreak{}", "")  # noqa: E731
    assert "dyn-" not in clean(_static_rows(tmp_path))
    assert "dyn-" in clean((tmp_path / "rows.tex").read_text())


def test_static_session_sources_have_no_dynamic_text(tmp_path):
    session, curves, runs = load_from_directory(BENCH)
    write_report_sources(session, curves, runs, tmp_path)
    main = (tmp_path / "report.tex").read_text() + (tmp_path / "macros.tex").read_text()
    assert "Dynamic" not in main and "rptCalPct" not in main
    assert not (tmp_path / "frag" / "dynamic.tex").exists()
    assert not (tmp_path / "frag" / "dynamic_notes.tex").exists()


def test_zero_reference_is_not_graded_and_does_not_divide():
    pl, _ = _stairs()
    cal = (dyn.Calibration(1, 0.0, 0.0, 0.0, False), dyn.Calibration(2, 2.0, 2.0, 2.0, False))
    r = dyn.analyse_run("r", "i", _run_of(np.full(200, 2.0)), pl, cal)
    assert [p.status for p in r.plateaus] == ["no reference", "ok"]
    assert r.eta_dyn is None


def test_negative_power_run_is_graded_without_error():
    pl, cal = _stairs()
    r = dyn.analyse_run("r", "i", _run_of(np.full(200, -1.0)), pl, cal)
    assert r.eta_dyn < 0 and [p.hit for p in r.plateaus] == [False, False]


def test_duplicate_plan_item_ids_do_not_crash():
    session, curves, runs = build()
    plan = dict(session.plan)
    last = max(n for n, i in enumerate(plan["items"]) if i["kind"] == "run")
    plan["items"] = plan["items"] + [plan["items"][last]]
    groups = dyn.analyse_session(replace(session, plan=plan), curves, runs)
    assert len(groups) == 1 and len(groups[0].entries) == 16
