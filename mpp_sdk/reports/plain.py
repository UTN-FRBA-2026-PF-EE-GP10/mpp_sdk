"""The result of a session in plain words, for a reader who was not at the bench.

One `summarise` call feeds the web page, the first page of the PDF and the
README of an exported bundle, so the three cannot disagree. The result is plain
JSON data: one scenario for each angle of panel B, and one for the dynamic lamp.

Rules, each in one line:

- Best power (100 %): the best point of the reference curve, at the time of the run.
- Time to 95 %: the first moment from which the power stays at 95 % or more for 2 s.
  Dips shorter than 0.25 s are ignored. A run that stays on a lower peak has no time.
- Power kept: the mean of the last 30 % of the run.
- Dropout: for 0.3 s or longer the panels give less than half of the current that the
  reference curve has at the same voltage. An algorithm can only move along the
  curve, so this is the light or the wiring, and the run is left out.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Mapping, Sequence

import numpy as np

from .. import metrics
from .. import nonparametric as npt
from ..curves.record import CurveRecord
from ..runs.record import RunRecord
from ..sessions.positions import angle_text, position_name
from ..sessions.record import SessionRecord
from . import analysis as an
from . import campaign as camp
from . import dynamic as dyn
from . import passes as ps

bench_fault = an.bench_fault
step_fault = an.step_fault

HOLD_S = 2.0
TARGET = 1.0 - an.SETTLING_BAND

# After a lamp step the light needs time to reach the level of the new curve.
_LAMP_LAG_S = 3.0

TIE_TIME_S = 1.0
TIE_PCT = 1.0
TIE_RUN = 5.0
"""Largest difference of medians (points or seconds) at which one good run can make a tie."""
MIN_RUNS = 3
"""With fewer counted runs for a method, the text says so and marks no winner."""

_PEAK_NEAR = 0.10  # of Voc: distance from a peak that still counts as "on it"
_CHART_POINTS = 200

_KEPT_TEXT = "Power kept: the mean of the last 30 % of the run"

HOW_TO_READ = (
    "100 % is the best power the panels could give: the best point of the reference curve. "
    "The curve is measured before and after each group of runs, and the value is taken between "
    "the two at the time of the run.",
    "More than 100 % does not mean a better method. The light was a little brighter in the run "
    "than when the curve was measured.",
    "Time to 95 %: from the start until the power stays at 95 % of the best power, or more, "
    "for 2 s. Dips shorter than 0.25 s are ignored. A scan that only passes over the peak does "
    "not count. A run that stays on a lower peak has no time, even if that peak gives 95 % "
    "or more.",
    _KEPT_TEXT + ".",
    "Energy harvested: the energy of the whole run, start included, against a perfect tracker. "
    "A longer run hides a slow start, so compare only runs of the same length.",
    "When the light changes, the time to be back at 95 % includes the time that the lamp itself "
    "needs to change. That part is the same for all methods.",
    "Each number is the median of the counted runs, with the lowest and the highest run.",
    "Methods are too close to tell apart if their medians differ by less than 1 point (power, "
    "energy) or 1 s (time). They also tie if the best run of one method reaches the median of the "
    "leader and the medians differ by less than 5 points or 5 s. This second rule does not apply "
    "to a method with runs from different start duties.",
    "A run is left out if it was stopped early, had no light, or had a dropout: for 0.3 s or "
    "longer the panels gave less than half of the current that the curve has at that voltage. "
    "No algorithm can cause that.",
)


# ---- one run ---------------------------------------------------------------


def curve_peaks(curve: CurveRecord) -> list[tuple[float, float]]:
    """`(voltage, power)` of each peak of a sweep, by voltage."""
    pts = an.sorted_points(curve)
    pts = pts[np.all(np.isfinite(pts), axis=1)]
    power = pts[:, 0] * pts[:, 1]
    return [(float(pts[k, 0]), float(power[k])) for k in an.local_maxima(power, pts[:, 0])]


def _arrays(run: RunRecord) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    t = np.array([s.t for s in run.samples], dtype=float)
    v = np.array([s.voltage for s in run.samples], dtype=float)
    i = np.array([s.current for s in run.samples], dtype=float)
    return t, v, i


def grade(run: RunRecord, curve: CurveRecord, p_ref: float) -> dict:
    """How one static run ended, and its three numbers.

    `outcome` is "reached", "local peak", "lost" (reached, then left) or "never".
    Only "reached" has a time.
    """
    t, v, i = _arrays(run)
    p = v * i
    n = an.tail_length(p.size)
    kept = float(p[-n:].mean()) / p_ref
    time_s = metrics.time_to_hold(p, t, TARGET * p_ref, HOLD_S)
    peaks = curve_peaks(curve)
    peak_v = None
    if len(peaks) > 1:
        tail_v = float(np.median(v[-n:]))
        top_v, top = max(peaks, key=lambda x: x[1])
        near_v, near_p = min(peaks, key=lambda x: abs(x[0] - tail_v))
        # `kept` is relative to the best peak, so compare with this peak's share of it.
        share = near_p / top
        reach = _PEAK_NEAR * float(an.sorted_points(curve)[-1, 0])
        near = abs(near_v - tail_v) <= reach
        # A lower peak can give 95 % or more. Then only a separate hill that is clearly
        # lower counts, so ripple or a split top is never taken for it.
        lower = kept < TARGET or (share < 1.0 - TIE_PCT / 100 and abs(near_v - top_v) > reach)
        if near and lower and share < 1.0 and kept >= 0.8 * share:
            peak_v = near_v
    if peak_v is not None:
        outcome = "local peak"
    elif time_s is None:
        outcome = "never"
    elif kept < 0.9:
        outcome = "lost"
    else:
        outcome = "reached"
    return {
        "outcome": outcome,
        "time_s": time_s if outcome == "reached" else None,
        "kept_pct": 100 * kept,
        "energy_pct": 100 * metrics.staircase_energy_efficiency(p, t, [0.0], [p_ref]),
        "peak_v": peak_v,
        "window_s": float(t[-1] - t[-n]),
        "length_s": float(t[-1]),
    }


# ---- several runs ----------------------------------------------------------


def _spread(values: Sequence[float]) -> dict | None:
    if not values:
        return None
    return {
        "median": statistics.median(values),
        "min": min(values),
        "max": max(values),
        "n": len(values),
    }


def _time_spread(times: Sequence[float | None]) -> dict | None:
    """Spread of the times. A run without a time counts as slower than all others.

    `median` is None if half of the runs or more have no time.
    """
    got = [x for x in times if x is not None]
    if not got:
        return None
    mid = statistics.median([math.inf if x is None else x for x in times])
    return {
        "median": mid if math.isfinite(mid) else None,
        "min": min(got),
        "max": max(got),
        "n": len(got),
    }


def _names(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _best(rows: list[dict], key: str, *, high: bool, margin: float) -> list[str]:
    """The best algorithms by median. More than one name means too close to tell.

    Another algorithm ties if its median is within `margin`, or if its best run
    is as good as the median of the leader and its median is within `TIE_RUN`, so
    that one lucky run cannot tie. The second rule does not apply to runs with
    different start duties: there the best run is only the luckiest start.
    """
    have = [r for r in rows if r[key] and r[key]["median"] is not None]
    if not have:
        return []
    sign = 1 if high else -1
    top = max(sign * r[key]["median"] for r in have)
    return [
        r["algorithm"]
        for r in have
        if top - sign * r[key]["median"] < margin
        or (
            not r.get("by_duty")
            and top - sign * r[key]["median"] < TIE_RUN
            and sign * r[key]["max" if high else "min"] >= top
        )
    ]


def _range(names: list[str], rows: list[dict], key: str, digits: int, unit: str) -> str:
    mids = [r[key]["median"] for r in rows if r["algorithm"] in names]
    low, high = f"{min(mids):.{digits}f}", f"{max(mids):.{digits}f}"
    return f"{low} {unit}" if low == high else f"{low} to {high} {unit}"


def _duty_sentence(rows: list[dict]) -> str | None:
    """Which start duties are quick and which are slow, over the methods that depend on it."""
    have = [r for r in rows if r["by_duty"] and any(d["time_s"] for d in r["by_duty"])]
    if not have:
        return None
    parts = []
    for duty in sorted({d["duty"] for r in have for d in r["by_duty"]}):
        same = [d for r in have for d in r["by_duty"] if d["duty"] == duty]
        mids = [d["time_s"]["median"] for d in same if d["time_s"]]
        mids = [m for m in mids if m is not None]
        if mids:
            low, high = f"{min(mids):.1f}", f"{max(mids):.1f}"
            parts.append(f"{duty:.2f} needs {low if low == high else f'{low} to {high}'} s")
    if not parts:
        return None
    names = _names([r["algorithm"] for r in have])
    subject = f"The time of {names} depends" if len(have) == 1 else f"The times of {names} depend"
    return f"{subject} on the start duty: {', '.join(parts)}."


def _static_headline(rows: list[dict]) -> str:
    if len(rows) == 1:
        return f"Only {rows[0]['algorithm']} has results, so there is nothing to compare."
    fast = _best(rows, "time_s", high=False, margin=TIE_TIME_S)
    strong = _best(rows, "kept_pct", high=True, margin=TIE_PCT)
    few = min(r["counted"] for r in rows) < MIN_RUNS
    for r in rows:
        r["fastest"] = not few and r["algorithm"] in fast and len(fast) < len(rows)
        r["strongest"] = not few and r["algorithm"] in strong and len(strong) < len(rows)
    parts = []
    if not fast:
        parts.append("No method reached 95 % of the best power in most of its runs.")
    elif len(fast) == len(rows):
        parts.append(
            f"All methods reach 95 % of the best power in about the same time "
            f"({_range(fast, rows, 'time_s', 1, 's')})."
        )
    else:
        verb = "is" if len(fast) == 1 else "are"
        text = (
            f"{_names(fast)} {verb} the fastest to 95 % of the best power "
            f"({_range(fast, rows, 'time_s', 1, 's')}"
        )
        rest = [r["algorithm"] for r in rows if r["algorithm"] not in fast]
        timed = [r for r in rows if r["algorithm"] in rest and r["time_s"]]
        timed = [r["algorithm"] for r in timed if r["time_s"]["median"] is not None]
        if timed:
            text += f"; {_names(timed)}: {_range(timed, rows, 'time_s', 1, 's')}"
        parts.append(text + ").")
    duty = _duty_sentence(rows)
    if duty:
        parts.append(duty)
    if len(strong) == len(rows):
        parts.append(
            "In the steady state, all methods keep about the same power "
            f"({_range(strong, rows, 'kept_pct', 1, '%')} of the best)."
        )
    else:
        verb = "keeps" if len(strong) == 1 else "keep"
        rest = [r["algorithm"] for r in rows if r["algorithm"] not in strong]
        parts.append(
            f"{_names(strong)} {verb} the most power afterwards "
            f"({_range(strong, rows, 'kept_pct', 1, '%')} of the best; "
            f"{_names(rest)}: {_range(rest, rows, 'kept_pct', 1, '%')})."
        )
    stuck = [r for r in rows if 2 * r["outcomes"].get("local peak", 0) >= r["counted"]]
    if stuck:
        parts.append(f"{_names([r['algorithm'] for r in stuck])} often stopped on a lower peak.")
    if few:
        parts.append("Few runs: read this as a first indication.")
    return " ".join(parts)


def _outcome_text(graded: list[dict]) -> str:
    """How the runs ended, for the runs that did not reach the target."""
    n = len(graded)
    parts = []
    local = [g for g in graded if g["outcome"] == "local peak"]
    if local:
        volts = statistics.median(g["peak_v"] for g in local)
        parts.append(f"stuck on a local peak near {volts:.0f} V in {len(local)} of {n} runs")
    for outcome, text in (
        ("never", "never held 95 % in"),
        ("lost", "reached 95 % and then lost it in"),
    ):
        some = [g for g in graded if g["outcome"] == outcome]
        if some:
            kept = statistics.median(g["kept_pct"] for g in some)
            parts.append(f"{text} {len(some)} of {n} runs (kept {kept:.0f} %)")
    return "; ".join(parts)


def _trace(t: np.ndarray, y: np.ndarray) -> list[list[float]]:
    """At most `_CHART_POINTS` points. A mean over each slice would hide the dips."""
    pick = np.unique(np.linspace(0, t.size - 1, min(t.size, _CHART_POINTS)).round().astype(int))
    return [[round(float(t[k]), 2), round(float(y[k]), 1)] for k in pick]


def _median_run(members: list[dict]) -> dict:
    """The run in the middle by energy harvested (the lower one of two)."""
    ordered = sorted(members, key=lambda m: m["energy_pct"])
    return ordered[(len(ordered) - 1) // 2]


def _planned_run(
    item, session: SessionRecord, runs: Mapping[str, RunRecord], taken: set[str]
) -> tuple[str | None, str]:
    """Record id and plan status of a planned run. An aborted run has no id in the plan."""
    res = session.results.get(item.id)
    res = res if isinstance(res, dict) else {}
    rid = res.get("run_id")
    rid = rid.removesuffix(".json") if isinstance(rid, str) else None
    if rid is None:
        rid = dyn._orphan_run_id(item, runs, taken)
        if rid:
            taken.add(rid)
    return rid if rid in runs else None, str(res.get("status", "todo"))


def _duty_rows(graded: list[dict]) -> list[dict]:
    """Time by start duty, if the runs of an algorithm began at different duties."""
    duties = sorted({g["duty"] for g in graded if g["duty"] is not None})
    if len(duties) < 2:
        return []
    out = []
    for d in duties:
        mine = [g for g in graded if g["duty"] == d]
        out.append(
            {
                "duty": d,
                "counted": len(mine),
                "reached": sum(g["outcome"] == "reached" for g in mine),
                "time_s": _time_spread([g["time_s"] for g in mine]),
                "outcome_text": _outcome_text(mine),
            }
        )
    return out


def _static(
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
    runs: Mapping[str, RunRecord],
    block: str,
    items: list,
    rows: Mapping[str, camp.RunRow],
    taken: set[str],
) -> dict:
    graded: dict[str, list[dict]] = {}
    left_out, warnings, refs, peaks = [], [], [], []
    known = []  # reference power of every run, also of those left out
    waiting = 0
    one_sided = 0
    for item in items:
        rid, status = _planned_run(item, session, runs, taken)
        if rid is None:
            if status in ("failed", "skipped"):
                left_out.append(_left(item, f"the run {status}, nothing was recorded"))
            else:
                waiting += 1
            continue
        run, row = runs[rid], rows.get(rid)
        if row is not None and row.ref is not None:
            known.append(row.ref.p_mpp)
        if run.aborted:
            end = run.samples[-1].t if run.samples else 0.0
            left_out.append(
                _left(item, f"stopped early, after {end:.0f} of {item.duration_s or 0:.0f} s")
            )
            continue
        if row is None or row.ref is None:
            left_out.append(_left(item, "no reference curve to compare with"))
            continue
        if row.status != "ok" or len(run.samples) < 2:
            fault = row.status.startswith(an.FAULT_PREFIXES)
            left_out.append(_left(item, row.status if fault else f"cannot be used: {row.status}"))
            continue
        ids = (an.resolve_reference(run, curves), row.info and row.info.before_id)
        curve = next((curves[c] for c in ids if c in curves), None)
        curve = curve or curves[row.info.after_id]
        t, v, i = _arrays(run)
        if not np.all(np.diff(t) > 0):
            left_out.append(_left(item, "cannot be used: the clock of the record is not valid"))
            continue
        g = grade(run, curve, row.ref.p_mpp)
        g.update(
            pass_no=item.pass_no,
            duty=item.initial_duty,
            trace=(t, 100 * v * i / row.ref.p_mpp),
        )
        graded.setdefault(run.algorithm, []).append(g)
        refs.append(row.ref)
        peaks.append(len(curve_peaks(curve)))
        one_sided += row.ref.basis != "interpolated"
    angle = items[0].b_angle if items[0].b_angle is not None else ps.angle_of(block)
    title = f"Panel B at {angle_text(angle, session.positions)}" if angle is not None else block
    head = {
        "kind": "static",
        "angle": angle,
        "name": position_name(angle, session.positions),
        "title": title,
    }
    if not graded:
        reference = statistics.median(known) if known else None
        return _empty(head, left_out, waiting, reference, "Power [% of the best power]")
    out = []
    for name, members in graded.items():
        reached = [m for m in members if m["outcome"] == "reached"]
        outcomes = {k: 0 for k in ("reached", "local peak", "lost", "never")}
        for m in members:
            outcomes[m["outcome"]] += 1
        out.append(
            {
                "algorithm": name,
                "counted": len(members),
                "left_out": sum(x["algorithm"] == name for x in left_out),
                "reached": len(reached),
                "outcomes": outcomes,
                "outcome_text": _outcome_text(members),
                "time_s": _time_spread([m["time_s"] for m in members]),
                "kept_pct": _spread([m["kept_pct"] for m in members]),
                "energy_pct": _spread([m["energy_pct"] for m in members]),
                "by_duty": _duty_rows(members),
                "fastest": False,
                "strongest": False,
            }
        )
        late = _late_runs(members)
        warnings += [_late_text(name, m, usual) for m, usual in late]
        soiled = [
            m
            for m in reached
            if m["time_s"] > m["length_s"] - m["window_s"] and all(m is not x for x, _ in late)
        ]
        if soiled:
            warnings.append(
                f"{name}: {len(soiled)} of {len(members)} runs reached 95 % only inside the last "
                "30 % of the run, so its power kept still includes the start."
            )
    out.sort(key=lambda r: r["energy_pct"]["median"], reverse=True)
    drift = [abs(r.p_after - r.p_before) / r.p_before for r in refs if r.p_before and r.p_after]
    if drift and max(drift) >= 0.02:
        warnings.append(
            f"The light changed by up to {100 * max(drift):.1f} % between the two curves around a "
            "group of runs. Do not trust smaller differences between single runs."
        )
    if one_sided:
        warnings.append(
            f"{one_sided} runs are compared with one curve only, because the other curve "
            "is missing."
        )
    return {
        **head,
        "headline": _static_headline(out),
        "peaks": max(peaks),
        "reference_w": statistics.median(r.p_mpp for r in refs),
        "run_s": statistics.median(m["length_s"] for ms in graded.values() for m in ms),
        "algorithms": out,
        "left_out": left_out,
        "not_measured": waiting,
        "warnings": warnings,
        "chart": {
            "y_label": "Power [% of the best power]",
            "series": [
                {"algorithm": r["algorithm"], "points": _trace(*mid["trace"])}
                for r in out
                for mid in [_median_run(graded[r["algorithm"]])]
            ],
            "target": [
                [0.0, 100 * TARGET],
                [round(max(m["length_s"] for ms in graded.values() for m in ms), 2), 100 * TARGET],
            ],
        },
    }


def _empty(
    head: dict, left_out: list[dict], waiting: int, reference_w: float | None, y_label: str
) -> dict:
    """A block without one usable run. It is shown, so that it does not get lost."""
    return {
        **head,
        "headline": "No run can be used." if left_out else "Not measured.",
        "peaks": None,
        "reference_w": reference_w,
        "run_s": None,
        "algorithms": [],
        "left_out": left_out,
        "not_measured": waiting,
        "warnings": [],
        "chart": {"y_label": y_label, "series": [], "target": []},
    }


def _left(item, reason: str) -> dict:
    return {
        "algorithm": item.algorithm or "?",
        "pass_no": item.pass_no,
        "run": item.name,
        "reason": reason,
    }


def _late_runs(members: list[dict]) -> list[tuple[dict, float]]:
    """Runs much slower than the others of the same start duty, with the usual time."""
    out = []
    for m in members:
        same = [
            x["time_s"]
            for x in members
            if x is not m and x["duty"] == m["duty"] and x["time_s"] is not None
        ]
        if m["time_s"] is None or len(same) < 2:
            continue
        usual = statistics.median(same)
        if m["time_s"] > 3 * usual and m["time_s"] > usual + 5:
            out.append((m, usual))
    return out


def _late_text(name: str, m: dict, usual: float) -> str:
    return (
        f"{name}, pass {m['pass_no']}: held 95 % only from {m['time_s']:.0f} s (usually "
        f"{usual:.1f} s). It kept {m['kept_pct']:.1f} %, so its power was close to the 95 % line. "
        "The run is counted."
    )


# ---- dynamic lamp ----------------------------------------------------------


def _level(power: float | None, alpha: float | None) -> str:
    if power is not None:
        return f"{100 * power:.0f} %"
    return f"{alpha:g} degrees" if alpha is not None else "?"


def _dynamic_fault(
    run: RunRecord, group: dyn.DynGroup, session: SessionRecord, curves: Mapping[str, CurveRecord]
) -> str | None:
    t, v, i = _arrays(run)
    before = None
    for pl, cal in zip(dyn.run_plateaus(run, group.plateaus), group.calibration, strict=True):
        res = session.results.get(pl.curve_ref or "")
        curve = dyn._get(curves, res.get("curve_id")) if isinstance(res, dict) else None
        settled = pl.start_s + min(_LAMP_LAG_S, pl.duration_s / 2)
        around = [c for c in (before, curve) if c is not None]
        before = curve
        early = (t >= pl.start_s) & (t < settled)
        if around and early.sum() >= 2:
            fault = step_fault(t[early], v[early], i[early], around)
            if fault:
                return f"light level {pl.index}: {fault}"
        here = (t >= settled) & (t < pl.end_s)
        if curve is None or cal.p_ref is None or here.sum() < 2:
            continue
        fault = bench_fault(t[here], v[here], i[here], curve, cal.p_ref)
        if fault:
            return f"light level {pl.index}: {fault}"
    return None


RECALL_NOTE = (
    "Recall test: the light repeats on purpose, which favours trackers that remember. "
    "The duty floor is 0.05. Do not compare these numbers with the other blocks. "
    "Each light lasts 5 s, so a recovery slower than about 3 s shows as never. "
    "Only the lower light is compared: first visit is the first time a run sees it, "
    "return visits pool all later times."
)

NEW_LEVELS_NOTE = (
    "New levels test: no light level comes back. A tracker can still accept a peak "
    "remembered from another light. The duty floor "
    "is 0.05. Do not compare these numbers with the other blocks. Each light lasts 5 s, "
    "so a recovery slower than about 3 s shows as never."
)

PAIR_FIRST = "AEE no memory"


def _paired_sentences(good: Mapping[str, list[dict]], planned: Iterable[str]) -> str:
    """One arm against the others, energy over the run, paired by round. The planned
    test stands alone; the others share a Holm correction. A round counts only if
    every planned arm has a valid run in it.

    The planned test is AEE against its no memory copy, or AEE v2 against AEE."""
    new, first = ("AEE v2", "AEE") if "AEE v2" in planned else ("AEE", PAIR_FIRST)
    complete = set.intersection(*({m["round"] for m in good.get(n, [])} for n in planned))
    base = {m["round"]: m["energy_pct"] for m in good.get(new, []) if m["round"] in complete}
    tests = []
    for name in [first, *(n for n in good if n not in (new, first))]:
        diff = [
            base[m["round"]] - m["energy_pct"] for m in good.get(name, []) if m["round"] in base
        ]
        if diff:
            w = npt.wilcoxon_signed_rank(diff, decimals=3, method="exact")
            tests.append((name, statistics.median(diff), w.p_value, len(diff)))
    others = [t for t in tests if t[0] != first]
    adjusted = dict(
        zip((t[0] for t in others), npt.holm([t[2] for t in others]).adjusted, strict=True)
        if others
        else ()
    )
    out = []
    for name, median, p, n in tests:
        kind = "main test" if name == first else "secondary, Holm"
        out.append(
            f"{new} minus {name}: median {median:+.1f} points of energy over {n} paired rounds, "
            f"exact Wilcoxon p = {adjusted.get(name, p):.3f} ({kind})."
        )
    return " ".join(out)


def _visits(steps: list[dict]) -> list[tuple[dict, list[int]]]:
    """The columns of a recall table: first visit and returns of each light level that
    does not start the run. The first visit of the start level is the run start."""
    seen: dict[str, list[int]] = {}
    for k, s in enumerate(steps):
        if s["light"] != steps[0]["light"]:
            seen.setdefault(s["light"], []).append(k)
    firsts = [({**steps[ks[0]], "change": "first visit"}, ks[:1]) for ks in seen.values()]
    returns = [({**steps[ks[1]], "change": "return visits"}, ks[1:]) for ks in seen.values()]
    return firsts + returns


def _dynamic(
    group: dyn.DynGroup, session: SessionRecord, curves: Mapping[str, CurveRecord]
) -> dict:
    refs = [c.p_ref for c in group.calibration]
    items = {i.id: i for i in dyn.plan_items(session)}
    left_out, waiting = [], 0
    good: dict[str, list[dict]] = {}
    for e in group.entries:
        item = items[e.item_id]
        if e.result is None:
            if e.reason == "not run":
                waiting += 1
            else:
                left_out.append(_left(item, e.reason or "cannot be used"))
            continue
        run = group.run_records[e.run_id]
        if e.result.aborted:
            left_out.append(_left(item, f"stopped early, after {run.samples[-1].t:.0f} s"))
            continue
        if e.result.eta_dyn is None:
            left_out.append(_left(item, e.result.eta_note or "cannot be used"))
            continue
        fault = _dynamic_fault(run, group, session, curves)
        if fault:
            left_out.append(_left(item, fault))
            continue
        t, v, i = _arrays(run)
        levels = []
        plateaus = dyn.run_plateaus(run, group.plateaus)
        for pl, res in zip(plateaus, e.result.plateaus, strict=True):
            if res.status != "ok":
                levels.append(None)
                continue
            # Up to the next step only: the next level has another best power.
            here = (t >= pl.start_s) & ((t < pl.end_s) | (pl is plateaus[-1]))
            back = metrics.recovery_time(
                (v * i)[here], t[here], pl.start_s, TARGET * res.p_ref, HOLD_S
            )
            levels.append({"recovery_s": back, "kept_pct": 100 * res.ratio})
        good.setdefault(run.algorithm, []).append(
            {
                "energy_pct": 100 * e.result.eta_dyn,
                "levels": levels,
                "t": t,
                "p": v * i,
                "round": item.name.rsplit("-r", 1)[-1],
            }
        )
    steps = []
    for k, pl in enumerate(group.plateaus):
        before = refs[k - 1] if k else None
        change = "start"
        if before is not None and refs[k] is not None:
            change = "more light" if refs[k] > before else "less light"
        steps.append(
            {
                "index": pl.index,
                "light": _level(pl.power, pl.alpha_deg),
                "change": change,
                "start_s": pl.start_s,
                "reference_w": refs[k],
            }
        )
    angle = ps.angle_of(group.block)
    where = "" if angle is None else f", panel B at {angle_text(angle, session.positions)}"
    recall = ps.is_recall(group.block)
    if recall:
        light = f"{' and '.join(dict.fromkeys(s['light'] for s in steps))} in turn, "
        light += f"{group.plateaus[0].duration_s:g} s each"
        columns = _visits(steps)
    else:
        light = ", ".join(s["light"] for s in steps)
        columns = [(s, [k]) for k, s in enumerate(steps)]
    steps = [s for s, _ in columns]
    new_levels = ps.is_new_levels(group.block)
    title = "Recall test" if recall else "New levels test" if new_levels else "Changing light"
    head = {
        "kind": "dynamic",
        "angle": angle,
        "name": None,
        "title": f"{title}{where}: lamp at {light}",
    }
    known = [r for r in refs if r is not None]
    if not good:
        y_label = "Power [% of the best power in full light]"
        reference = max(known) if known else None
        return {**_empty(head, left_out, waiting, reference, y_label), "steps": steps}
    rows = []
    for name, members in good.items():
        levels = []
        for _, ks in columns:
            have = [m["levels"][k] for m in members for k in ks if m["levels"][k] is not None]
            levels.append(
                {
                    "recovery_s": _time_spread([x["recovery_s"] for x in have]),
                    "recovered": sum(x["recovery_s"] is not None for x in have),
                    "counted": len(have),
                    "kept_pct": _spread([x["kept_pct"] for x in have]),
                }
            )
        rows.append(
            {
                "algorithm": name,
                "counted": len(members),
                "left_out": sum(x["algorithm"] == name for x in left_out),
                "energy_pct": _spread([m["energy_pct"] for m in members]),
                "levels": levels,
                "strongest": False,
            }
        )
    rows.sort(key=lambda r: r["energy_pct"]["median"], reverse=True)
    top = max(known)
    end = max(float(m["t"][-1]) for ms in good.values() for m in ms)
    target = []
    for pl, ref in zip(group.plateaus, refs, strict=True):
        if ref is not None:
            level = round(100 * TARGET * ref / top, 1)
            target += [[pl.start_s, level], [min(pl.end_s, end), level]]
    warnings = [
        f"The curves before and after differ by {100 * abs(c.spread):.0f} % at light level "
        f"{c.index}, so its best power is uncertain."
        for c in group.calibration
        if c.differs
    ]
    if recall:
        warnings.insert(0, RECALL_NOTE)
    if new_levels:
        warnings.insert(0, NEW_LEVELS_NOTE)
    headline = _dynamic_headline(rows, steps)
    if (recall or new_levels) and (
        paired := _paired_sentences(good, {items[e.item_id].algorithm for e in group.entries})
    ):
        headline = f"{paired} {headline}"
    return {
        **head,
        "headline": headline,
        "peaks": None,
        "reference_w": top,
        "run_s": end,
        "steps": steps,
        "algorithms": rows,
        "left_out": left_out,
        "not_measured": waiting,
        "warnings": warnings,
        "chart": {
            "y_label": "Power [% of the best power in full light]",
            "series": [
                {
                    "algorithm": r["algorithm"],
                    "points": _trace(mid["t"], 100 * mid["p"] / top),
                }
                for r in rows
                for mid in [_median_run(good[r["algorithm"]])]
            ],
            "target": target,
        },
    }


def _recall_headline(rows: list[dict], light: str, step: int) -> str:
    for r in rows:
        r["strongest"] = False
    every = [r["algorithm"] for r in rows]
    back = ", ".join(
        f"{r['algorithm']} {r['levels'][step]['recovered']} of {r['levels'][step]['counted']}"
        for r in rows
    )
    energy = _range(every, rows, "energy_pct", 1, "%")
    return (
        f"With a light that repeats, the median energy was {energy} "
        "of a perfect tracker. The medians alone do not compare the methods. "
        f"Return visits to {light} that got back to 95 %: {back}. "
        "These counts depend on the assumed lamp timing."
    )


def _dynamic_headline(rows: list[dict], steps: list[dict]) -> str:
    if len(rows) == 1:
        return f"Only {rows[0]['algorithm']} has results, so there is nothing to compare."
    # A recall test is decided by its paired tests: no ranking of medians here.
    back_to = next((k for k, s in enumerate(steps) if s["change"] == "return visits"), None)
    if back_to is not None:
        return _recall_headline(rows, steps[back_to]["light"], back_to)
    best = _best(rows, "energy_pct", high=True, margin=TIE_PCT)
    few = min(r["counted"] for r in rows) < MIN_RUNS
    for r in rows:
        r["strongest"] = not few and r["algorithm"] in best and len(best) < len(rows)
    if len(best) == len(rows):
        text = (
            "When the light changes, all methods harvest about the same energy "
            f"({_range(best, rows, 'energy_pct', 1, '%')} of a perfect tracker)."
        )
    else:
        verb = "harvests" if len(best) == 1 else "harvest"
        rest = [r["algorithm"] for r in rows if r["algorithm"] not in best]
        text = (
            f"When the light changes, {_names(best)} {verb} the most energy "
            f"({_range(best, rows, 'energy_pct', 1, '%')} of a perfect tracker; "
            f"{_names(rest)}: {_range(rest, rows, 'energy_pct', 1, '%')})."
        )
    up = next((k for k, s in enumerate(steps) if s["change"] == "more light"), None)
    after = "After the step to more light"
    if up is not None:
        back = [{"algorithm": r["algorithm"], "t": r["levels"][up]["recovery_s"]} for r in rows]
        fast = _best(back, "t", high=False, margin=TIE_TIME_S)
        if fast and len(fast) < len(rows):
            verb = "is" if len(fast) == 1 else "are"
            text += (
                f" {after}, {_names(fast)} {verb} back at 95 % first "
                f"({_range(fast, back, 't', 1, 's')})."
            )
        elif fast:
            text += (
                f" {after}, all are back at 95 % in about the same time "
                f"({_range(fast, back, 't', 1, 's')})."
            )
        else:
            text += f" {after}, no method got back to 95 % in most runs."
    if few:
        text += " Few runs: read this as a first indication."
    return text


# ---- the session -----------------------------------------------------------


def summarise(
    session: SessionRecord,
    curves: Mapping[str, CurveRecord],
    runs: Mapping[str, RunRecord],
) -> dict:
    """`{"scenarios": [...], "how_to_read": [...]}`. One scenario for each planned block."""
    items = [i for i in dyn.plan_items(session) if i.kind == "run" and i.pass_no is not None]
    items = [i for i in items if not dyn.is_dynamic(i)]
    taken = {
        str(r["run_id"]).removesuffix(".json")
        for r in session.results.values()
        if isinstance(r, dict) and r.get("run_id")
    }
    rows = {r.run_id: r for r in camp.run_rows(session, curves, runs)} if items else {}
    scenarios = []
    for block in dict.fromkeys(i.block for i in items):
        mine = [i for i in items if i.block == block]
        scenarios.append(_static(session, curves, runs, block, mine, rows, taken))
    scenarios += [_dynamic(g, session, curves) for g in dyn.analyse_session(session, curves, runs)]
    return {"scenarios": scenarios, "how_to_read": _how_to_read(scenarios)}


def _how_to_read(scenarios: list[dict]) -> list[str]:
    """`HOW_TO_READ` with the tail window in seconds of the runs of this session."""
    lengths = sorted({round(s["run_s"]) for s in scenarios if s["kind"] == "static" and s["run_s"]})
    if not lengths:
        return list(HOW_TO_READ)
    examples = ", ".join(f"{an.TAIL_FRACTION * x:g} s of a {x} s run" for x in lengths)
    return [f"{x[:-1]} ({examples})." if x.startswith(_KEPT_TEXT) else x for x in HOW_TO_READ]


# ---- text for tables -------------------------------------------------------


def time_text(x: dict | None, never: str = "never") -> str:
    """`6.0 (5.9 - 6.2)`, `6.0` for one run, or `never`."""
    if x is None:
        return never
    if x["median"] is None:
        return f"{never} in most runs (best {x['min']:.1f})"
    return spread_text(x)


def spread_text(x: dict | None, digits: int = 1) -> str:
    if x is None:
        return "-"
    mid = f"{x['median']:.{digits}f}"
    if x["n"] < 2:
        return mid
    return f"{mid} ({x['min']:.{digits}f} - {x['max']:.{digits}f})"


__all__ = ["HOW_TO_READ", "curve_peaks", "grade", "spread_text", "summarise", "time_text"]
