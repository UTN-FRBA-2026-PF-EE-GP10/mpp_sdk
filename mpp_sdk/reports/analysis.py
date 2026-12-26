"""Numbers for the session report: reference-curve facts and per-run metrics.

All metric maths is in `mpp_sdk.metrics`; this module only picks the inputs
(P_mpp from the linked curve, the tail window) and gathers the results.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from .. import metrics
from ..curves.record import CurveRecord
from ..runs.record import RunRecord

TAIL_FRACTION = 0.30
"""Tail window as a fraction of the samples. Same rule as
docs/hardware_v1/bench_session_metrics.md."""

SETTLING_BAND = 0.05
HIT_TOLERANCE = 0.05

DROPOUT_RATIO = 0.5
DROPOUT_S = 0.3
# Near Voc the curve current goes to zero, so the ratio is only noise there.
_DROPOUT_MIN_CURRENT = 0.3
_STEP_MARGIN = 0.05  # of Voc
# At a lamp step the light is still on its way, so only an almost absent current is a fault.
_NEAR_ZERO_RATIO = 0.1

FAULT_PREFIXES = ("dropout", "no light")
"""Start of every text that `bench_fault` and `step_fault` return."""


@dataclass(frozen=True)
class CurveFacts:
    """What a sweep says about itself."""

    voc: float
    isc: float
    p_max: float
    v_mpp: float
    i_mpp: float
    n_local_max: int
    n_points: int


@dataclass(frozen=True)
class RunMetrics:
    """The metrics of one run against its reference curve."""

    run_id: str
    eta_ss: float  # fraction
    d_trap: float  # fraction
    settling_s: float | None
    settling_steps: int | None
    e_loss_j: float | None
    nrmse: float  # fraction
    ripple_v: float
    hit: bool
    p_mpp: float
    n_samples: int
    eta_run: float | None  # fraction, energy of the whole run
    ripple_w: float

    @property
    def above_reference(self) -> bool:
        return self.eta_ss > 1.0


def tail_length(n_samples: int) -> int:
    """Number of tail samples for a run of `n_samples`."""
    return max(1, round(TAIL_FRACTION * n_samples))


def sorted_points(curve: CurveRecord) -> np.ndarray:
    """Curve points as an (n, 2) array sorted by voltage."""
    pts = np.asarray(curve.points, dtype=float).reshape(-1, 2)
    return pts[np.argsort(pts[:, 0], kind="stable")]


# Smaller bumps than this (fraction of the largest power) are sweep noise.
PEAK_PROMINENCE = 0.01
# The board reads the panel current in steps of this size. At low light one step
# is several percent of the power, so a small dip says nothing.
CURRENT_STEP_A = 0.001
# A reading that flips to the next step and back makes a dip of one step, plus a
# little from the voltage moving between the two samples. So one step is not
# enough: ask for more than halfway to two.
MIN_DIP_STEPS = 1.5


def local_maxima(power: np.ndarray, voltage: np.ndarray | None = None) -> list[int]:
    """Indices of the interior maxima of the sampled power, plateaus counted once.

    A maximum counts only if it stands out from the dips beside it by
    `PEAK_PROMINENCE` of the largest power, so noise on a flat top is not a peak.
    With `voltage`, the dip must also be more than `MIN_DIP_STEPS` current steps at the peak.
    """
    p = np.asarray(power, dtype=float)
    if p.size < 3:
        return []
    # Drop repeated neighbours so a plateau is one sample.
    keep = np.concatenate(([True], np.diff(p) != 0))
    q = p[keep]
    if q.size < 3:
        return []
    where = np.flatnonzero(keep)
    floor = PEAK_PROMINENCE * float(q.max())
    out = []
    for i in np.flatnonzero((q[1:-1] > q[:-2]) & (q[1:-1] > q[2:])) + 1:
        # The lowest point on each side, up to the next higher sample.
        # Of two equal tops, only the first is measured to the far side.
        left = np.flatnonzero(q[:i] >= q[i]).max(initial=0)
        right = i + 1 + np.flatnonzero(q[i + 1 :] > q[i])
        right = right.min(initial=q.size - 1)
        dip = max(q[left : i + 1].min(), q[i : right + 1].min())
        step = 0.0 if voltage is None else CURRENT_STEP_A * abs(float(voltage[where[i]]))
        step *= MIN_DIP_STEPS
        if q[i] - dip >= floor and q[i] - dip > step:
            out.append(int(where[i]))
    return out


def count_local_maxima(power: np.ndarray, voltage: np.ndarray | None = None) -> int:
    """Number of `local_maxima`, at least 1 for a curve with points."""
    return max(len(local_maxima(power, voltage)), 1) if np.size(power) else 0


def curve_facts(curve: CurveRecord) -> CurveFacts | None:
    """Voc, Isc, best sweep point and local-maxima count of one sweep.

    None if the sweep has no usable point, so one bad curve does not stop the report.
    """
    pts = sorted_points(curve)
    pts = pts[np.all(np.isfinite(pts), axis=1)]
    if pts.shape[0] == 0:
        return None
    power = pts[:, 0] * pts[:, 1]
    k = int(np.argmax(power))
    return CurveFacts(
        voc=float(pts[:, 0].max()),
        isc=float(pts[:, 1].max()),
        p_max=float(power[k]),
        v_mpp=float(pts[k, 0]),
        i_mpp=float(pts[k, 1]),
        n_local_max=count_local_maxima(power, pts[:, 0]),
        n_points=int(pts.shape[0]),
    )


def run_power(run: RunRecord) -> np.ndarray:
    """Panel power V*I of each sample [W]."""
    return np.array([s.voltage * s.current for s in run.samples], dtype=float)


def _longest(t: np.ndarray, mask: np.ndarray) -> tuple[float, float]:
    """Length and start of the longest stretch of `mask`, each sample held to the next."""
    best, begin, start = 0.0, 0.0, None
    for k in range(t.size):
        if not mask[k]:
            start = None
            continue
        start = t[k] if start is None else start
        end = t[k + 1] if k + 1 < t.size else t[k]
        if end - start > best:
            best, begin = float(end - start), float(start)
    return best, begin


def _expected_current(v: np.ndarray, curve: CurveRecord) -> tuple[np.ndarray, np.ndarray]:
    """Current of the curve at `v`, and where it is large enough to compare with."""
    pts = sorted_points(curve)
    # The current falls in steps on a curve with several peaks. A small shift of
    # the voltage at a step must not look like a dropout, so look a bit past it.
    expected = np.interp(v + _STEP_MARGIN * pts[-1, 0], pts[:, 0], pts[:, 1])
    return expected, expected > _DROPOUT_MIN_CURRENT * pts[:, 1].max()


def bench_fault(
    t: np.ndarray, v: np.ndarray, i: np.ndarray, curve: CurveRecord, p_ref: float
) -> str | None:
    """Why the light or the wiring spoiled a run, in plain words, or None."""
    expected, usable = _expected_current(v, curve)
    low = usable & (i < DROPOUT_RATIO * expected)
    # Low power alone is not enough: a tracker parked at Voc gives none in full light.
    if np.median(v * i) < 0.05 * p_ref and low.mean() > 0.5:
        return "no light: the panels gave almost no power"
    length, begin = _longest(t, low)
    if length < DROPOUT_S:
        return None
    return (
        f"dropout at {begin:.0f} s: for {length:.1f} s the panels gave less than half of the "
        "current of the curve (light or wiring, not the algorithm)"
    )


def step_fault(
    t: np.ndarray, v: np.ndarray, i: np.ndarray, curves: list[CurveRecord]
) -> str | None:
    """A dropout just after a lamp step, against the lower of the `curves` around the step."""
    each = [_expected_current(v, c) for c in curves]
    lowest = np.argmin([e for e, _ in each], axis=0)
    at = np.arange(v.size)
    expected = np.array([e for e, _ in each])[lowest, at]
    usable = np.array([u for _, u in each])[lowest, at]
    length, begin = _longest(t, usable & (i < _NEAR_ZERO_RATIO * expected))
    if length < DROPOUT_S:
        return None
    return (
        f"dropout at {begin:.0f} s: for {length:.1f} s just after a light step the panels gave "
        "almost no current (light or wiring, not the algorithm)"
    )


def not_graded_reason(run: RunRecord, curve: CurveRecord) -> str | None:
    """Why `run` cannot be graded against `curve`, or None if it can."""
    power = run_power(run)
    if power.size == 0:
        return "no samples"
    times = np.array([s.t for s in run.samples], dtype=float)
    volts = np.array([s.voltage for s in run.samples], dtype=float)
    if not (
        np.all(np.isfinite(power)) and np.all(np.isfinite(times)) and np.all(np.isfinite(volts))
    ):
        return "NaN samples"
    facts = curve_facts(curve)
    if facts is None or facts.p_max <= 0:
        return "no reference power"
    if power.max() <= 0:
        return "negative power"
    return None


def run_metrics(
    run_id: str, run: RunRecord, curve: CurveRecord, *, p_mpp: float | None = None
) -> RunMetrics | None:
    """Metrics of `run` against the best sweep point of `curve`, or against `p_mpp`.

    None if `not_graded_reason` gives a reason.
    """
    if not_graded_reason(run, curve) is not None:
        return None
    power = run_power(run)
    if p_mpp is None:
        p_mpp = curve_facts(curve).p_max
    last_n = tail_length(power.size)
    times = [s.t for s in run.samples]
    volts = [s.voltage for s in run.samples]
    try:
        # Held for 2 s, not until the end: one dip late in a run must not move the time.
        t_settle = metrics.time_to_hold(power, times, (1.0 - SETTLING_BAND) * p_mpp)
        steps = None if t_settle is None else times.index(t_settle)
        end = power.size - 1 if steps is None else steps
        e_loss = float(np.trapezoid(p_mpp - power[: end + 1], times[: end + 1]))
    except ValueError:  # timestamps not strictly increasing
        t_settle, steps, e_loss = None, None, None
    try:
        eta_run = metrics.staircase_energy_efficiency(power, times, [0.0], [p_mpp])
    except ValueError:  # one sample, or timestamps not strictly increasing
        eta_run = None
    settled = float(power[-last_n:].mean())
    return RunMetrics(
        run_id=run_id,
        eta_ss=metrics.final_efficiency(power, p_mpp, last_n),
        d_trap=metrics.trap_depth(power, p_mpp, last_n),
        settling_s=t_settle,
        settling_steps=steps,
        e_loss_j=e_loss,
        nrmse=metrics.nrmse(power, p_mpp, last_n),
        ripple_v=metrics.voltage_ripple(volts, last_n),
        hit=bool(metrics.gmpp_hit_rate([settled], p_mpp, HIT_TOLERANCE) == 1.0),
        p_mpp=p_mpp,
        n_samples=int(power.size),
        eta_run=eta_run,
        ripple_w=metrics.steady_state_ripple(power, last_n),
    )


@dataclass(frozen=True)
class Stat:
    """Centre and spread of the finite values of one metric.

    The reports show the median and the range: a standard deviation of two or
    three runs says nothing.
    """

    mean: float | None
    std: float | None  # None when fewer than two values
    n: int  # values that exist (a run that never settles has no settling time)
    median: float | None = None
    low: float | None = None
    high: float | None = None


def stat(values: list[float | None]) -> Stat:
    """Summarise a metric over runs; None values are left out."""
    v = [x for x in values if x is not None and math.isfinite(x)]
    if not v:
        return Stat(None, None, 0)
    return Stat(
        statistics.fmean(v),
        statistics.stdev(v) if len(v) > 1 else None,
        len(v),
        statistics.median(v),
        min(v),
        max(v),
    )


@dataclass(frozen=True)
class Aggregate:
    """All runs of one algorithm on one curve (n >= 2)."""

    algorithm: str
    n: int
    eta_ss: Stat
    d_trap: Stat
    settling_s: Stat
    e_loss_j: Stat
    nrmse: Stat
    ripple_v: Stat
    hits: int


def aggregate(algorithm: str, rows: list[RunMetrics]) -> Aggregate:
    """Aggregate the metrics of the runs of one algorithm."""
    return Aggregate(
        algorithm=algorithm,
        n=len(rows),
        eta_ss=stat([r.eta_ss for r in rows]),
        d_trap=stat([r.d_trap for r in rows]),
        settling_s=stat([r.settling_s for r in rows]),
        e_loss_j=stat([r.e_loss_j for r in rows]),
        nrmse=stat([r.nrmse for r in rows]),
        ripple_v=stat([r.ripple_v for r in rows]),
        hits=sum(r.hit for r in rows),
    )


def resolve_reference(run: RunRecord, curves: Mapping[str, CurveRecord]) -> str | None:
    """The key of the curve a run is graded against, or None."""
    ref = run.curve_ref
    if ref is None:
        return None
    if ref in curves:
        return ref
    stem = ref.removesuffix(".json")
    return stem if stem in curves else None
