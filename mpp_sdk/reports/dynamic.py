"""Numbers for the dynamic lamp scenario of the session report.

A dynamic run follows a lamp staircase (plateaus). The reference power of a
plateau is the P_mpp of the calibration sweep at that lamp level, so the
reference over time P_ref(t) is piecewise constant. All metric maths is in
`mpp_sdk.metrics`; this module picks the inputs and gathers the results.

Plateau times are counted from the start of the run record. The runner sends
the lamp command at the first poll after a plateau start and the lamp needs
time to follow, so the alignment is nominal. The record has no marker of the
real step times.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, replace

import numpy as np

from .. import metrics
from ..curves.record import CurveRecord
from ..runs.record import RunRecord
from ..sessions.protocol import PlanItem
from ..sessions.record import SessionRecord
from . import analysis as an

CALIBRATION_TOLERANCE = 0.05
"""A before and an after sweep that differ by more than this fraction of their
mean are flagged. The lamp or the panels drifted during the block."""

LAMP_STEP_LEAD_S = 1.0
"""On the bench, the light changes up to this long before the planned time in the
run record: the runner starts its lamp clock before the first sample. Only for
records without the times of the lamp commands."""

_LAMP_LAG_S = 3.0
"""The lamp has reached its new level this long after a step."""


@dataclass(frozen=True)
class Plateau:
    index: int  # 1-based
    start_s: float
    duration_s: float
    alpha_deg: float | None
    power: float | None  # lamp power fraction
    curve_ref: str | None  # plan id of the calibration sweep before the runs

    @property
    def end_s(self) -> float:
        return self.start_s + self.duration_s


@dataclass(frozen=True)
class Calibration:
    """The reference power of one plateau."""

    index: int
    p_before: float | None
    p_after: float | None
    p_ref: float | None
    differs: bool

    @property
    def basis(self) -> str:
        if self.p_ref is None:
            return "none"
        if self.p_before is not None and self.p_after is not None:
            return "mean"
        return "before" if self.p_before is not None else "after"

    @property
    def spread(self) -> float | None:
        """Relative difference of the two sweeps against their mean."""
        if self.p_before is None or self.p_after is None:
            return None
        return (self.p_after - self.p_before) / self.p_ref


@dataclass(frozen=True)
class PlateauResult:
    index: int
    status: str  # "ok", "no data" (run does not cover it) or "no reference"
    p_ref: float | None
    tail_mean: float | None = None
    ratio: float | None = None  # tail_mean / p_ref
    hit: bool | None = None
    e_loss_j: float | None = None
    reacq_s: float | None = None  # None: never, or plateau 1 (no step into it)


@dataclass(frozen=True)
class DynRun:
    run_id: str
    item_id: str
    algorithm: str
    aborted: bool
    eta_dyn: float | None  # fraction
    eta_note: str | None  # why eta_dyn is missing
    plateaus: tuple[PlateauResult, ...]

    @property
    def above_reference(self) -> bool:
        return self.eta_dyn is not None and self.eta_dyn > 1.0

    @property
    def n_evaluated(self) -> int:
        return sum(1 for p in self.plateaus if p.status == "ok")

    @property
    def n_hits(self) -> int:
        return sum(1 for p in self.plateaus if p.hit)

    @property
    def hit_ratio(self) -> float | None:
        n = self.n_evaluated
        return self.n_hits / n if n else None


@dataclass(frozen=True)
class DynEntry:
    """A planned dynamic run: graded, or not graded with a reason."""

    item_id: str
    run_id: str | None
    algorithm: str
    result: DynRun | None
    reason: str | None


@dataclass(frozen=True)
class DynGroup:
    """The dynamic runs that share one lamp profile (one plan block)."""

    block: str
    plateaus: tuple[Plateau, ...]
    calibration: tuple[Calibration, ...]
    entries: tuple[DynEntry, ...]
    run_records: Mapping[str, RunRecord]  # by run id, graded runs only


def _get(mapping: Mapping, key: object):
    """Record by id, with or without the `.json` suffix."""
    if not isinstance(key, str):
        return None
    if key in mapping:
        return mapping[key]
    return mapping.get(key.removesuffix(".json"))


def plan_items(session: SessionRecord) -> list[PlanItem]:
    """Items of the session plan. A plan that cannot be read gives an empty list."""
    plan = session.plan
    if not isinstance(plan, dict):
        return []
    items = []
    try:
        for d in plan.get("items", ()):
            items.append(PlanItem.from_dict(d))
    except KeyError, TypeError, ValueError:
        return []
    return items


def is_dynamic(item: PlanItem) -> bool:
    return item.kind == "run" and bool(item.lamp_profile)


def _plateaus(item: PlanItem) -> tuple[Plateau, ...]:
    out = []
    for k, p in enumerate(item.lamp_profile or (), start=1):
        out.append(
            Plateau(
                index=k,
                start_s=float(p["start_s"]),
                duration_s=float(p["duration_s"]),
                alpha_deg=p.get("alpha_deg"),
                power=p.get("power"),
                curve_ref=p.get("curve_ref"),
            )
        )
    return tuple(out)


def _sweep_power(
    item_id: str | None, session: SessionRecord, curves: Mapping[str, CurveRecord]
) -> float | None:
    """P_mpp of the sweep that the runner saved for a plan item, if it exists."""
    if item_id is None:
        return None
    res = session.results.get(item_id)
    if not isinstance(res, dict) or res.get("status") != "done":
        return None
    curve = _get(curves, res.get("curve_id"))
    facts = an.curve_facts(curve) if curve is not None else None
    if facts is None or not math.isfinite(facts.p_max) or facts.p_max <= 0:
        return None
    return facts.p_max


def _calibration(
    plateaus: tuple[Plateau, ...],
    after_of: Mapping[str, str],
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
) -> tuple[Calibration, ...]:
    out = []
    for p in plateaus:
        before = _sweep_power(p.curve_ref, session, curves)
        after = _sweep_power(after_of.get(p.curve_ref or ""), session, curves)
        have = [x for x in (before, after) if x is not None]
        ref = sum(have) / len(have) if have else None
        differs = (
            before is not None
            and after is not None
            and abs(after - before) > CALIBRATION_TOLERANCE * ref
        )
        out.append(Calibration(p.index, before, after, ref, differs))
    return tuple(out)


def _after_sweeps(items: list[PlanItem], run_item: PlanItem) -> dict[str, str]:
    """Map the id of each before-sweep of the block to the after-sweep of the same lamp level."""
    last_run = max(n for n, i in enumerate(items) if i.block == run_item.block and i.kind == "run")
    after = [
        i for n, i in enumerate(items) if n > last_run and i.block == run_item.block and i.lamp
    ]
    out: dict[str, str] = {}
    for p in run_item.lamp_profile or ():
        ref = p.get("curve_ref")
        for s in after:
            if s.kind == "sweep" and s.lamp.get("alpha_deg") == p.get("alpha_deg") and ref:
                out[ref] = s.id
    return out


def not_graded_reason(run: RunRecord) -> str | None:
    """Why `run` cannot be analysed at all, or None."""
    if not run.samples:
        return "no samples"
    t = np.array([s.t for s in run.samples], dtype=float)
    p = an.run_power(run)
    volts = np.array([s.voltage for s in run.samples], dtype=float)
    if not (np.all(np.isfinite(t)) and np.all(np.isfinite(p)) and np.all(np.isfinite(volts))):
        return "NaN samples"
    if t.size > 1 and not np.all(np.diff(t) > 0):
        return "timestamps not increasing"
    return None


def run_plateaus(run: RunRecord, plateaus: tuple[Plateau, ...]) -> tuple[Plateau, ...]:
    """The plateaus as they happened in `run`: the recorded lamp command times,
    else, on hardware, each step is early by a fixed shift."""
    if not plateaus:
        return plateaus
    times = [c.get("t") for c in (run.settings or {}).get("lamp_commands") or ()]
    bounds = [plateaus[0].start_s, *times, plateaus[-1].end_s]
    measured = len(times) == len(plateaus) - 1 and all(isinstance(b, (int, float)) for b in bounds)
    if measured and all(a < b for a, b in zip(bounds, bounds[1:], strict=False)):
        starts = bounds[:-1]
    elif run.source != "hardware":
        return plateaus
    else:
        starts = [plateaus[0].start_s]
        starts += [max(p.start_s - LAMP_STEP_LEAD_S, 0.0) for p in plateaus[1:]]
    ends = [*starts[1:], plateaus[-1].end_s]
    return tuple(
        replace(p, start_s=a, duration_s=b - a)
        for p, a, b in zip(plateaus, starts, ends, strict=True)
    )


def analyse_run(
    run_id: str,
    item_id: str,
    run: RunRecord,
    plateaus: tuple[Plateau, ...],
    calibration: tuple[Calibration, ...],
) -> DynRun | str:
    """Dynamic metrics of one run, or the reason that it is not graded."""
    reason = not_graded_reason(run)
    if reason is not None:
        return reason
    plateaus = run_plateaus(run, plateaus)
    refs = [c.p_ref if c.p_ref is not None and c.p_ref > 0 else None for c in calibration]
    if all(r is None for r in refs):
        return "no calibration sweep"
    t = np.array([s.t for s in run.samples], dtype=float)
    p = an.run_power(run)
    gap = float(np.median(np.diff(t))) if t.size > 1 else 0.0
    last = len(plateaus) - 1
    results = []
    overlapped = []
    for k, (pl, ref) in enumerate(zip(plateaus, refs, strict=True)):
        mask = (t >= pl.start_s) & ((t < pl.end_s) | (k == last))
        if pl.start_s <= t[-1] and (k == last or pl.end_s > t[0]):
            overlapped.append(k)
        if ref is None:
            results.append(PlateauResult(pl.index, "no reference", None))
            continue
        # A plateau counts only if the run lasted to its end (within one sample).
        if not mask.any() or t[-1] + gap < pl.end_s - 1e-9:
            results.append(PlateauResult(pl.index, "no data", ref))
            continue
        pp, tt = p[mask], t[mask]
        tail = float(pp[-an.tail_length(pp.size) :].mean())
        e_loss = metrics.transient_energy_loss(pp, ref, tt, an.SETTLING_BAND)
        reacq = (
            metrics.reacquisition_time(pp, tt, pl.start_s, ref, an.SETTLING_BAND) if k > 0 else None
        )
        results.append(
            PlateauResult(
                pl.index,
                "ok",
                ref,
                tail_mean=tail,
                ratio=tail / ref,
                hit=bool(metrics.gmpp_hit_rate([tail], ref, an.HIT_TOLERANCE) == 1.0),
                e_loss_j=e_loss,
                reacq_s=reacq,
            )
        )
    eta, note = None, None
    missing = [plateaus[k].index for k in overlapped if refs[k] is None]
    if t.size < 2:
        note = "one sample"
    elif missing:
        note = "plateau " + ", ".join(str(i) for i in missing) + " has no calibration sweep"
    else:
        eta = metrics.staircase_energy_efficiency(
            p, t, [plateaus[k].start_s for k in overlapped], [refs[k] for k in overlapped]
        )
    return DynRun(
        run_id=run_id,
        item_id=item_id,
        algorithm=run.algorithm,
        aborted=run.aborted,
        eta_dyn=eta,
        eta_note=note,
        plateaus=tuple(results),
    )


def _run_fault(
    run: RunRecord,
    plateaus: tuple[Plateau, ...],
    calibration: tuple[Calibration, ...],
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
) -> str | None:
    """Why the light or the wiring spoiled a dynamic run, or None."""
    t = np.array([s.t for s in run.samples], dtype=float)
    v = np.array([s.voltage for s in run.samples], dtype=float)
    i = np.array([s.current for s in run.samples], dtype=float)
    before = None
    for pl, cal in zip(run_plateaus(run, plateaus), calibration, strict=True):
        res = session.results.get(pl.curve_ref or "")
        curve = _get(curves, res.get("curve_id")) if isinstance(res, dict) else None
        settled = pl.start_s + min(_LAMP_LAG_S, pl.duration_s / 2)
        around = [c for c in (before, curve) if c is not None]
        before = curve
        early = (t >= pl.start_s) & (t < settled)
        if around and early.sum() >= 2:
            fault = an.step_fault(t[early], v[early], i[early], around)
            if fault:
                return f"light level {pl.index}: {fault}"
        here = (t >= settled) & (t < pl.end_s)
        if curve is None or cal.p_ref is None or here.sum() < 2:
            continue
        fault = an.bench_fault(t[here], v[here], i[here], curve, cal.p_ref)
        if fault:
            return f"light level {pl.index}: {fault}"
    return None


def _is_item_label(label: str, name: str) -> bool:
    """A saved label is the plan item name, or the session prefix then the name."""
    return label == name or label.endswith("-" + name)


def _orphan_run_id(item: PlanItem, runs: Mapping[str, RunRecord], taken: set[str]) -> str | None:
    """Id of the newest saved run that carries the label of a planned run, if unclaimed."""
    found = [
        (r.captured_at, rid)
        for rid, r in runs.items()
        if _is_item_label(r.label, item.name) and rid.removesuffix(".json") not in taken
    ]
    return max(found)[1] if found else None


def analyse_session(
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
    runs: Mapping[str, RunRecord],
) -> list[DynGroup]:
    """Every dynamic block of the session plan, graded. Empty if there is none."""
    items = plan_items(session)
    groups: dict[str, list[PlanItem]] = {}
    for it in items:
        if is_dynamic(it):
            key = it.block + "|" + json.dumps(it.lamp_profile, sort_keys=True, default=str)
            groups.setdefault(key, []).append(it)
    out = []
    taken = {
        str(r["run_id"]).removesuffix(".json")
        for r in session.results.values()
        if isinstance(r, dict) and r.get("run_id")
    }
    for members in groups.values():
        first = members[0]
        plateaus = _plateaus(first)
        calibration = _calibration(plateaus, _after_sweeps(items, first), session, curves)
        entries = []
        used: dict[str, RunRecord] = {}
        for it in members:
            res = session.results.get(it.id)
            run_id = res.get("run_id") if isinstance(res, dict) else None
            algo = it.algorithm or "?"
            if not run_id:
                # An aborted run is saved but the runner marks the item failed
                # before it stores the run id, so look the record up by its label.
                run_id = _orphan_run_id(it, runs, taken)
                if run_id:
                    taken.add(run_id)
            if not run_id:
                status = res.get("status") if isinstance(res, dict) else None
                why = {"failed": "run failed", "skipped": "run skipped"}.get(status, "not run")
                entries.append(DynEntry(it.id, None, algo, None, why))
                continue
            run = _get(runs, run_id)
            if run is None:
                entries.append(DynEntry(it.id, run_id, algo, None, "run record not found"))
                continue
            got = analyse_run(run_id, it.id, run, plateaus, calibration)
            if not isinstance(got, str):
                # A stopped or faulty run is not graded: the report, the plain
                # summary and the paper tables must all leave it out.
                if run.aborted:
                    got = f"stopped early, after {run.samples[-1].t:.0f} s"
                else:
                    got = _run_fault(run, plateaus, calibration, session, curves) or got
            if isinstance(got, str):
                entries.append(DynEntry(it.id, run_id, run.algorithm, None, got))
            else:
                entries.append(DynEntry(it.id, run_id, run.algorithm, got, None))
                used[run_id] = run
        out.append(DynGroup(first.block, plateaus, calibration, tuple(entries), used))
    return out


def dynamic_ids(
    session: SessionRecord, runs: Mapping[str, RunRecord] | None = None
) -> tuple[set[str], set[str]]:
    """Run ids and calibration curve ids that belong to dynamic blocks.

    Runs are found by result id and, for an aborted run that has no id in the
    results, by the label of the planned item.
    """
    items = plan_items(session)
    blocks = {i.block for i in items if is_dynamic(i)}
    names = {i.name for i in items if is_dynamic(i)}
    run_ids, curve_ids = set(), set()
    for it in items:
        if it.block not in blocks:
            continue
        res = session.results.get(it.id)
        if not isinstance(res, dict):
            continue
        if it.kind == "run" and res.get("run_id"):
            run_ids.add(str(res["run_id"]).removesuffix(".json"))
        if it.kind == "sweep" and res.get("curve_id"):
            curve_ids.add(str(res["curve_id"]).removesuffix(".json"))
    for rid, run in (runs or {}).items():
        if any(_is_item_label(run.label, n) for n in names):
            run_ids.add(rid.removesuffix(".json"))
    return run_ids, curve_ids


@dataclass(frozen=True)
class PlateauAggregate:
    algorithm: str
    index: int
    n: int  # graded runs of this algorithm
    ratio: an.Stat
    hits: int
    n_ok: int  # runs that have this plateau evaluated
    e_loss_j: an.Stat
    reacq_s: an.Stat


@dataclass(frozen=True)
class AlgoAggregate:
    algorithm: str
    n: int
    eta_dyn: an.Stat
    hit_ratio: an.Stat
    hits: int
    n_evaluated: int
    plateaus: tuple[PlateauAggregate, ...]


def aggregate(algorithm: str, rows: list[DynRun], n_plateaus: int) -> AlgoAggregate:
    """Mean and spread over the repeats of one algorithm."""
    per = []
    for k in range(n_plateaus):
        pr = [r.plateaus[k] for r in rows]
        ok = [p for p in pr if p.status == "ok"]
        per.append(
            PlateauAggregate(
                algorithm=algorithm,
                index=k + 1,
                n=len(rows),
                ratio=an.stat([p.ratio for p in ok]),
                hits=sum(1 for p in ok if p.hit),
                n_ok=len(ok),
                e_loss_j=an.stat([p.e_loss_j for p in ok]),
                reacq_s=an.stat([p.reacq_s for p in ok]) if k > 0 else an.stat([]),
            )
        )
    return AlgoAggregate(
        algorithm=algorithm,
        n=len(rows),
        eta_dyn=an.stat([r.eta_dyn for r in rows]),
        hit_ratio=an.stat([r.hit_ratio for r in rows]),
        hits=sum(r.n_hits for r in rows),
        n_evaluated=sum(r.n_evaluated for r in rows),
        plateaus=tuple(per),
    )
