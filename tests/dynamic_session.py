"""Synthetic dynamic session for the report tests (no hardware data)."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from mpp_sdk.curves.record import CurveRecord, PanelSetup
from mpp_sdk.reports import load_from_directory
from mpp_sdk.runs.record import RunRecord, RunSample
from mpp_sdk.sessions import get_protocol, plan_session

BENCH = Path(__file__).resolve().parent.parent / "data" / "bench" / "two_panels_50R_20261017"
WHEN = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
LEVEL_P = {"l100": 6.0, "l060": 3.6, "l030": 1.8}  # P_mpp of each lamp level [W]


def _curve(p_mpp: float, label: str) -> CurveRecord:
    voc, v_mpp = 22.0, 17.5
    i_mpp = p_mpp / v_mpp
    pts = []
    for k in range(41):
        v = voc * k / 40
        i = i_mpp * 1.12 * (1 - math.exp((v - voc) / 2.2)) / (1 - math.exp((v_mpp - voc) / 2.2))
        pts.append((round(v, 3), round(max(i, 0.0), 4)))
    scale = p_mpp / max(v * i for v, i in pts)
    pts = [(v, round(i * scale, 4)) for v, i in pts]
    return CurveRecord(
        captured_at=WHEN,
        label=label,
        measurement="sweep",
        panels=(PanelSetup("B", 90.0),),
        points=tuple(pts),
        source="hardware",
    )


def _run(item, ref_of, *, tau: float, ripple: float, n: int = 800, upto: float | None = None):
    dt = 0.1
    samples = []
    p_prev = 0.5 * ref_of(0.0)
    for k in range(n):
        t = k * dt
        if upto is not None and t > upto:
            break
        ref = ref_of(t)
        p_prev += (ref * 0.98 - p_prev) * (dt / tau)
        p = p_prev * (1 + ripple * math.sin(k * 0.7))
        v = 17.5
        samples.append(RunSample(t=t, voltage=v, current=p / v, duty=0.5))
    return RunRecord(
        captured_at=WHEN,
        label=item.name,
        algorithm=item.algorithm,
        samples=tuple(samples),
        curve_ref=None,
        source="hardware",
        aborted=upto is not None,
    )


def build(*, drift: bool = False, drop_after: bool = False, short_run: bool = False):
    """Return `(session, curves, runs)` of a finished dynamic block plus the bench data."""
    session, curves, runs = load_from_directory(BENCH)
    plan = plan_session(get_protocol("two-panel-dynamic"), seed=1, lamp={"alpha_deg": 60})
    results, curves_out, runs_out = {}, {}, {}
    prof = next(i for i in plan.items if i.kind == "run").lamp_profile
    starts = [p["start_s"] for p in prof]
    taus = {"P&O": 1.2, "InCond": 1.0, "Fuzzy": 2.0, "Scan&Track": 3.0, "PSO": 2.5}
    for item in plan.items:
        if item.kind == "sweep":
            tag = item.id.rsplit("-", 1)[1]
            when = "after" if "-after-" in item.id else "before"
            p = LEVEL_P[tag] * (1.0 + (0.12 if drift and when == "after" else 0.0))
            if drop_after and when == "after":
                continue
            cid = f"curve_{item.id}"
            curves_out[cid] = _curve(p, item.id)
            results[item.id] = {"status": "done", "curve_id": cid}
    n_run = 0
    for item in plan.items:
        if item.kind != "run":
            continue
        n_run += 1
        levels = [LEVEL_P[p["curve_ref"].rsplit("-", 1)[1]] for p in prof]

        def ref_of(t, levels=levels):
            k = max(i for i, s in enumerate(starts) if t >= s)
            return levels[k]

        upto = 45.0 if short_run and n_run == 2 else None
        rid = f"run_{item.name}"
        runs_out[rid] = _run(
            item, ref_of, tau=taus[item.algorithm] * (1 + 0.1 * (n_run % 3)), ripple=0.02, upto=upto
        )
        results[item.id] = {"status": "done", "run_id": rid}
    session = replace(
        session, plan=plan.to_dict(), results=results, protocol_id="two-panel-dynamic"
    )
    return session, {**curves, **curves_out}, {**runs, **runs_out}
