"""Session report: LaTeX escaping, analysis numbers and a real PDF build."""

import shutil
from pathlib import Path

import pytest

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
