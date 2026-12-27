"""Session report: LaTeX escaping, analysis numbers and a real PDF build."""

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from mpp_sdk.curves import CurveRecord
from mpp_sdk.reports import ReportError, build_session_report, load_from_directory
from mpp_sdk.reports import analysis as an
from mpp_sdk.reports.latex import latex_escape, macro

BENCH = Path(__file__).resolve().parent.parent / "data" / "bench" / "two_panels_50R_20261017"
needs_tex = pytest.mark.skipif(shutil.which("pdflatex") is None, reason="no LaTeX installed")


def test_escape_blocks_commands_and_specials():
    out = latex_escape(r"\input{/etc/passwd} 50% $x$ a_b #1 ~ ^")
    assert out.startswith(r"\textbackslash{}input\{/etc/passwd\}")
    for ok in (r"\%", r"\$x\$", r"\_", r"\#"):
        assert ok in out
    assert "\\input" not in out.replace(r"\textbackslash{}input", "")


def test_escape_maps_unicode_and_drops_the_rest():
    assert latex_escape("90\u00b0 \u03a9 \u4e2d") == r"90\textdegree{} \ensuremath{\Omega} ?"
    assert latex_escape("a\nb") == "a b"
    assert latex_escape("a\nb", multiline=True) == r"a\newline{}b"


def test_macro_name_is_checked():
    assert macro("rptX", "a&b") == "\\newcommand{\\rptX}{a\\&b}\n"
    with pytest.raises(ValueError):
        macro("bad name", "x")


def test_local_maxima_counts_plateau_once():
    import numpy as np

    assert an.count_local_maxima(np.array([0, 1, 2, 2, 1, 3, 0.0])) == 2
    assert an.count_local_maxima(np.array([0, 1, 2.0])) == 1
    # A bump below 1 % of the largest power is sweep noise, not a peak.
    assert an.count_local_maxima(np.array([0, 10, 19.6, 19.55, 19.62, 10.0])) == 1


def test_stat_leaves_out_missing_values():
    s = an.stat([1.0, None, 3.0])
    assert (s.mean, s.n) == (2.0, 2)
    assert an.stat([None]).mean is None
    assert an.stat([2.0]).std is None


def test_bench_metrics_against_the_curve():
    _, curves, runs = load_from_directory(BENCH)
    run = runs["run_po_B90"]
    m = an.run_metrics("run_po_B90", run, curves["curve_B90"])
    assert m is not None
    assert m.p_mpp == pytest.approx(7.69, abs=0.01)
    assert 0.95 < m.eta_ss < 1.1


def test_missing_session_file_is_a_report_error(tmp_path):
    with pytest.raises(ReportError):
        load_from_directory(tmp_path)


@needs_tex
def test_build_pdf_from_the_bench_session(tmp_path):
    loaded = load_from_directory(BENCH)
    pdf = build_session_report(*loaded, tmp_path / "out" / "r.pdf")
    assert pdf.read_bytes().startswith(b"%PDF")


@needs_tex
def test_hostile_text_does_not_break_the_build(tmp_path):
    from dataclasses import replace

    session, curves, runs = load_from_directory(BENCH)
    session = replace(session, title=r"\input{/etc/passwd} 100% $\alpha$ \u4e2d_x")
    pdf = build_session_report(session, curves, runs, tmp_path / "r.pdf")
    assert pdf.is_file()


def test_bench_metrics_exact_values():
    # Pinned so a change of the tail window or of a metric rule is caught.
    _, curves, runs = load_from_directory(BENCH)
    po = an.run_metrics("run_po_B90", runs["run_po_B90"], curves["curve_B90"])
    assert po.eta_ss == pytest.approx(1.00361, abs=1e-3)
    assert po.e_loss_j == pytest.approx(4.5360, abs=1e-3)
    assert po.settling_steps == 44
    assert po.nrmse == pytest.approx(0.005545, abs=1e-5)  # depends on the tail window
    st = an.run_metrics("run_scan_track_B45", runs["run_scan_track_B45"], curves["curve_B45"])
    assert st.eta_ss == pytest.approx(1.06441, abs=1e-3)
    assert st.e_loss_j == pytest.approx(2.08761, abs=1e-3)
    assert st.settling_steps == 22


def test_a_late_dip_does_not_move_the_settling_time():
    from dataclasses import replace

    _, curves, runs = load_from_directory(BENCH)
    run = runs["run_po_B90"]
    before = an.run_metrics("run_po_B90", run, curves["curve_B90"])
    late = replace(run.samples[-10], current=0.5 * run.samples[-10].current)
    last = replace(run.samples[-9], current=0.5 * run.samples[-9].current)
    dipped = replace(run, samples=(*run.samples[:-10], late, last, *run.samples[-8:]))
    after = an.run_metrics("run_po_B90", dipped, curves["curve_B90"])
    assert after.settling_s == before.settling_s
    assert after.settling_steps == before.settling_steps
    assert after.e_loss_j == before.e_loss_j


def _only_pdflatex(tex, monkeypatch):
    monkeypatch.setattr(
        tex.shutil, "which", lambda name: "/usr/bin/pdflatex" if name == "pdflatex" else None
    )


def test_compile_pdf_command_and_environment(tmp_path, monkeypatch):
    import subprocess

    from mpp_sdk.reports import tex

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        (tmp_path / "report.pdf").write_bytes(b"%PDF")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    _only_pdflatex(tex, monkeypatch)
    monkeypatch.setattr(tex.subprocess, "run", fake_run)
    tex.compile_pdf(tmp_path)
    assert len(calls) == 2
    for cmd, kw in calls:
        assert cmd[0] == "pdflatex"
        for flag in ("-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error"):
            assert flag in cmd
        assert kw["shell"] is False
        assert kw["env"]["openin_any"] == "p"
        assert kw["env"]["openout_any"] == "p"
        assert 0 < kw["timeout"] <= tex.TIMEOUT_S
        assert kw["cwd"] == tmp_path


def test_overfull_vbox_and_lost_floats_fail_the_build():
    from mpp_sdk.reports import tex

    with pytest.raises(ReportError, match="Overfull"):
        tex.check_log("x\nOverfull \\vbox (12.0pt too high) has occurred\n")
    with pytest.raises(ReportError, match="lost"):
        tex.check_log("LaTeX Warning: Float(s) lost.\n")
    tex.check_log("Overfull \\hbox (3.0pt too wide) in paragraph\n")


def test_overfull_vbox_in_a_real_log_raises(tmp_path, monkeypatch):
    import subprocess

    from mpp_sdk.reports import tex

    def fake_run(cmd, **kwargs):
        (tmp_path / "report.log").write_text("Overfull \\vbox (1pt too high)\n")
        (tmp_path / "report.pdf").write_bytes(b"%PDF")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    _only_pdflatex(tex, monkeypatch)
    monkeypatch.setattr(tex.subprocess, "run", fake_run)
    with pytest.raises(ReportError, match="Overfull"):
        tex.compile_pdf(tmp_path)


def test_paths_are_scrubbed_from_messages():
    from mpp_sdk.reports.tex import scrub_paths

    assert scrub_paths("cannot read /home/someone/data/x.json: bad") == "cannot read x.json: bad"


@needs_tex
@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="no pdftotext")
def test_every_run_of_a_long_session_is_in_the_pdf(tmp_path):
    import re
    import subprocess
    from dataclasses import replace

    session, curves, runs = load_from_directory(BENCH)
    base = runs["run_po_B90"]
    many = {f"run_synthetic-{i:03d}.v2": replace(base, label=f"r{i}") for i in range(150)}
    pdf = build_session_report(
        session, {"curve_B90": curves["curve_B90"]}, many, tmp_path / "r.pdf"
    )
    text = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True).stdout
    flat = re.sub(r"\s+", "", text)
    for rid in many:
        assert rid in flat, rid


_NASTY = "Perturb & Observe, 50 % lamp _ run #"


def test_run_name_shows_the_escaped_title_else_the_id():
    from dataclasses import replace

    from mpp_sdk.reports.report import _run_name

    _, _, runs = load_from_directory(BENCH)
    run = runs["run_po_B90"]
    named = _run_name("run_po_B90", replace(run, title=_NASTY))
    assert r"\&" in named and r"\%" in named and r"\#" in named
    assert "&" not in named.replace(r"\&", "")
    assert "run" in _run_name("run_po_B90", replace(run, title=None))


@needs_tex
@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="no pdftotext")
def test_titles_with_special_characters_build_and_list_all_105_runs(tmp_path):
    import re
    import subprocess
    from dataclasses import replace

    session, curves, runs = load_from_directory(BENCH)
    base = runs["run_po_B90"]
    many = {
        f"20261129-1423-2p-po-r{i:03d}": replace(base, label=f"r{i}", title=f"{_NASTY} {i:03d}")
        for i in range(105)
    }
    curve = replace(curves["curve_B90"], title="Reference & 100 % curve #1")
    pdf = build_session_report(session, {"curve_B90": curve}, many, tmp_path / "r.pdf")
    text = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True).stdout
    flat = re.sub(r"\s+", "", text)
    for i in range(105):
        assert f"run#{i:03d}" in flat
    assert "Reference&100%curve#1" in flat


def test_unreferenced_runs_and_bare_curves_show_their_titles(tmp_path):
    from dataclasses import replace

    from mpp_sdk.reports import write_report_sources

    session, curves, runs = load_from_directory(BENCH)
    run = replace(runs["run_po_B90"], curve_ref=None, title="Lonely run title")
    bare = replace(curves["curve_B90"], title="Bare curve title")
    write_report_sources(session, {"curve_B90": bare}, {"run_x": run}, tmp_path)
    rows = (tmp_path / "rows.tex").read_text()
    assert "Lonely run title" in rows
    assert "Bare curve title" in rows


def test_not_graded_reasons():
    from dataclasses import replace

    _, curves, runs = load_from_directory(BENCH)
    run = runs["run_po_B90"]
    assert an.not_graded_reason(run, curves["curve_B90"]) is None
    assert an.not_graded_reason(replace(run, samples=()), curves["curve_B90"]) == "no samples"
    assert an.run_metrics("x", replace(run, samples=()), curves["curve_B90"]) is None


def test_a_dip_of_less_than_one_current_step_is_not_a_peak():
    import numpy as np

    v = np.array([20.0, 26.0, 27.0, 28.0, 30.0])
    p = np.array([0.40, 0.719, 0.704, 0.719, 0.40])
    assert an.count_local_maxima(p) == 2
    assert an.count_local_maxima(p, v) == 1
    assert an.count_local_maxima(np.array([0.40, 0.719, 0.60, 0.719, 0.40]), v) == 2


def test_a_current_reading_that_flips_near_open_circuit_is_not_a_peak():
    from mpp_sdk.reports.plain import curve_peaks

    bundle = BENCH.parent / "two_panels_50R_20261226_comparison"
    curves = load_from_directory(bundle)[1]
    # 10 mA then 11 mA near 38.3 V: one step up, on a curve with one real peak.
    curve = curves["curve_20261226_0018_2p_sweep_b90_after_r4"]
    assert len(curve_peaks(curve)) == 1
    assert an.curve_facts(curve).n_local_max == 1


def test_a_weak_real_second_peak_is_kept():
    from mpp_sdk.reports.plain import curve_peaks

    path = BENCH.parent / "two_panels_10R_20260926" / "curve_B30.json"
    curve = CurveRecord.from_dict(json.loads(path.read_text()))
    # 1.8 W at 32.5 V beside 4.7 W: its dip is about 3 current steps.
    assert [round(v) for v, _ in curve_peaks(curve)] == [14, 33]
    assert an.curve_facts(curve).n_local_max == 2


def _fault_of(current_at):
    """`bench_fault` of a 10 s run at 10 V against a flat 0.5 A curve."""
    curve = CurveRecord(
        captured_at=datetime(2026, 1, 1, tzinfo=UTC),
        label="c",
        measurement="sweep",
        panels=(),
        points=((0.0, 0.5), (20.0, 0.5), (22.0, 0.0)),
        source="hardware",
    )
    t = np.arange(100) * 0.1
    i = np.array([current_at(k) for k in range(100)])
    return an.bench_fault(t, np.full(100, 10.0), i, curve, 10.0)


def test_mostly_low_samples_and_low_power_are_no_light():
    assert _fault_of(lambda k: 0.0 if k < 70 else 0.5).startswith("no light")


def test_only_a_long_dip_is_a_dropout():
    assert _fault_of(lambda k: 0.0 if 50 <= k < 52 else 0.5) is None
    assert _fault_of(lambda k: 0.0 if 50 <= k < 55 else 0.5).startswith("dropout")
