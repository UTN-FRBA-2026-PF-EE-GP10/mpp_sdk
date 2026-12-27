"""Results of a session by passes: one row per run, and paired statistics for
each angle of panel B. The same numbers feed the PDF, `metrics.csv` and `stats.csv`.

The reference of a run is interpolated between the sweep before and the sweep
after its pass, at the planned time of the run.
"""

from __future__ import annotations

import csv
import functools
import io
import itertools
import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from .. import nonparametric as npt
from ..curves.record import CurveRecord
from ..runs.record import RunRecord
from ..sessions.positions import angle_text
from ..sessions.record import SessionRecord
from . import analysis as an
from . import dynamic as dyn
from . import passes as ps

EQUIVALENCE_MARGIN_PP = 1.0
"""Margin of the equivalence test, in percentage points of steady-state
efficiency. Decided before the first campaign data; do not change it after."""

SINGLE_PEAK_ANGLE = 90
"""Angle of panel B at which both panels see the same light: one peak."""

ALPHA = 0.05

PRIMARY = "eta_ss_pct"

# The exact Friedman test takes seconds (5 algorithms, 12 passes), so only the
# primary metric asks for it. The other metrics use the chi-square approximation.
PRIMARY_FRIEDMAN = "auto"


@dataclass(frozen=True)
class Metric:
    key: str  # CSV column
    label: str
    attr: str  # field of `analysis.RunMetrics`
    scale: float
    digits: int  # decimals shown


METRICS = (
    Metric(PRIMARY, "Steady-state efficiency [%]", "eta_ss", 100.0, 1),
    Metric("eta_run_pct", "Whole-run efficiency [%]", "eta_run", 100.0, 1),
    Metric("settling_s", "Settling time [s]", "settling_s", 1.0, 2),
    Metric("startup_loss_j", "Start-up energy loss [J]", "e_loss_j", 1.0, 2),
    Metric("ripple_w", "Power ripple [W]", "ripple_w", 1.0, 3),
    Metric("ripple_v", "Voltage ripple [V]", "ripple_v", 1.0, 2),
)
_DECIMALS = 4  # values that agree to this many decimals are ties in the tests


@dataclass(frozen=True)
class Reference:
    p_mpp: float
    basis: str  # "interpolated", "before only", "after only" or "curve"
    p_before: float | None = None
    p_after: float | None = None


@dataclass(frozen=True)
class RunRow:
    run_id: str
    run: RunRecord
    info: ps.PassRun | None
    treatment: str
    ref: Reference | None
    metrics: an.RunMetrics | None
    status: str  # "ok", or why the run is left out of the statistics


@dataclass(frozen=True)
class Summary:
    n: int
    median: float | None
    q1: float | None
    q3: float | None
    low: float | None = None
    high: float | None = None


@dataclass(frozen=True)
class Pair:
    a: str
    b: str
    wilcoxon: npt.WilcoxonResult
    p_holm: float
    difference: npt.HodgesLehmannResult  # a - b
    equivalence: npt.EquivalenceResult | None
    n: int  # passes in which both ran
    dropped: int


def smallest_holm_p(pairs: tuple[Pair, ...]) -> float:
    """The smallest corrected p that the exact test can give with these passes."""
    if not pairs:
        return 1.0
    return min(1.0, len(pairs) * 2.0 ** (1 - max(p.n for p in pairs)))


@dataclass(frozen=True)
class Tests:
    n: int  # passes with all treatments, used by the Friedman test
    dropped: int  # the other passes
    friedman: npt.FriedmanResult | None
    pairs: tuple[Pair, ...]


@dataclass(frozen=True)
class AngleResult:
    block: str
    angle: int | None
    title: str
    treatments: tuple[str, ...]
    n_passes: int
    summaries: dict[tuple[str, str], Summary]  # (metric key, treatment)
    hits: dict[str, tuple[int, int]]  # treatment -> (hits, runs)
    above: dict[str, int]  # treatment -> runs above 100 % of the reference
    settled: dict[str, int]  # treatment -> runs that settled
    tests: dict[str, Tests]  # by metric key
    censor_s: float = 0.0  # settling time given to a run that never settles

    @property
    def single_peak(self) -> bool:
        return self.angle == SINGLE_PEAK_ANGLE


def _power_of(curves: Mapping[str, CurveRecord], cid: str | None) -> float | None:
    curve = curves.get(cid) if cid else None
    facts = an.curve_facts(curve) if curve is not None else None
    return facts.p_max if facts is not None and facts.p_max > 0 else None


def reference_of(
    run: RunRecord, info: ps.PassRun | None, curves: Mapping[str, CurveRecord]
) -> Reference | None:
    """The reference power of a run, or None if no sweep gives one."""
    if info is not None:
        a, b = _power_of(curves, info.before_id), _power_of(curves, info.after_id)
        if a is not None and b is not None and info.position is not None:
            return Reference(a + info.position * (b - a), "interpolated", a, b)
        if a is not None:
            return Reference(a, "before only", a, b)
        if b is not None:
            return Reference(b, "after only", a, b)
    p = _power_of(curves, an.resolve_reference(run, curves))
    return Reference(p, "curve") if p is not None else None


def graded_metrics(
    run_id: str, run: RunRecord, ref: Reference, curves: Mapping[str, CurveRecord]
) -> tuple[an.RunMetrics | None, str]:
    """Metrics of a run against `ref` and a status text."""
    key = an.resolve_reference(run, curves)
    # `run_metrics` also checks its curve; any sweep with this power will do.
    curve = curves.get(key) if key else None
    if curve is None:
        curve = CurveRecord(
            captured_at=run.captured_at,
            label="reference",
            measurement="sweep",
            panels=(),
            points=((1.0, ref.p_mpp),),
        )
    reason = an.not_graded_reason(run, curve)
    if reason is not None:
        return None, reason
    return an.run_metrics(run_id, run, curve, p_mpp=ref.p_mpp), "ok"


def _treatments_by_item(session: SessionRecord) -> set[str]:
    """Algorithms that run more than once in one pass, so need their start duty."""
    seen: set[tuple] = set()
    repeated = set()
    for item in dyn.plan_items(session):
        if item.kind != "run" or item.pass_no is None:
            continue
        key = (item.block, item.pass_no, item.algorithm)
        if key in seen:
            repeated.add(item.algorithm)
        seen.add(key)
    return repeated


def _fault_of(
    run: RunRecord, info: ps.PassRun | None, ref: Reference, curves: Mapping[str, CurveRecord]
) -> str | None:
    """The dropout rule, against the curve linked to the run or a sweep around its pass."""
    ids = [an.resolve_reference(run, curves)]
    ids += [info.before_id, info.after_id] if info else []
    curve = next((curves[c] for c in ids if c in curves), None)
    t = np.array([s.t for s in run.samples], dtype=float)
    if curve is None or t.size < 2 or not np.all(np.diff(t) > 0):
        return None
    v = np.array([s.voltage for s in run.samples], dtype=float)
    i = np.array([s.current for s in run.samples], dtype=float)
    return an.bench_fault(t, v, i, curve, ref.p_mpp)


def run_rows(
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
    runs: Mapping[str, RunRecord],
) -> list[RunRow]:
    """One row for every run, in plan order, then the runs outside the plan."""
    info = ps.pass_runs(session, curves, runs)
    repeated = _treatments_by_item(session)
    dynamic, _ = dyn.dynamic_ids(session, runs)
    rows = []
    for rid, run in sorted(
        runs.items(), key=lambda t: (info[t[0]].order if t[0] in info else math.inf, t[0])
    ):
        p = info.get(rid)
        name = ps.treatment(run, p, repeated) if p else run.algorithm
        if rid in dynamic:
            rows.append(RunRow(rid, run, p, name, None, None, "dynamic run, see the report"))
            continue
        ref = reference_of(run, p, curves)
        if ref is None:
            rows.append(RunRow(rid, run, p, name, None, None, "no reference power"))
            continue
        m, status = graded_metrics(rid, run, ref, curves)
        if run.aborted and status == "ok":
            status = "aborted"
        if status == "ok":
            status = _fault_of(run, p, ref, curves) or "ok"
        rows.append(RunRow(rid, run, p, name, ref, m, status))
    return rows


def _summary(values: list[float]) -> Summary:
    if not values:
        return Summary(0, None, None, None)
    q1, med, q3 = np.percentile(values, [25, 50, 75])
    return Summary(len(values), float(med), float(q1), float(q3), min(values), max(values))


def censored_fields(s: Summary, settled: int) -> set[str]:
    """The settling statistics that are only lower bounds. Runs that never settle
    sort last, so a quantile is a bound when it interpolates with one of them."""
    ranks = {"min": 0.0, "q1": 0.25, "median": 0.5, "q3": 0.75, "max": 1.0}
    return {name for name, q in ranks.items() if s.n and math.ceil(q * (s.n - 1)) >= settled}


def _value(row: RunRow | None, metric: Metric, censor_s: float) -> float | None:
    if row is None or row.status != "ok" or row.metrics is None:
        return None
    x = getattr(row.metrics, metric.attr)
    # A run that never settles is censored, not missing: it gets `censor_s`, which
    # is worse than any settled time. `e_loss_j` is None only with bad timestamps.
    if x is None and metric.attr == "settling_s" and row.metrics.e_loss_j is not None:
        x = censor_s
    return None if x is None or not math.isfinite(x) else metric.scale * x


@functools.cache
def _friedman(table: tuple[tuple[float, ...], ...], method: str) -> npt.FriedmanResult:
    # Cached: the PDF and the CSV files of one export ask for the same table.
    return npt.friedman(table, decimals=_DECIMALS, method=method)


def _tests(
    metric: Metric, treatments: list[str], table: list[list[float | None]], equivalence: bool
) -> Tests:
    kept, dropped = npt.complete_blocks(table)
    friedman = None
    if len(treatments) >= 2 and len(kept) >= 2:
        method = PRIMARY_FRIEDMAN if metric.key == PRIMARY else "chi2"
        friedman = _friedman(tuple(tuple(line) for line in kept), method)
    raw = []
    for i, j in itertools.combinations(range(len(treatments)), 2):
        # Each pair keeps its own passes: a lost run of a third treatment is no loss.
        both, lost = npt.complete_blocks([[line[i], line[j]] for line in table])
        if not both:
            continue
        first, second = zip(*both, strict=True)
        diff = npt.paired_differences(second, first)  # i - j
        w = npt.wilcoxon_signed_rank(diff, decimals=_DECIMALS)
        raw.append((i, j, diff, w, len(both), len(lost)))
    adjusted = npt.holm([r[3].p_value for r in raw], alpha=ALPHA).adjusted if raw else ()
    pairs = tuple(
        Pair(
            treatments[i],
            treatments[j],
            w,
            p,
            npt.hodges_lehmann(diff, decimals=_DECIMALS),
            npt.equivalence_test(
                diff, margin=EQUIVALENCE_MARGIN_PP, decimals=_DECIMALS, alpha=ALPHA
            )
            if equivalence
            else None,
            n,
            lost,
        )
        for (i, j, diff, w, n, lost), p in zip(raw, adjusted, strict=True)
    )
    return Tests(len(kept), len(dropped), friedman, pairs)


def analyse(
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
    runs: Mapping[str, RunRecord],
    rows: list[RunRow] | None = None,
) -> list[AngleResult]:
    """One result for each static block of a session by passes, in plan order."""
    rows = run_rows(session, curves, runs) if rows is None else rows
    items = [
        i
        for i in dyn.plan_items(session)
        if i.kind == "run" and i.pass_no is not None and not dyn.is_dynamic(i)
    ]
    by_key = {(r.info.block, r.info.pass_no, r.treatment): r for r in rows if r.info}
    out = []
    for block in dict.fromkeys(i.block for i in items):
        mine = [r for r in rows if r.info and r.info.block == block]
        passes = sorted({i.pass_no for i in items if i.block == block})
        # Only treatments with a usable run: one that never ran would drop every pass.
        treatments = sorted({r.treatment for r in mine if r.status == "ok"})
        first = next(i for i in items if i.block == block)
        angle = first.b_angle if first.b_angle is not None else ps.angle_of(block)
        summaries, tests = {}, {}
        censor_s = max(
            (r.run.samples[-1].t - r.run.samples[0].t for r in mine if r.status == "ok"),
            default=0.0,
        )
        for metric in METRICS:
            table = [
                [_value(by_key.get((block, p, t)), metric, censor_s) for t in treatments]
                for p in passes
            ]
            for k, t in enumerate(treatments):
                summaries[metric.key, t] = _summary(
                    [line[k] for line in table if line[k] is not None]
                )
            tests[metric.key] = _tests(
                metric,
                treatments,
                table,
                metric.key == PRIMARY and angle == SINGLE_PEAK_ANGLE,
            )
        hits, above, settled = {}, {}, {}
        for t in treatments:
            ok = [r.metrics.hit for r in mine if r.treatment == t and r.status == "ok"]
            hits[t] = (sum(ok), len(ok))
            settled[t] = sum(
                r.metrics.settling_s is not None
                for r in mine
                if r.treatment == t and r.status == "ok"
            )
            count = sum(
                r.metrics.above_reference for r in mine if r.treatment == t and r.status == "ok"
            )
            if count:
                above[t] = count
        title = f"panel B at {angle_text(angle, session.positions)}" if angle is not None else block
        out.append(
            AngleResult(
                block,
                angle,
                title,
                tuple(treatments),
                len(passes),
                summaries,
                hits,
                above,
                settled,
                tests,
                censor_s,
            )
        )
    return out


def _cell(x: object) -> str:
    if x is None:
        return ""
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:.6g}" if math.isfinite(x) else ""
    text = str(x)
    # A spreadsheet must not read record text as a formula.
    return f"'{text}" if text.startswith(("=", "+", "@")) else text


def _csv(header: list[str], lines: list[list[object]]) -> str:
    buf = io.StringIO()
    # Every cell is quoted: two bare numbers side by side read as coordinates to
    # the privacy scan of the export.
    writer = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_ALL)
    writer.writerow(header)
    writer.writerows([_cell(x) for x in line] for line in lines)
    return buf.getvalue()


def _settings_text(run: RunRecord) -> str:
    s = run.settings or {}
    params = s.get("algorithm_params")
    params = dict(params) if isinstance(params, dict) else {}
    for key in ("seed", "control_period_ms", "averaging"):
        if s.get(key) is not None:
            params[key] = s[key]
    return "; ".join(f"{k}={v}" for k, v in sorted(params.items()))


def metrics_csv(rows: list[RunRow]) -> str:
    """One line per run."""
    header = [
        "run_id", "algorithm", "treatment", "source", "block", "b_angle", "pass_no",
        "initial_duty", "status", "reference_basis", "p_ref_w", "p_before_w", "p_after_w",
        "reference_drift_pct", "n_samples", *(m.key for m in METRICS), "global_peak_hit",
        "above_reference",
        "algorithm_settings",
        "bad_frames", "suspect_readings", "settle_failures", "step_period_max_ms",
    ]  # fmt: skip
    lines = []
    for r in rows:
        p, ref, m = r.info, r.ref, r.metrics
        duty = p.initial_duty if p else (r.run.settings or {}).get("initial_duty")
        drift = None
        if ref and ref.p_before and ref.p_after:
            drift = 100 * (ref.p_after - ref.p_before) / ref.p_before
        values = []
        for metric in METRICS:
            x = getattr(m, metric.attr) if m else None
            values.append(None if x is None else metric.scale * x)
        lines.append(
            [
                r.run_id, r.run.algorithm, r.treatment, r.run.source,
                p.block if p else None, p.angle if p else None, p.pass_no if p else None,
                duty, r.status, ref.basis if ref else None, ref.p_mpp if ref else None,
                ref.p_before if ref else None, ref.p_after if ref else None, drift,
                m.n_samples if m else None, *values, m.hit if m else None,
                m.above_reference if m else None,
                _settings_text(r.run),
                r.run.bad_frames, r.run.suspect_readings, r.run.settle_failures,
                r.run.step_period_max_ms,
            ]
        )  # fmt: skip
    return _csv(header, lines)


def stats_csv(results: list[AngleResult]) -> str:
    """Summaries and tests of every angle and metric, one result per line.

    Only the steady-state efficiency is primary. The tests of the other metrics
    are exploratory: Holm corrects inside one metric and one angle only.
    """
    header = [
        "block", "b_angle", "metric", "role", "test", "treatment_a", "treatment_b", "n",
        "method",
        "passes_dropped", "settled", "median", "q1", "q3", "min", "max",
        "statistic", "p_value", "p_holm",
        "estimate_a_minus_b", "ci_low", "ci_high", "confidence", "margin", "equivalent", "note",
    ]  # fmt: skip
    lines = []

    def add(res: AngleResult, metric: str, test: str, **values: object) -> None:
        base = {
            "block": res.block,
            "b_angle": res.angle,
            "metric": metric,
            "role": "primary" if metric == PRIMARY else "secondary",
            "test": test,
            **values,
        }
        lines.append([base.get(k) for k in header])

    for res in results:
        for metric in METRICS:
            key = metric.key
            for t in res.treatments:
                s = res.summaries[key, t]
                values = {
                    "median": s.median,
                    "q1": s.q1,
                    "q3": s.q3,
                    "min": s.low,
                    "max": s.high,
                }
                if key == "settling_s":
                    # The censor value is not a measured time, only a lower bound.
                    bounds = censored_fields(s, res.settled[t])
                    values = {
                        k: f">{x:.6g}" if k in bounds and x is not None else x
                        for k, x in values.items()
                    }
                add(
                    res, key, "summary", treatment_a=t, n=s.n, **values,
                    settled=res.settled[t] if key == "settling_s" else None,
                )  # fmt: skip
            tests = res.tests[key]
            f = tests.friedman
            add(
                res, key, "friedman", n=tests.n, passes_dropped=tests.dropped,
                statistic=f.statistic if f else None, p_value=f.p_value if f else None,
                method=f.method if f else None,
            )  # fmt: skip
            for pair in tests.pairs:
                who = {
                    "treatment_a": pair.a,
                    "treatment_b": pair.b,
                    "n": pair.n,
                    "passes_dropped": pair.dropped,
                }
                d, w = pair.difference, pair.wilcoxon
                if key == "settling_s" and any(
                    res.settled[t] < res.hits[t][1] for t in (pair.a, pair.b)
                ):
                    who["note"] = (
                        "censored: a run that never settled counts with the longest run time, "
                        "so the estimate and the interval are not measured differences"
                    )
                add(
                    res, key, "wilcoxon", **who,
                    method=w.method, statistic=w.statistic, p_value=w.p_value, p_holm=pair.p_holm,
                    estimate_a_minus_b=d.estimate, ci_low=d.ci_low, ci_high=d.ci_high,
                    confidence=d.confidence_achieved,
                )  # fmt: skip
                e = pair.equivalence
                if e is not None:
                    add(
                        res, key, "equivalence", **who,
                        estimate_a_minus_b=e.estimate, ci_low=e.ci_low, ci_high=e.ci_high,
                        confidence=e.confidence_achieved, margin=e.margin,
                        equivalent=e.equivalent,
                    )  # fmt: skip
    return _csv(header, lines)


def csv_files(
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
    runs: Mapping[str, RunRecord],
) -> dict[str, str]:
    """`metrics.csv` and `stats.csv` as text."""
    rows = run_rows(session, curves, runs)
    return {
        "metrics.csv": metrics_csv(rows),
        "stats.csv": stats_csv(analyse(session, curves, runs, rows)),
    }
