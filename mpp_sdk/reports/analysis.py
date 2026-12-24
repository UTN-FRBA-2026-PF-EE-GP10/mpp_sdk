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


def count_local_maxima(power: np.ndarray) -> int:
    """Interior maxima of the sampled power, plateaus counted once.

    A maximum counts only if it stands out from the dips beside it by
    `PEAK_PROMINENCE` of the largest power, so noise on a flat top is not a peak.
    """
    p = np.asarray(power, dtype=float)
    if p.size < 3:
        return 1 if p.size else 0
    # Drop repeated neighbours so a plateau is one sample.
    keep = np.concatenate(([True], np.diff(p) != 0))
    q = p[keep]
    if q.size < 3:
        return 1
    floor = PEAK_PROMINENCE * float(q.max())
    n = 0
    for i in np.flatnonzero((q[1:-1] > q[:-2]) & (q[1:-1] > q[2:])) + 1:
        # The lowest point on each side, up to the next higher sample.
        higher = np.flatnonzero(q > q[i])
        left = higher[higher < i].max(initial=0)
        right = higher[higher > i].min(initial=q.size - 1)
        dip = max(q[left : i + 1].min(), q[i : right + 1].min())
        n += bool(q[i] - dip >= floor)
    return max(n, 1)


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
        n_local_max=count_local_maxima(power),
        n_points=int(pts.shape[0]),
    )


def run_power(run: RunRecord) -> np.ndarray:
    """Panel power V*I of each sample [W]."""
    return np.array([s.voltage * s.current for s in run.samples], dtype=float)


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
    steps = metrics.settling_time_steps(power, p_mpp, SETTLING_BAND)
    try:
        t_settle = metrics.settling_time(power, p_mpp, band=SETTLING_BAND, times=times)
        e_loss = metrics.transient_energy_loss(power, p_mpp, times, SETTLING_BAND)
    except ValueError:  # timestamps not strictly increasing
        t_settle, e_loss = None, None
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
    """Mean and sample standard deviation of the finite values of one metric."""

    mean: float | None
    std: float | None  # None when fewer than two values
    n: int  # values that exist (a run that never settles has no settling time)


def stat(values: list[float | None]) -> Stat:
    """Summarise a metric over runs; None values are left out."""
    v = [x for x in values if x is not None and math.isfinite(x)]
    if not v:
        return Stat(None, None, 0)
    return Stat(statistics.fmean(v), statistics.stdev(v) if len(v) > 1 else None, len(v))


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
