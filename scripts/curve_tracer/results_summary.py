"""Short results of a session for the screen: per angle of panel B and per algorithm.

All numbers come from the rows and summaries that the PDF report uses
(`mpp_sdk.reports.campaign`), so the screen and the report cannot disagree.
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping

from mpp_sdk.curves.record import CurveRecord
from mpp_sdk.reports import campaign as camp
from mpp_sdk.runs.record import RunRecord
from mpp_sdk.sessions.positions import position_name
from mpp_sdk.sessions.record import SessionRecord


def results_summary(
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
    runs: Mapping[str, RunRecord],
) -> dict:
    """Empty `angles` if the session has no runs by passes with a reference."""
    rows = camp.run_rows(session, curves, runs)
    angles = []
    for res in camp.analyse(session, curves, runs, rows):
        ok = [r for r in rows if r.info and r.info.block == res.block and r.status == "ok"]
        if not ok:
            continue
        algorithms = []
        for name in res.treatments:
            mine = [r for r in ok if r.treatment == name]
            eta = res.summaries[camp.PRIMARY, name]
            n = len(mine)
            never = n - res.settled[name]
            algorithms.append(
                {
                    "algorithm": name,
                    "n": n,
                    "efficiency_pct": eta.median,
                    "efficiency_q1_pct": eta.q1,
                    "efficiency_q3_pct": eta.q3,
                    # The report ranks a run that never settles as the slowest.
                    # If half or more never did, the median is not a real time.
                    "settling_s": res.summaries["settling_s", name].median
                    if 2 * never < n
                    else None,
                    "never_settled": never,
                    # Steady-state power: the efficiency times its own reference.
                    "power_w": statistics.median(r.metrics.eta_ss * r.metrics.p_mpp for r in mine),
                }
            )
        algorithms.sort(key=lambda a: a["efficiency_pct"], reverse=True)
        angles.append(
            {
                "angle": res.angle,
                "name": position_name(res.angle, session.positions),
                "title": res.title,
                "reference_w": statistics.median(r.metrics.p_mpp for r in ok),
                "algorithms": algorithms,
            }
        )
    return {"angles": angles}
