"""Synthetic session by passes for the report tests (no hardware data)."""

from __future__ import annotations

from dataclasses import replace

from mpp_sdk.reports import load_from_directory
from mpp_sdk.sessions import get_protocol, plan_session
from tests.dynamic_session import BENCH, _curve, _run

P_BASE = {"b90": 6.0, "b45": 4.0}  # P_mpp of the first sweep of each block [W]
DRIFT_PER_PASS = 0.01  # the reference sweep falls this much (fraction) at each pass


def build(protocol_id: str = "two-panel-pilot-passes"):
    """Return `(session, curves, runs)` of a finished passes session.

    The sweep P_mpp falls 1 % at each pass, so the drift of a pass is known.
    """
    session, _, _ = load_from_directory(BENCH)
    plan = plan_session(get_protocol(protocol_id), seed=3, lamp={"alpha_deg": 60})
    results, curves_out, runs_out = {}, {}, {}
    p_of: dict[str, float] = {}
    n_sweep: dict[str, int] = {}
    for item in plan.items:
        if item.kind != "sweep":
            continue
        k = n_sweep.get(item.block, 0)
        n_sweep[item.block] = k + 1
        p = P_BASE[item.block] * (1 - DRIFT_PER_PASS) ** k
        p_of[item.id] = p
        cid = f"curve_{item.id}"
        curves_out[cid] = _curve(p, item.id)
        results[item.id] = {"status": "done", "curve_id": cid}
    k = 0
    for item in plan.items:
        if item.kind != "run":
            continue
        k += 1
        ref = p_of[item.curve_ref]
        rid = f"run_{item.name}"
        run = _run(item, lambda t, ref=ref: ref, tau=1.0 + 0.1 * (k % 4), ripple=0.02, n=300)
        runs_out[rid] = replace(
            run,
            curve_ref=f"curve_{item.curve_ref}",
            settings={"initial_duty": item.initial_duty},
        )
        results[item.id] = {"status": "done", "run_id": rid}
    session = replace(session, plan=plan.to_dict(), results=results, protocol_id=protocol_id)
    return session, curves_out, runs_out
