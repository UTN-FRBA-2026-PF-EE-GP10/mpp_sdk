"""Write the generated part of a session report and build the PDF.

The hand-written layout is `templates/report.tex`. This module writes only
data into the build folder: `macros.tex` (one `\\newcommand` per value),
`frag/*.tex` (table rows and call lines) and `fig/*.pdf` (figures). File
names inside the folder come from counters, never from record text.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from ..curves.record import CurveRecord
from ..runs.record import RunRecord
from ..sessions import get_template
from ..sessions.record import SessionRecord
from . import analysis as an
from . import figures
from .latex import latex_escape, macro, num
from .tex import ReportError, compile_pdf

_NOT_RECORDED = "not recorded"
_NOTE_MAX = 200


def _template_text() -> str:
    return resources.files("mpp_sdk.reports").joinpath("templates/report.tex").read_text("utf-8")


def _esc(x: object) -> str:
    return latex_escape(x)


def _id(x: object) -> str:
    """Escaped id that may break after an underscore."""
    return _esc(x).replace("\\_", "\\_\\allowbreak{}")


def _note_item(title: str, text: str) -> str:
    return f"\\item \\textbf{{{_esc(title)}:}} {latex_escape(text.strip(), multiline=True)}\n"


def _clip(text: str, n: int = _NOTE_MAX) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 3] + "..."


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _rows(rows: list[list[str]]) -> str:
    return "".join(" & ".join(r) + " \\\\\n" for r in rows)


def _source_names(curves: Mapping[str, CurveRecord], runs: Mapping[str, RunRecord]) -> list[str]:
    found = {c.source for c in curves.values()} | {r.source for r in runs.values()}
    return sorted(found - {"hardware"})


def _field_rows(session: SessionRecord) -> list[list[str]]:
    try:
        template = get_template(session.template_id)
        defs = list(template.field_defs)
    except KeyError:
        defs = []
    labels = {d.key: d.label for d in defs}
    readonly = {d.key for d in defs if d.readonly}
    keys = [d.key for d in defs] + [k for k in session.fields if k not in labels]
    rows = []
    for key in keys:
        value = session.fields.get(key, "").strip()
        if not value and key in readonly:
            continue
        label = labels.get(key) or key.replace("_", " ").capitalize()
        rows.append([_esc(label), _esc(value) if value else f"\\emph{{{_NOT_RECORDED}}}"])
    return rows


def _pct(x: float | None, digits: int = 1) -> str:
    return "--" if x is None else f"{100 * x:.{digits}f}"


def _pm(
    s: an.Stat, scale: float = 1.0, digits: int = 2, n: int | None = None, never: str = "never"
) -> str:
    """`mean $\\pm$ sd`. No sd for one value. `(m/n)` if some runs have no value."""
    if s.mean is None:
        return never
    text = f"{scale * s.mean:.{digits}f}"
    if s.std is not None:
        text += f" $\\pm$ {scale * s.std:.{digits}f}"
    if n is not None and s.n < n:
        text += f" ({s.n}/{n})"
    return text


def _run_row(m: an.RunMetrics, run: RunRecord) -> list[str]:
    flag = "$^{\\dagger}$" if m.above_reference else ""
    name = _id(m.run_id) + (" (aborted)" if run.aborted else "")
    return [
        name,
        _esc(run.algorithm),
        _pct(m.eta_ss) + flag,
        _pct(m.d_trap),
        num(m.settling_s) if m.settling_s is not None else "never",
        str(m.settling_steps) if m.settling_steps is not None else "never",
        num(m.e_loss_j),
        _pct(m.nrmse),
        num(m.ripple_v),
        "yes" if m.hit else "no",
    ]


def _aggregate_row(a: an.Aggregate) -> list[str]:
    return [
        _esc(a.algorithm),
        str(a.n),
        _pm(a.eta_ss, 100, 1),
        _pm(a.d_trap, 100, 1),
        _pm(a.settling_s, 1, 2, a.n),
        _pm(a.e_loss_j, 1, 2, a.n),
        _pm(a.nrmse, 100, 1),
        _pm(a.ripple_v, 1, 2),
        f"{a.hits}/{a.n}",
    ]


def _facts_row(label: str, curve: CurveRecord) -> list[str]:
    f = an.curve_facts(curve)
    return [
        _esc(label),
        num(f.voc),
        num(f.isc, 3),
        num(f.p_max),
        num(f.v_mpp),
        num(f.i_mpp, 3),
        str(f.n_local_max),
        str(f.n_points),
    ]


def _settings_rows(run: RunRecord) -> list[list[str]]:
    s = run.settings or {}
    nr = f"\\emph{{{_NOT_RECORDED}}}"

    def val(x: object) -> str:
        return nr if x is None or x == "" else _esc(x)

    params = s.get("algorithm_params")
    if isinstance(params, dict) and params:
        params_text = ", ".join(f"{k} = {v}" for k, v in sorted(params.items()))
        params_cell = _esc(params_text)
    else:
        params_cell = nr
    adc = s.get("adc_divider_range")
    adc_text = ", ".join(f"{k} {v}" for k, v in adc.items()) if isinstance(adc, dict) else adc
    period = s.get("control_period_ms")
    other = {
        k: v
        for k, v in s.items()
        if k
        not in {
            "algorithm_params",
            "initial_duty",
            "averaging",
            "adc_divider_range",
            "load",
            "firmware_commit",
            "control_period_ms",
        }
    }
    seed = params.get("seed") if isinstance(params, dict) else None
    rows = [
        ["Algorithm", val(run.algorithm), "Source", val(run.source)],
        ["Reference curve", val(run.curve_ref), "Samples", str(len(run.samples))],
        ["Control period [ms]", val(period), "Initial duty", val(s.get("initial_duty"))],
        ["Averaging", val(s.get("averaging")), "Seed", val(seed)],
        ["ADC range", val(adc_text), "Load", val(s.get("load"))],
        [
            "Firmware commit",
            val(s.get("firmware_commit")),
            "Aborted",
            "yes" if run.aborted else "no",
        ],
        ["Bad frames", val(run.bad_frames), "Settle failures", val(run.settle_failures)],
        ["Suspect readings", val(run.suspect_readings), "Step period mean/max [ms]", _period(run)],
    ]
    if other:
        rows.append(
            [
                "Other settings",
                _esc(", ".join(f"{k} = {v}" for k, v in sorted(other.items()))),
                "",
                "",
            ]
        )
    rows.append(["Algorithm parameters", params_cell, "", ""])
    return rows


def _period(run: RunRecord) -> str:
    if run.step_period_mean_ms is None:
        return f"\\emph{{{_NOT_RECORDED}}}"
    mx = "--" if run.step_period_max_ms is None else f"{run.step_period_max_ms:.1f}"
    return f"{run.step_period_mean_ms:.1f} / {mx}"


def write_report_sources(
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
    runs: Mapping[str, RunRecord],
    directory: Path,
) -> Path:
    """Write the whole TeX project (template, macros, fragments, figures)."""
    directory = Path(directory)
    frag = directory / "frag"
    fig = directory / "fig"
    frag.mkdir(parents=True, exist_ok=True)
    store: dict[str, str] = {}
    fig.mkdir(parents=True, exist_ok=True)
    _write(directory / "report.tex", _template_text())

    # ---- macros -------------------------------------------------------
    steps = session.steps
    counts = {
        st: sum(1 for s in steps if s.status == st) for st in ("done", "skipped", "failed", "todo")
    }
    demo = _source_names(curves, runs)
    m = []
    m.append(macro("rptSessionTitle", session.title))
    m.append(macro("rptSessionId", session.id))
    m.append(macro("rptDate", session.created_at.date().isoformat()))
    m.append(macro("rptGenerated", datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")))
    operator = session.fields.get("operator", "").strip()
    m.append(macro("rptOperator", operator or _NOT_RECORDED))
    commit = session.fields.get("firmware_commit", "").strip()
    m.append(macro("rptFirmware", commit or _NOT_RECORDED))
    m.append(macro("rptTemplateId", f"{session.template_id} (v{session.template_version})"))
    m.append(macro("rptSetupKind", session.setup))
    m.append(macro("rptDemoSources", ", ".join(demo)))
    m.append("\\newif\\ifrptdemo\n" + ("\\rptdemotrue\n" if demo else "\\rptdemofalse\n"))
    m.append(macro("rptStepsTotal", len(steps)))
    for st, name in (
        ("done", "Done"),
        ("skipped", "Skipped"),
        ("failed", "Failed"),
        ("todo", "Todo"),
    ):
        m.append(macro(f"rptSteps{name}", counts[st]))
    m.append(macro("rptTailPct", f"{100 * an.TAIL_FRACTION:.0f}"))
    m.append(macro("rptBandPct", f"{100 * an.SETTLING_BAND:.0f}"))
    m.append(macro("rptHitPct", f"{100 * an.HIT_TOLERANCE:.0f}"))
    _write(directory / "macros.tex", "".join(m))

    # ---- setup and checklist ------------------------------------------
    store["setup"] = _rows(_field_rows(session))
    notdone = [s for s in steps if s.status != "done"]
    store["notdone"] = (
        _rows([[_esc(s.title), _esc(s.status), _esc(_clip(s.notes))] for s in notdone])
        if notdone
        else "\\multicolumn{3}{l}{\\emph{Every step is done.}} \\\\\n"
    )

    # ---- group runs by reference curve --------------------------------
    by_curve: dict[str, list[tuple[str, RunRecord]]] = {}
    noref: list[tuple[str, RunRecord]] = []
    for rid, run in sorted(runs.items()):
        key = an.resolve_reference(run, curves)
        (by_curve.setdefault(key, []) if key else noref).append((rid, run))
    algo_list = [r.algorithm for r in runs.values()]
    colors = figures.algorithm_colors(algo_list)

    calls = []
    bare_rows = []
    for cid in sorted(curves):
        if cid not in by_curve:
            bare_rows.append(_facts_row(f"{curves[cid].label} ({cid})", curves[cid]))
    for k, cid in enumerate(sorted(by_curve), start=1):
        key = f"curve{k}"
        curve = curves[cid]
        graded = sorted(by_curve[cid], key=lambda t: (t[1].algorithm, t[1].captured_at, t[0]))
        facts = an.curve_facts(curve)
        title = f"{curve.label} ({cid})"
        calls.append(f"\\ReportCurve{{{key}}}{{{_esc(title)}}}\n")
        store[f"{key}_facts"] = _rows([_facts_row(title, curve)])
        figures.plot_curve(curve, fig / f"{key}_iv.pdf")
        figures.plot_power_time(graded, facts.p_max, colors, fig / f"{key}_power.pdf")
        figures.plot_trajectories(curve, graded, colors, fig / f"{key}_traj.pdf")
        results = []
        for rid, run in graded:
            mt = an.run_metrics(rid, run, curve)
            if mt is not None:
                results.append((mt, run))
        store[f"{key}_metrics"] = _rows([_run_row(mt, run) for mt, run in results])
        if any(mt.above_reference for mt, _ in results):
            store[f"{key}_above"] = "\n"
        groups: dict[str, list[an.RunMetrics]] = {}
        for mt, run in results:
            groups.setdefault(run.algorithm, []).append(mt)
        agg = [an.aggregate(a, g) for a, g in sorted(groups.items()) if len(g) >= 2]
        if agg:
            store[f"{key}_aggregate"] = _rows([_aggregate_row(a) for a in agg])
    _write(frag / "curves.tex", "".join(calls))
    if bare_rows:
        store["barecurves"] = _rows(bare_rows)
    if noref:
        store["noref"] = _rows(
            [
                [
                    _id(rid),
                    _esc(run.algorithm),
                    _id(run.curve_ref) if run.curve_ref else "\\emph{none}",
                    "reference curve not in this session"
                    if run.curve_ref
                    else "no reference curve",
                ]
                for rid, run in noref
            ]
        )

    # ---- notes, questions, appendix -----------------------------------
    qs = []
    for q in session.open_questions:
        ans = _esc(q.answer) if q.answer.strip() else "\\emph{open}"
        qs.append(f"\\item {_esc(q.text)}\\\\\n\\textbf{{Answer:}} {ans}\n")
    if qs:
        _write(frag / "questions.tex", "".join(qs))
    notes = [
        f"\\item \\textbf{{{_esc(s.title)}:}} {latex_escape(s.notes.strip(), multiline=True)}\n"
        for s in steps
        if s.notes.strip()
    ]
    for cid, curve in sorted(curves.items()):
        if curve.notes.strip():
            notes.append(_note_item("Curve " + cid, curve.notes))
    for rid, run in sorted(runs.items()):
        if run.notes.strip():
            notes.append(_note_item("Run " + rid, run.notes))
    if notes:
        _write(frag / "notes.tex", "".join(notes))

    app = []
    ordered = [(rid, run) for cid in sorted(by_curve) for rid, run in by_curve[cid]] + noref
    for n, (rid, run) in enumerate(ordered, start=1):
        store[f"run{n}_settings"] = _rows(_settings_rows(run))
        app.append(f"\\RunSettings{{run{n}}}{{{_esc(rid)}}}\n")
    _write(frag / "appendix.tex", "".join(app))
    # Table rows go into macros: tabularx cannot read a file with \\input.
    _write(
        directory / "rows.tex",
        "".join(f"\\defrows{{{k}}}{{\n{v}}}\n" for k, v in sorted(store.items())),
    )
    return directory


def build_session_report(
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
    runs: Mapping[str, RunRecord],
    out_pdf: Path | str,
    *,
    keep_tex_dir: Path | str | None = None,
) -> Path:
    """Build the PDF report of one session and return its path.

    `curves` and `runs` map ids (file stems) to records. The `.tex` project
    is also copied to `keep_tex_dir` when given, for compiling elsewhere.
    """
    out_pdf = Path(out_pdf)
    with tempfile.TemporaryDirectory(prefix="mpp-report-") as tmp:
        work = Path(tmp)
        write_report_sources(session, curves, runs, work)
        if keep_tex_dir is not None:
            shutil.copytree(work, Path(keep_tex_dir), dirs_exist_ok=True)
        pdf = compile_pdf(work)
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pdf, out_pdf)
    return out_pdf


__all__ = ["build_session_report", "write_report_sources", "ReportError"]
