"""Passes sessions in the report: time order, the pass of each run, and the
drift of the reference between the sweep before and the sweep after a pass.

The link comes from the session plan (`pass_no`, `curve_ref`, `curve_ref_after`
of each run item) and the `results` map (plan item id to record id). It needs
no field on `RunRecord` or `CurveRecord`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ..curves.record import CurveRecord
from ..runs.record import RunRecord
from ..sessions.positions import angle_text
from ..sessions.record import SessionRecord
from . import analysis as an
from .dynamic import _get, plan_items


@dataclass(frozen=True)
class PassRun:
    """Where one run sits in a passes session."""

    run_id: str
    pass_no: int
    block: str
    order: int  # position of the plan item, so it is the time order
    initial_duty: float | None
    before_id: str | None  # curve id of the sweep before the run
    after_id: str | None  # curve id of the sweep after its pass
    angle: int | None = None  # tilt of panel B
    # Where the run is between the two sweeps, 0 to 1, from the planned durations.
    position: float | None = None


@dataclass(frozen=True)
class Drift:
    """The reference of one pass, before and after, from the sweeps."""

    pass_no: int
    block: str
    p_before: float
    p_after: float
    voc_before: float
    voc_after: float
    isc_before: float
    isc_after: float

    @property
    def p_change(self) -> float:
        return (self.p_after - self.p_before) / self.p_before


def angle_of(block: str) -> int | None:
    """Angle of panel B for a block id such as `b90`, `dyn57`, `rec57` or `new57`, else None."""
    prefix = next((p for p in ("rec", "new", "dyn", "b") if block.startswith(p)), "")
    digits = block.removeprefix(prefix)
    return int(digits) if digits != block and digits.isdigit() else None


def is_recall(block: str) -> bool:
    return block.startswith("rec")


def is_new_levels(block: str) -> bool:
    return block.startswith("new")


def block_title(block: str, positions: list | None = None) -> str:
    angle = angle_of(block)
    return f"panel B at {angle_text(angle, positions)}" if angle is not None else block


def pass_runs(
    session: SessionRecord, curves: Mapping[str, CurveRecord], runs: Mapping[str, RunRecord]
) -> dict[str, PassRun]:
    """Pass information of the saved runs of a passes session, by run id.

    Empty for a session without passes, so the report stays as before.
    """
    items = plan_items(session)
    index = {item.id: k for k, item in enumerate(items)}
    out: dict[str, PassRun] = {}
    for order, item in enumerate(items):
        if item.kind != "run" or item.pass_no is None:
            continue
        res = session.results.get(item.id)
        if not isinstance(res, dict) or res.get("status") != "done":
            continue
        run_id = res.get("run_id")
        if not isinstance(run_id, str) or run_id not in runs:
            continue
        out[run_id] = PassRun(
            run_id,
            item.pass_no,
            item.block,
            order,
            item.initial_duty,
            _curve_id(session, curves, item.curve_ref),
            _curve_id(session, curves, item.curve_ref_after),
            item.b_angle if item.b_angle is not None else angle_of(item.block),
            _position(items, index, order),
        )
    return out


def _position(items: list, index: Mapping[str, int], k: int) -> float | None:
    """Time of the middle of run `k` between its two sweeps, as a fraction.

    It uses the planned durations, not the clock: an exported bundle keeps only
    the date of each record, and both must give the same numbers.
    """
    a, b = index.get(items[k].curve_ref), index.get(items[k].curve_ref_after)
    if a is None or b is None or not a < k < b:
        return None
    total = sum(i.est_seconds for i in items[a + 1 : b])
    if total <= 0:
        return None
    return (sum(i.est_seconds for i in items[a + 1 : k]) + items[k].est_seconds / 2) / total


def _curve_id(
    session: SessionRecord, curves: Mapping[str, CurveRecord], item_id: str | None
) -> str | None:
    res = session.results.get(item_id or "")
    if not isinstance(res, dict) or res.get("status") != "done":
        return None
    cid = res.get("curve_id")
    if not isinstance(cid, str):
        return None
    cid = cid.removesuffix(".json")
    return cid if cid in curves else None


def drifts(info: Mapping[str, PassRun], curves: Mapping[str, CurveRecord]) -> list[Drift]:
    """One row for each pass that has a usable sweep before and after."""
    seen: dict[tuple[str, int], PassRun] = {}
    for p in sorted(info.values(), key=lambda p: p.order):
        seen.setdefault((p.block, p.pass_no), p)
    out = []
    for p in seen.values():
        a = _facts(curves, p.before_id)
        b = _facts(curves, p.after_id)
        if a is None or b is None:
            continue
        out.append(Drift(p.pass_no, p.block, a.p_max, b.p_max, a.voc, b.voc, a.isc, b.isc))
    return out


def _facts(curves: Mapping[str, CurveRecord], cid: str | None) -> an.CurveFacts | None:
    curve = _get(curves, cid)
    facts = an.curve_facts(curve) if curve is not None else None
    if facts is None or facts.p_max <= 0 or facts.voc <= 0 or facts.isc <= 0:
        return None
    return facts


def treatment(run: RunRecord, p: PassRun, with_duty: set[str]) -> str:
    """Name of a treatment: the algorithm, plus the start duty if it has several."""
    if p.initial_duty is not None and run.algorithm in with_duty:
        return f"{run.algorithm} d0={p.initial_duty:g}"
    return run.algorithm


def algorithms_with_several_duties(
    info: Mapping[str, PassRun], runs: Mapping[str, RunRecord]
) -> set[str]:
    duties: dict[str, set[float | None]] = {}
    for rid, p in info.items():
        duties.setdefault(runs[rid].algorithm, set()).add(p.initial_duty)
    return {a for a, d in duties.items() if len(d) > 1}
