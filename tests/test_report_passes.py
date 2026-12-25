"""The report of a session by passes: time order, mean and spread over the
passes, and the drift of the reference."""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import replace

import pytest

from mpp_sdk.reports import build_session_report, load_from_directory, write_report_sources
from mpp_sdk.reports import campaign as camp
from mpp_sdk.reports import passes as ps
from tests.dynamic_session import BENCH
from tests.passes_session import DRIFT_PER_PASS, build

needs_tex = pytest.mark.skipif(shutil.which("pdflatex") is None, reason="no LaTeX installed")


@pytest.fixture(autouse=True)
def fast_friedman(monkeypatch):
    """The exact test takes seconds per angle; it has its own tests."""
    monkeypatch.setattr(camp, "PRIMARY_FRIEDMAN", "chi2")


def _sources(tmp_path, session, curves, runs):
    with pytest.MonkeyPatch.context() as m:  # these tests read the tables, not the figures
        m.setattr("mpp_sdk.reports.figures._save", lambda fig, path: path.write_bytes(b""))
        write_report_sources(session, curves, runs, tmp_path)
    rows = (tmp_path / "rows.tex").read_text()
    return rows, (tmp_path / "frag" / "curves.tex").read_text()


def _table(rows: str, key: str) -> list[list[str]]:
    m = re.search(rf"\\defrows{{{re.escape(key)}}}{{\n(.*?)}}\n", rows, re.S)
    assert m, key
    return [
        [c.strip() for c in re.split(r"(?<!\\)&", line.rstrip("\\"))]
        for line in m.group(1).splitlines()
    ]


def test_groups_are_in_time_order_not_curve_id_order(tmp_path):
    session, curves, runs = build("two-panel-pilot-passes")
    runs = {k: replace(r, bad_frames=2) for k, r in runs.items()}
    _, calls = _sources(tmp_path, session, curves, runs)
    assert (
        "Link quality over 10 runs: 20 bad SPI frames"
        in (tmp_path / "frag" / "campaign.tex").read_text()
    )
    passes = [int(n) for n in re.findall(r"Pass (\d+), panel B at 90 degrees", calls)]
    assert passes == list(range(1, 11))  # curve-id order would give 1, 10, 2, ...


def test_group_titles_have_pass_and_angle(tmp_path):
    session, curves, runs = build("two-panel-static-passes")
    rows, calls = _sources(tmp_path, replace(session, distance_cm=40.0), curves, runs)
    assert "Distance & 40 cm" in rows  # entered in the UI, not typed as a field
    titles = re.findall(r"Pass (\d+), panel B at (\d+) degrees", calls)
    assert titles[0] == ("1", "90") and titles[11] == ("12", "90")
    assert titles[12] == ("1", "45") and titles[-1] == ("12", "45")
    assert len(titles) == 24
    assert "\\defrows{crossfig}" in (tmp_path / "rows.tex").read_text()


def test_mean_and_spread_table_per_treatment_over_all_passes(tmp_path):
    session, curves, runs = build("two-panel-static-passes")
    rows, _ = _sources(tmp_path, session, curves, runs)
    for key in ("passes1_aggregate", "passes2_aggregate"):
        table = _table(rows, key)
        by_name = {r[0]: r for r in table}
        assert any(n.startswith("P\\&O d0=") for n in by_name)  # several start duties
        assert by_name["PSO"][1] == "12"  # one run in each of the 12 passes
        assert by_name["Scan\\&Track"][1] == "12"
        assert all(r[1] == "4" for n, r in by_name.items() if "d0=" in n)  # 12 passes, 3 duties


def test_drift_table_has_one_row_per_pass_with_the_known_change(tmp_path):
    session, curves, runs = build("two-panel-pilot-passes")
    rows, _ = _sources(tmp_path, session, curves, runs)
    table = _table(rows, "passes1_drift")
    assert [r[0] for r in table] == [str(k) for k in range(1, 11)]
    expect = f"{-100 * DRIFT_PER_PASS:+.1f}"
    assert all(r[3] == expect for r in table)
    assert float(table[0][1]) == pytest.approx(6.0, abs=0.01)
    assert float(table[0][2]) == pytest.approx(6.0 * (1 - DRIFT_PER_PASS), abs=0.01)


def test_drift_is_only_for_passes_with_both_sweeps():
    session, curves, runs = build("two-panel-pilot-passes")
    info = ps.pass_runs(session, curves, runs)
    gone = next(p.after_id for p in info.values() if p.pass_no == 3)
    rows = ps.drifts(info, {k: v for k, v in curves.items() if k != gone})
    got = [d.pass_no for d in rows]
    assert 3 not in got and 4 not in got  # the missing sweep closes pass 3 and opens pass 4
    assert len(got) == 8


# Hashes of the files of the report of the committed bench session, taken before the
# passes change. A session without passes must give the same structure. The hash of
# rows.tex is newer: the spread of a mean became the median with the range.
OLD_HASHES = {
    "rows.tex": "60f2f78c4c9df267aa19d3c0bc711dea8ffba542b2a13006bdc90e9b6597560e",
    "frag/curves.tex": "43df328df34790bf83d773152d0566f88d706b54f766db514bb6e34dadf3cc7b",
    "frag/appendix.tex": "a733adc56510b8102214fef0ac6277c44fdde360737e8d43bdcf1bbdf5dbfa99",
}


def test_session_without_passes_gives_the_same_report_files(tmp_path):
    session, curves, runs = load_from_directory(BENCH)
    write_report_sources(session, curves, runs, tmp_path)
    for name, digest in OLD_HASHES.items():
        assert hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() == digest, name
    assert not (tmp_path / "frag" / "passes.tex").exists()


def test_plan_without_pass_fields_is_not_a_passes_session():
    session, curves, runs = build("two-panel-pilot-passes")
    plan = dict(session.plan)
    plan["items"] = [
        {k: v for k, v in i.items() if k not in ("pass_no", "curve_ref_after")}
        for i in plan["items"]
    ]
    assert ps.pass_runs(replace(session, plan=plan), curves, runs) == {}


@needs_tex
def test_static_passes_session_builds_a_pdf(tmp_path):
    session, curves, runs = build("two-panel-static-passes")
    assert len(runs) == 120
    pdf = build_session_report(session, curves, runs, tmp_path / "r.pdf")
    assert pdf.stat().st_size > 10_000
