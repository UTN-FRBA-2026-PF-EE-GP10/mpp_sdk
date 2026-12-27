"""Write the generated part of a session report and build the PDF.

The hand-written layout is `templates/report.tex`. This module writes only
data into the build folder: `macros.tex` (one `\\newcommand` per value),
`frag/*.tex` (table rows and call lines) and `fig/*.pdf` (figures). File
names inside the folder come from counters, never from record text.
"""

from __future__ import annotations

import math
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
from . import campaign as camp
from . import dynamic as dyn
from . import figures, plain
from . import passes as ps
from .latex import latex_escape, macro, num
from .tex import ReportError, compile_pdf

_NOT_RECORDED = "not recorded"
_NOTE_MAX = 200


def _template(name: str) -> str:
    return resources.files("mpp_sdk.reports").joinpath("templates", name).read_text("utf-8")


def _esc(x: object) -> str:
    return latex_escape(x)


def _id(x: object) -> str:
    """Escaped id that may break after an underscore, hyphen or dot."""
    text = _esc(x).replace("\\_", "\\_\\allowbreak{}")
    return text.replace("-", "-\\allowbreak{}").replace(".", ".\\allowbreak{}")


def _run_name(run_id: str, run: RunRecord) -> str:
    """Readable title of a run if it has one, else its id (both escaped)."""
    return _esc(run.title) if run.title else _id(run_id)


def _note_item(title: str, text: str) -> str:
    return f"\\item \\textbf{{{_esc(title)}:}} {latex_escape(text.strip(), multiline=True)}\n"


def _clip(text: str, n: int = _NOTE_MAX) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 3] + "..."


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _rows(rows: list[list[str]], gap: str = "") -> str:
    return "".join(" & ".join(r) + f" \\\\{gap}\n" for r in rows)


def _stack(lines: list[str], align: str = "r") -> str:
    """Cell text on fixed lines, so TeX never wraps it at a random place."""
    if len(lines) == 1:
        return lines[0]
    # `{}` stops TeX from reading a leading `[` as the argument of the line break.
    return f"\\Stack[{align}]{{{'\\\\{}'.join(lines)}}}"


def _source_names(curves: Mapping[str, CurveRecord], runs: Mapping[str, RunRecord]) -> list[str]:
    found = {c.source for c in curves.values()} | {r.source for r in runs.values()}
    return sorted(found - {"hardware"})


_TITLE_FIELDS = {"operator", "firmware_commit"}  # shown in the title block


def _known_setup(session: SessionRecord) -> dict[str, str]:
    """Setup values that the session already holds outside its typed fields."""
    known = {}
    if session.distance_cm is not None:
        known["distance"] = f"{session.distance_cm:g} cm"
    lamps = {(i.get("lamp") or {}).get("power") for i in (session.plan or {}).get("items", [])}
    powers = sorted(p for p in lamps if p is not None)
    if powers:
        percent = ", ".join(f"{100 * p:.0f} %" for p in powers)
        known["light_source"] = (
            f"{'Dimmed. ' if session.dimmed else ''}"
            f"Halogen lamp on the dimmer, power setting {percent} "
            "(share for a resistive load; the real lamp power is higher)"
        )
    return known


def _field_rows(session: SessionRecord) -> list[list[str]]:
    try:
        template = get_template(session.template_id)
        defs = list(template.field_defs)
    except KeyError:
        defs = []
    labels = {d.key: d.label for d in defs}
    readonly = {d.key for d in defs if d.readonly}
    keys = [d.key for d in defs] + [k for k in session.fields if k not in labels]
    known = _known_setup(session)
    rows = []
    for key in keys:
        if key in _TITLE_FIELDS:
            continue
        value = session.fields.get(key, "").strip() or known.get(key, "")
        if not value and key in readonly:
            continue
        label = labels.get(key) or key.replace("_", " ").capitalize()
        rows.append([_esc(label), _esc(value) if value else f"\\emph{{{_NOT_RECORDED}}}"])
    return rows


def _pct(x: float | None, digits: int = 1) -> str:
    return "--" if x is None or not math.isfinite(x) else f"{100 * x:.{digits}f}"


def _mid(
    s: an.Stat,
    scale: float = 1.0,
    digits: int = 2,
    n: int | None = None,
    never: str = "never",
    stacked: bool = False,
) -> str:
    """`median [lowest, highest]`. No range for one value. `(m/n)` if some runs have no value.

    With `stacked`, the range and `(m/n)` go on their own lines.
    """
    if s.median is None:
        return never
    lines = [f"{scale * s.median:.{digits}f}"]
    if s.n > 1:
        lines.append(f"[{scale * s.low:.{digits}f}, {scale * s.high:.{digits}f}]")
    if n is not None and s.n < n:
        lines.append(f"({s.n}/{n})")
    return _stack(lines) if stacked else " ".join(lines)


def _run_row(m: an.RunMetrics, run: RunRecord) -> list[str]:
    flag = "$^{\\dagger}$" if m.above_reference else ""
    name = _run_name(m.run_id, run) + (" (aborted)" if run.aborted else "")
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


def _aggregate_row(a: an.Aggregate, stacked: bool = False) -> list[str]:
    return [
        _esc(a.algorithm),
        str(a.n),
        _mid(a.eta_ss, 100, 1, stacked=stacked),
        _mid(a.d_trap, 100, 1, stacked=stacked),
        _mid(a.settling_s, 1, 2, a.n, stacked=stacked),
        _mid(a.e_loss_j, 1, 2, a.n, stacked=stacked),
        _mid(a.nrmse, 100, 1, stacked=stacked),
        _mid(a.ripple_v, 1, 2, stacked=stacked),
        f"{a.hits}/{a.n}",
    ]


def _not_graded_row(run_id: str, run: RunRecord, reason: str) -> list[str]:
    return [
        _run_name(run_id, run),
        _esc(run.algorithm),
        f"\\multicolumn{{8}}{{l}}{{not graded: {reason}}}",
    ]


def _facts_row(label: str, curve: CurveRecord) -> list[str]:
    f = an.curve_facts(curve)
    if f is None:
        return [_esc(label), "\\multicolumn{7}{l}{not graded: curve has no points}"]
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


_SETTINGS_KNOWN = {
    "algorithm_params",
    "initial_duty",
    "averaging",
    "adc_divider_range",
    "load",
    "firmware_commit",
    "control_period_ms",
    "seed",
}


def _settings_key(run: RunRecord) -> tuple:
    """Runs with an equal key are listed in one block of the appendix.

    The seed is left out of the key and shown per run, because it differs
    between repeats of otherwise equal runs.
    """
    s = run.settings or {}
    params = s.get("algorithm_params")
    if isinstance(params, dict):
        params = tuple(sorted((k, repr(v)) for k, v in params.items() if k != "seed"))
    adc = s.get("adc_divider_range")
    if isinstance(adc, dict):
        adc = tuple(sorted((k, repr(v)) for k, v in adc.items()))
    other = tuple(sorted((k, repr(v)) for k, v in s.items() if k not in _SETTINGS_KNOWN))
    return (
        run.algorithm,
        run.source,
        run.aborted,
        s.get("control_period_ms"),
        s.get("averaging"),
        adc,
        s.get("load"),
        s.get("firmware_commit"),
        s.get("initial_duty"),
        params,
        other,
    )


def _settings_rows(run: RunRecord) -> list[list[str]]:
    """Table rows of the settings that all runs of one block share."""
    s = run.settings or {}
    nr = f"\\emph{{{_NOT_RECORDED}}}"

    def val(x: object) -> str:
        return nr if x is None or x == "" else _esc(x)

    params = s.get("algorithm_params")
    shared = {k: v for k, v in params.items() if k != "seed"} if isinstance(params, dict) else {}
    adc = s.get("adc_divider_range")
    adc_text = ", ".join(f"{k} {v}" for k, v in adc.items()) if isinstance(adc, dict) else adc
    other = {k: v for k, v in s.items() if k not in _SETTINGS_KNOWN}
    rows = [
        ["Algorithm", val(run.algorithm), "Source", val(run.source)],
        [
            "Control period [ms]",
            val(s.get("control_period_ms")),
            "Initial duty",
            val(s.get("initial_duty")),
        ],
        ["Averaging", val(s.get("averaging")), "ADC range", val(adc_text)],
        ["Load", val(s.get("load")), "Firmware commit", val(s.get("firmware_commit"))],
        ["Aborted", "yes" if run.aborted else "no", "", ""],
    ]
    if shared:
        rows.append(
            [
                "Algorithm parameters",
                "\\multicolumn{3}{L{10.6cm}}{"
                + _esc(", ".join(f"{k} = {v}" for k, v in sorted(shared.items())))
                + "}",
            ]
        )
    if other:
        rows.append(
            [
                "Other settings",
                "\\multicolumn{3}{L{10.6cm}}{"
                + _esc(", ".join(f"{k} = {v}" for k, v in sorted(other.items())))
                + "}",
            ]
        )
    return rows


def _run_list(members: list[tuple[str, RunRecord]]) -> str:
    """Run ids of one block, each with its seed if it recorded one."""
    items = []
    for rid, run in members:
        s = run.settings or {}
        params = s.get("algorithm_params")
        found = [params.get("seed") if isinstance(params, dict) else None, s.get("seed")]
        seeds = dict.fromkeys(_esc(x) for x in found if x is not None)
        extra = f" (seed {', '.join(seeds)})" if seeds else ""
        items.append(f"{_id(rid)}{extra}")
    # A paragraph, not a boxed list, so a block of many runs can break across pages.
    return ",\\ ".join(items) + "\n"


def _plateau_rows(g: dyn.DynGroup) -> list[list[str]]:
    rows = []
    for pl, cal in zip(g.plateaus, g.calibration, strict=True):
        if cal.p_ref is None:
            note = "not graded: no calibration sweep"
            rows.append(
                [str(pl.index), num(pl.start_s, 1), num(pl.duration_s, 1), num(pl.power),
                 num(pl.alpha_deg, 1), "--", "--", "--", "--", note]
            )  # fmt: skip
            continue
        note = {"mean": "mean of both", "before": "before sweep only", "after": "after sweep only"}[
            cal.basis
        ]
        if cal.differs:
            note += ", sweeps differ"
        spread = cal.spread
        change = "--" if spread is None else f"{100 * spread:+.1f}"
        if cal.differs:
            change += "$^{\\ddagger}$"
        rows.append(
            [str(pl.index), num(pl.start_s, 1), num(pl.duration_s, 1), num(pl.power),
             num(pl.alpha_deg, 1), num(cal.p_before), num(cal.p_after),
             change,
             num(cal.p_ref), note]
        )  # fmt: skip
    return rows


def _dyn_run_row(r: dyn.DynRun) -> list[str]:
    flag = "$^{\\dagger}$" if r.above_reference else ""
    name = _id(r.run_id) + (" (aborted)" if r.aborted else "")
    if r.eta_dyn is None:
        eta = f"-- ({_esc(r.eta_note)})" if r.eta_note else "--"
    else:
        eta = _pct(r.eta_dyn) + flag
    hits = f"{r.n_hits}/{r.n_evaluated}"
    n = len(r.plateaus)
    if r.n_evaluated < n:
        hits += f" of {n}"
    return [name, _esc(r.algorithm), eta, hits]


def _dyn_aggregate_rows(a: dyn.AlgoAggregate) -> list[str]:
    return [
        _esc(a.algorithm),
        str(a.n),
        _mid(a.eta_dyn, 100, 1, a.n),
        _mid(a.hit_ratio, 100, 0, a.n),
        f"{a.hits}/{a.n_evaluated}",
    ]


def _dyn_step_row(pa: dyn.PlateauAggregate, down: set[int]) -> list[str]:
    ratio = _mid(pa.ratio, 100, 1, pa.n_ok)
    return [
        _esc(pa.algorithm),
        str(pa.index),
        ratio,
        f"{pa.hits}/{pa.n_ok}",
        "--"
        if pa.index == 1
        else ("n/a$^{\\S}$" if pa.index in down else _mid(pa.reacq_s, 1, 2, pa.n_ok)),
        _mid(pa.e_loss_j, 1, 2, pa.n_ok),
    ]


def _write_dynamic(
    groups: list[dyn.DynGroup],
    colors: dict[str, str],
    store: dict[str, str],
    frag: Path,
    fig: Path,
) -> None:
    """Rows, figures and the call lines of the dynamic section."""
    calls = []
    for k, g in enumerate(groups, start=1):
        key = f"dyn{k}"
        graded = [e for e in g.entries if e.result is not None]
        refs = [c.p_ref for c in g.calibration]
        down = {
            k + 1
            for k in range(1, len(refs))
            if refs[k] is not None and refs[k - 1] is not None and refs[k] < refs[k - 1]
        }
        by_algo: dict[str, list[dyn.DynRun]] = {}
        for e in graded:
            by_algo.setdefault(e.result.algorithm, []).append(e.result)
        angle = ps.angle_of(g.block)
        block = g.block if angle is None else f"dynamic lamp at {angle} degrees"
        if ps.is_recall(g.block):
            # Said in the title: these numbers must not be read beside the other blocks.
            block = f"recall test at {angle} degrees (repeating light, duty floor 0.05)"
        elif ps.is_new_levels(g.block):
            block = f"new levels test at {angle} degrees (duty floor 0.05)"
        title = f"Block {block}: {len(g.plateaus)} plateaus, {len(g.entries)} planned runs"
        calls.append(f"\\ReportDynamic{{{key}}}{{{_esc(title)}}}\n")
        store[f"{key}_plateaus"] = _rows(_plateau_rows(g))
        rows = []
        for e in sorted(g.entries, key=lambda e: (e.algorithm, e.item_id)):
            if e.result is not None:
                rows.append(_dyn_run_row(e.result))
            else:
                name = _id(e.run_id) if e.run_id else _id(e.item_id)
                rows.append(
                    [
                        name,
                        _esc(e.algorithm),
                        f"\\multicolumn{{2}}{{l}}{{not graded: {_esc(e.reason)}}}",
                    ]
                )
        store[f"{key}_runs"] = _rows(rows)
        aggs = [dyn.aggregate(a, rs, len(g.plateaus)) for a, rs in sorted(by_algo.items())]
        if aggs:
            store[f"{key}_aggregate"] = _rows([_dyn_aggregate_rows(a) for a in aggs])
            store[f"{key}_steps"] = _rows(
                [_dyn_step_row(pa, down) for a in aggs for pa in a.plateaus]
            )
        if any(r.result is not None and r.result.above_reference for r in g.entries):
            store[f"{key}_above"] = "\n"
        if down:
            store[f"{key}_down"] = "\n"
        if any(c.differs for c in g.calibration):
            store[f"{key}_differs"] = "\n"
        if any(c.p_ref is None for c in g.calibration):
            store[f"{key}_noref"] = "\n"
        if aggs:
            spans = [
                (pl.start_s, pl.end_s, c.p_ref)
                for pl, c in zip(g.plateaus, g.calibration, strict=True)
            ]
            names = sorted(by_algo)
            lines = []
            for n, i in enumerate(range(0, len(names), 3), start=1):
                chunk = names[i : i + 3]
                figures.plot_dynamic_power(
                    [(a, [(r.run_id, g.run_records[r.run_id]) for r in by_algo[a]]) for a in chunk],
                    spans,
                    colors,
                    fig / f"{key}_power{n}.pdf",
                )
                lines.append(f"\\DynFigure{{{key}_power{n}.pdf}}\n")
            _write(frag / f"{key}_figs.tex", "".join(lines))
            store[f"{key}_figs"] = "\n"
    cal = f"\\newcommand{{\\rptCalPct}}{{{100 * dyn.CALIBRATION_TOLERANCE:.0f}}}\n"
    _write(frag / "dynamic.tex", cal + _template("dynamic.tex") + "".join(calls))
    _write(frag / "dynamic_notes.tex", _template("dynamic_notes.tex"))


def _drift_row(d: ps.Drift) -> list[str]:
    def chg(a: float, b: float) -> str:
        return f"{100 * (b - a) / a:+.1f}"

    return [
        str(d.pass_no),
        num(d.p_before),
        num(d.p_after),
        f"{100 * d.p_change:+.1f}",
        chg(d.voc_before, d.voc_after),
        chg(d.isc_before, d.isc_after),
    ]


def _write_passes(
    info: Mapping[str, ps.PassRun],
    curves: Mapping[str, CurveRecord],
    runs: Mapping[str, RunRecord],
    store: dict[str, str],
    frag: Path,
    positions: list | None = None,
    faulty: frozenset[str] = frozenset(),
) -> None:
    """Summary of a session by passes: median and range of each treatment over
    all passes of an angle, and the drift of the reference in each pass."""
    several = ps.algorithms_with_several_duties(info, runs)
    blocks = sorted(
        {p.block for p in info.values()},
        key=lambda b: min(p.order for p in info.values() if p.block == b),
    )
    drift_all = ps.drifts(info, curves)
    calls = []
    for n, block in enumerate(blocks, start=1):
        key = f"passes{n}"
        by_treatment: dict[str, list[an.RunMetrics]] = {}
        for rid, p in sorted(info.items(), key=lambda t: t[1].order):
            if p.block != block:
                continue
            run = runs[rid]
            ref = camp.reference_of(run, p, curves)
            if ref is None:
                continue
            got, _ = camp.graded_metrics(rid, run, ref, curves)
            if got is not None and not run.aborted and rid not in faulty:
                by_treatment.setdefault(ps.treatment(run, p, several), []).append(got)
        agg = [an.aggregate(t, g) for t, g in sorted(by_treatment.items())]
        if agg:
            store[f"{key}_aggregate"] = _rows([_aggregate_row(a, stacked=True) for a in agg])
        rows = [_drift_row(d) for d in drift_all if d.block == block]
        if rows:
            store[f"{key}_drift"] = _rows(rows)
        n_pass = len({p.pass_no for p in info.values() if p.block == block})
        calls.append(
            f"\\PassesAngle{{{key}}}{{{_esc(ps.block_title(block, positions))}}}{{{n_pass}}}\n"
        )
    _write(frag / "passes.tex", "".join(calls))


def _med_range(s: camp.Summary, digits: int, bounds: set[str] = frozenset()) -> list[str]:
    """Lines of a cell: the median, then the lowest and the highest run.
    ``bounds`` names the values that are only lower bounds."""
    if s.median is None:
        return ["--"]
    median, low, high = (
        ("$>$" if name in bounds else "") + f"{x:.{digits}f}"
        for name, x in (("median", s.median), ("min", s.low), ("max", s.high))
    )
    return [median, f"[{low}, {high}]"]


def _p(x: float | None) -> str:
    return "--" if x is None else ("$<$0.001" if x < 0.001 else f"{x:.3f}")


def _interval(low: float | None, high: float | None) -> str:
    return "n too small" if low is None else f"[{low:+.2f}, {high:+.2f}]"


def _passes_text(res: camp.AngleResult) -> str:
    t = res.tests[camp.PRIMARY]
    text = (
        f"Passes planned: {res.n_passes}. Passes with all algorithms (used in the Friedman "
        f"test): {t.n}. Incomplete passes (not in this test): {t.dropped}. Each pair uses all "
        "passes in which both algorithms ran (column n)."
    )
    lowest = camp.smallest_holm_p(t.pairs)
    if t.pairs and lowest > camp.ALPHA:
        text += (
            " \\textbf{Warning:} with so few passes, no pair can be significant after the Holm "
            f"correction (smallest possible p (Holm) is {_p(lowest)})."
        )
    if res.above:
        who = ", ".join(f"{_esc(name)}: {count}" for name, count in sorted(res.above.items()))
        text += (
            f" Runs above 100\\,\\% of the reference ({who}) are kept as measured, not clipped. "
            "They happen when the sweep misses the true peak (coarse points), when the lamp "
            "drifts, or with bad readings. Check these runs before you quote the angle."
        )
    f = t.friedman
    if f is None:
        return text + " There are not enough data for the tests."
    verdict = (
        "at least one algorithm differs from another"
        if f.p_value < camp.ALPHA
        else "no difference between the algorithms is detected"
    )
    # _p() already starts with "<" for very small values.
    sign = "" if f.p_value < 0.001 else "= "
    return text + f" Friedman test over the passes: p {sign}{_p(f.p_value)}, so {verdict}."


def _quality_text(runs: list[RunRecord]) -> str:
    """Link and timing counters of the runs, so that a bad link is visible."""
    counted = [r for r in runs if r.bad_frames is not None]
    if not counted:
        return ""
    text = (
        f" Link quality over {len(counted)} runs: "
        f"{sum(r.bad_frames or 0 for r in counted)} bad SPI frames "
        f"(in {sum(1 for r in counted if r.bad_frames)} runs), "
        f"{sum(r.suspect_readings or 0 for r in counted)} suspect readings"
    )
    periods = [r.step_period_max_ms for r in counted if r.step_period_max_ms is not None]
    if periods:
        text += f", longest control period {max(periods):.0f} ms"
    return text + "."


def _write_campaign_figure(
    shown: list[camp.AngleResult],
    run_rows: list[camp.RunRow],
    names: list[str],
    store: dict[str, str],
    fig: Path,
) -> None:
    """Steady-state efficiency of every graded run, by algorithm and angle."""
    series = []
    for r in shown:
        values = [
            [
                100 * x.metrics.eta_ss
                for x in run_rows
                if x.info
                and x.info.block == r.block
                and x.treatment == t
                and x.status == "ok"
                and math.isfinite(x.metrics.eta_ss)
            ]
            for t in names
        ]
        series.append((r.title, values))
    if any(v for _, values in series for v in values):
        figures.plot_angle_efficiency(names, series, fig / "cross_eta.pdf")
        store["crossfig"] = "\n"


def _write_campaign(
    results: list[camp.AngleResult],
    run_rows: list[camp.RunRow],
    store: dict[str, str],
    frag: Path,
    fig: Path,
) -> None:
    """Tables of each angle of a session by passes, and the table over all angles."""
    calls = []
    for n, res in enumerate(results, start=1):
        if not res.treatments:
            continue
        key = f"camp{n}"
        rows = []
        for t in res.treatments:
            settled = res.settled[t]
            lines = [
                _med_range(
                    res.summaries[m.key, t],
                    m.digits,
                    camp.censored_fields(res.summaries[m.key, t], settled)
                    if m.key == "settling_s"
                    else set(),
                )
                for m in camp.METRICS
            ]
            count = res.summaries[camp.PRIMARY, t].n
            if settled < count:
                lines[2].append(f"({settled}/{count})")
            cells = [_stack(x) for x in lines]
            hits, total = res.hits[t]
            rows.append([_esc(t), str(count), *cells, f"{hits}/{total}"])
        store[f"{key}_summary"] = _rows(rows, "\\addlinespace")
        pairs = []
        for pair in res.tests[camp.PRIMARY].pairs:
            d, e = pair.difference, pair.equivalence
            same = "--"
            if e is not None:
                same = "n too small" if e.equivalent is None else ("yes" if e.equivalent else "no")
            pairs.append(
                [
                    _esc(pair.a),
                    _esc(pair.b),
                    str(pair.n),
                    f"{d.estimate:+.2f}",
                    _interval(d.ci_low, d.ci_high),
                    _p(pair.wilcoxon.p_value),
                    _p(pair.p_holm),
                    same,
                ]
            )
        if pairs:
            store[f"{key}_pairs"] = _rows(pairs)
            if res.single_peak:
                store[f"{key}_equivalence"] = (
                    "``Equivalent'' is yes when the 90\\,\\% confidence interval of the difference "
                    f"is inside $\\pm${camp.EQUIVALENCE_MARGIN_PP:g} percentage point of "
                    "$\\eta_{ss}$. The margin was fixed before the first campaign data.\\par\n"
                )
            else:
                store[f"{key}_equivalence"] = (
                    "The ``Equivalent'' column is filled only at 90 degrees, where the P-V curve "
                    "has one peak.\\par\n"
                )
        title = latex_escape(res.title)
        quality = _quality_text([r.run for r in run_rows if r.info and r.info.block == res.block])
        calls.append(f"\\CampAngle{{{key}}}{{{title}}}{{{_passes_text(res) + quality}}}\n")
    if not calls:
        return
    shown = [r for r in results if r.treatments]
    names = sorted({t for r in shown for t in r.treatments})
    store["crosshead"] = _rows([["\\hd{Algorithm}"] + [f"\\hd{{{_esc(r.title)}}}" for r in shown]])
    cross = []
    for t in names:
        line = [_esc(t)]
        for r in shown:
            s = r.summaries.get((camp.PRIMARY, t))
            line.append(_stack([*_med_range(s, 1), f"n={s.n}"], "l") if s else "--")
        cross.append(line)
    store["cross"] = _rows(cross, "\\addlinespace")
    _write_campaign_figure(shown, run_rows, names, store, fig)
    calls.append(f"\\CampCross{{{'X' * len(shown)}}}\n")
    _write(frag / "campaign.tex", _template("campaign.tex") + "".join(calls))


def _plain_static_rows(rows: list[dict]) -> list[list[str]]:
    out = []
    for r in rows:
        text = [_stack(_two_lines(plain.time_text(r["time_s"], r["counted"])))]
        text += [_stack(_two_lines(plain.spread_text(r[k]))) for k in ("kept_pct", "energy_pct")]
        if r["fastest"]:
            text[0] = f"\\textbf{{{text[0]}}}"
        if r["strongest"]:
            text[1] = f"\\textbf{{{text[1]}}}"
        out.append([_esc(r["algorithm"]), *text, str(r["counted"]), str(r["left_out"])])
        lines = []
        if any(d["reached"] for d in r["by_duty"]):
            parts = [
                f"{d['duty']:.2f}: {plain.time_text(d['time_s'], d['counted'])}"
                f"{' s' if d['reached'] else ''} ({d['counted']} run{'s' * (d['counted'] != 1)})"
                for d in r["by_duty"]
            ]
            lines.append("By start duty: " + "; ".join(parts))
        if r["outcome_text"]:
            lines.append(r["outcome_text"])
        out += [["", f"\\multicolumn{{5}}{{L{{13.6cm}}}}{{{_esc(x)}}}"] for x in lines]
    return out


def _plain_dynamic_rows(s: dict) -> list[list[str]]:
    out = []
    for r in s["algorithms"]:
        cells = [_stack(_two_lines(plain.spread_text(r["energy_pct"])))]
        if r["strongest"]:
            cells[0] = f"\\textbf{{{cells[0]}}}"
        for x in r["levels"]:
            if not x["counted"]:
                cells.append("--")
                continue
            lines = _two_lines(plain.time_text(x["recovery_s"], x["counted"]))
            # The time covers only the runs that got back: say how many.
            if x["recovered"] < x["counted"]:
                lines.append(f"back in {x['recovered']} of {x['counted']}")
            cells.append(_stack(lines))
        out.append([_esc(r["algorithm"]), *cells, str(r["counted"]), str(r["left_out"])])
    return out


def _two_lines(text: str) -> list[str]:
    """`6.0 (5.9 - 6.2)` with the range on its own line, to keep the columns narrow."""
    head, mark, rest = text.partition(" (")
    return [_esc(head), _esc("(" + rest)] if mark else [_esc(text)]


def _write_plain(
    summary: dict, colors: dict[str, str], store: dict[str, str], frag: Path, fig: Path
) -> None:
    """The first page: one headline, one table and one chart for each scenario."""
    calls = []
    for n, s in enumerate(summary["scenarios"], start=1):
        key = f"plain{n}"
        if not s["algorithms"]:
            title, headline = _esc(s["title"]), _esc(s["headline"])
            calls.append(f"\\subsection{{{title}}}\n\\textbf{{{headline}}}\\par\n")
        else:
            figures.plot_plain(s["chart"], colors, fig / f"{key}.pdf")
            if s["kind"] == "static":
                store[f"{key}_rows"] = _rows(_plain_static_rows(s["algorithms"]), "\\addlinespace")
                calls.append(
                    f"\\PlainStatic{{{key}}}{{{_esc(s['title'])}}}{{{_esc(s['headline'])}}}\n"
                )
            else:
                steps = [
                    f"\\hd{{{_esc(x['light'])}, {x['change']} [s]}}"
                    if "visit" in x["change"]
                    else f"\\hd{{Light {_esc(x['light'])} [s]}}"
                    for x in s["steps"]
                ]
                head = ["\\hd{Algorithm}", "\\hd{Energy harvested [\\%]}", *steps]
                head += ["\\hd{Runs counted}", "\\hd{Left out}"]
                store[f"{key}_head"] = _rows([head])
                store[f"{key}_rows"] = _rows(_plain_dynamic_rows(s), "\\addlinespace")
                calls.append(
                    f"\\PlainDynamic{{{key}}}{{{_esc(s['title'])}}}{{{_esc(s['headline'])}}}"
                    f"{{{'R{1.9cm}' * len(steps)}}}\n"
                )
        items = [
            f"Left out: {x['algorithm']}{f', pass {x["pass_no"]}' if x['pass_no'] else ''}: "
            f"{x['reason']}."
            for x in s["left_out"]
        ]
        if s["not_measured"]:
            items.append(f"Planned runs that were not measured: {s['not_measured']}.")
        items += s["warnings"]
        if items:
            body = "".join(f"\\item {_esc(x)}\n" for x in items)
            calls.append(f"\\begin{{itemize}}\\footnotesize\n{body}\\end{{itemize}}\n")
    if not calls:
        return
    notes = "".join(f"\\item {_esc(x)}\n" for x in summary["how_to_read"])
    calls.append(f"\\PlainNotes{{{notes}}}\n")
    _write(frag / "plain.tex", _template("plain.tex") + "".join(calls))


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
    _write(directory / "report.tex", _template("report.tex"))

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
    # An automatic session does not use the checklist: report the plan instead,
    # unless the operator did record steps.
    planned = [i for i in dyn.plan_items(session) if i.kind in ("sweep", "run")]
    auto = bool(planned) and all(s.status == "todo" for s in steps)
    m.append("\\newif\\ifrptautoplan\n" + ("\\rptautoplantrue\n" if auto else ""))
    states = [session.results.get(i.id, {}).get("status") for i in planned]
    m.append(macro("rptPlanTotal", len(planned)))
    for st, name in (("done", "Done"), ("skipped", "Skipped"), ("failed", "Failed")):
        m.append(macro(f"rptPlan{name}", states.count(st)))
    other = len(states) - sum(states.count(st) for st in ("done", "skipped", "failed"))
    m.append(macro("rptPlanTodo", other))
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
    # Dynamic runs and their calibration sweeps have their own section.
    dyn_groups = dyn.analyse_session(session, curves, runs)
    dyn_runs, dyn_curves = dyn.dynamic_ids(session, runs) if dyn_groups else (set(), set())
    static_runs = {k: v for k, v in runs.items() if k not in dyn_runs}
    kept = {an.resolve_reference(r, curves) for r in static_runs.values()}
    static_curves = {k: v for k, v in curves.items() if k not in dyn_curves or k in kept}
    by_curve: dict[str, list[tuple[str, RunRecord]]] = {}
    noref: list[tuple[str, RunRecord]] = []
    for rid, run in sorted(static_runs.items()):
        key = an.resolve_reference(run, curves)
        (by_curve.setdefault(key, []) if key else noref).append((rid, run))
    # A session by passes is shown in time order. Any other session keeps the
    # order of the curve ids.
    info = ps.pass_runs(session, curves, static_runs)
    late = (math.inf, "")

    def _time_key(rid: str, run: RunRecord) -> tuple:
        p = info.get(rid)
        return (p.order if p else math.inf, run.algorithm, run.captured_at, rid)

    def _curve_key(cid: str) -> tuple:
        return min(((info[r].order, "") for r, _ in by_curve[cid] if r in info), default=late) + (
            cid,
        )

    cids = sorted(by_curve, key=_curve_key) if info else sorted(by_curve)
    algo_list = [r.algorithm for r in runs.values()]
    colors = figures.algorithm_colors(algo_list)

    calls = []
    bare_rows = []
    for cid in sorted(static_curves):
        if cid not in by_curve:
            bare_rows.append(
                _facts_row(f"{curves[cid].title or curves[cid].label} ({cid})", curves[cid])
            )
    faulty = frozenset(
        r.run_id
        for r in camp.run_rows(session, curves, static_runs)
        if r.status.startswith(an.FAULT_PREFIXES)
    )
    for k, cid in enumerate(cids, start=1):
        key = f"curve{k}"
        curve = curves[cid]
        if info:
            graded = sorted(by_curve[cid], key=lambda t: _time_key(*t))
        else:
            graded = sorted(by_curve[cid], key=lambda t: (t[1].algorithm, t[1].captured_at, t[0]))
        facts = an.curve_facts(curve)
        title = f"{curve.title or curve.label} ({cid})"
        first = next((info[r] for r, _ in graded if r in info), None)
        heading = title
        if first is not None:
            heading = f"Pass {first.pass_no}, {ps.block_title(first.block, session.positions)}"
        calls.append(f"\\ReportCurve{{{key}}}{{{_esc(heading)}}}\n")
        store[f"{key}_facts"] = _rows([_facts_row(title, curve)])
        if facts is not None:
            store[f"{key}_figs"] = "\n"
            figures.plot_curve(curve, fig / f"{key}_iv.pdf")
            ok_runs = [(r, x) for r, x in graded if an.not_graded_reason(x, curve) is None]
            figures.plot_power_time(ok_runs, facts.p_max, colors, fig / f"{key}_power.pdf")
            figures.plot_trajectories(curve, ok_runs, colors, fig / f"{key}_traj.pdf")
        results = []
        rows = []
        for rid, run in graded:
            reason = an.not_graded_reason(run, curve)
            if reason is not None:
                rows.append(_not_graded_row(rid, run, reason))
                continue
            ref = camp.reference_of(run, info.get(rid), curves) if rid in info else None
            mt = an.run_metrics(rid, run, curve, p_mpp=ref.p_mpp if ref else None)
            results.append((mt, run))
            row = _run_row(mt, run)
            if rid in faulty:
                row[0] += " (left out)"
            rows.append(row)
        store[f"{key}_metrics"] = _rows(rows)
        if any(mt.above_reference for mt, _ in results):
            store[f"{key}_above"] = "\n"
        groups: dict[str, list[an.RunMetrics]] = {}
        for mt, run in results:
            # Both are listed above, but neither is a result.
            if not run.aborted and mt.run_id not in faulty:
                groups.setdefault(run.algorithm, []).append(mt)
        agg = [an.aggregate(a, g) for a, g in sorted(groups.items()) if len(g) >= 2]
        if agg:
            store[f"{key}_aggregate"] = _rows([_aggregate_row(a) for a in agg])
    _write(frag / "curves.tex", "".join(calls))
    if info:
        run_rows = camp.run_rows(session, curves, static_runs)
        results = camp.analyse(session, curves, static_runs, run_rows)
        _write_campaign(results, run_rows, store, frag, fig)
        _write_passes(info, curves, runs, store, frag, session.positions, faulty)
    if dyn_groups:
        _write_dynamic(dyn_groups, colors, store, frag, fig)
    _write_plain(plain.summarise(session, curves, runs), colors, store, frag, fig)
    if bare_rows:
        store["barecurves"] = _rows(bare_rows)
        # The sweep after the last pass of an angle grades no run by itself.
        bare = {c for c in static_curves if c not in by_curve}
        if bare <= {p.after_id for p in info.values()} - {p.before_id for p in info.values()}:
            store["closing"] = "\n"
    if noref:
        store["noref"] = _rows(
            [
                [
                    _run_name(rid, run),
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
    notes = [_note_item(s.title, s.notes) for s in steps if s.notes.strip()]
    for cid, curve in sorted(curves.items()):
        if curve.notes.strip():
            notes.append(_note_item("Curve " + cid, curve.notes))
    for rid, run in sorted(runs.items()):
        if run.notes.strip():
            notes.append(_note_item("Run " + rid, run.notes))
    if notes:
        _write(frag / "notes.tex", "".join(notes))

    app = []
    ordered = [(rid, run) for cid in cids for rid, run in by_curve[cid]] + noref
    ordered += [(rid, runs[rid]) for rid in sorted(dyn_runs) if rid in runs]
    blocks: dict[tuple, list[tuple[str, RunRecord]]] = {}
    for rid, run in ordered:
        blocks.setdefault(_settings_key(run), []).append((rid, run))
    for n, members in enumerate(blocks.values(), start=1):
        store[f"block{n}_settings"] = _rows(_settings_rows(members[0][1]))
        _write(frag / f"block{n}_runs.tex", _run_list(members))
        app.append(f"\\SettingsBlock{{block{n}}}{{{len(members)}}}\n")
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
