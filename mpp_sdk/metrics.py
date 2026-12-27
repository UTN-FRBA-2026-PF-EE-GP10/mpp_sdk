"""Preliminary MPPT comparison metrics.

These operate on a recorded power trace ``P[k] = V_k · I_k`` produced by running
a controller against a source, plus the known reference MPP power. They are the
quantities the comparison harness and the paper report. The set is deliberately
small and will grow as the methodology firms up; see ``docs/rationale.md``.

Conventions
-----------
- ``power`` is a 1-D sequence of instantaneous power, one sample per control step.
- ``dt`` is the control period; pass it to get times in real units (ms, s),
  otherwise results are in *steps*.
- ``p_mpp`` is the reference maximum power (global MPP for the scenario).
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

__all__ = [
    "tracking_efficiency",
    "energy_efficiency",
    "final_efficiency",
    "settling_time",
    "steady_state_ripple",
    "steady_state_rmse",
    "nrmse",
    "settling_time_steps",
    "transient_energy_loss",
    "reacquisition_time",
    "time_to_hold",
    "recovery_time",
    "voltage_ripple",
    "gmpp_hit_rate",
    "overshoot",
    "trap_depth",
    "summarize",
    "METHODOLOGY_WARNING",
    "print_methodology_warning",
]

METHODOLOGY_WARNING = """\
╔══════════════════════════════════════════════════════════════════════════════╗
║  ⚠  PRELIMINARY METRICS — THE COMPARISON IS NOT YET VALID  ⚠                  ║
╠══════════════════════════════════════════════════════════════════════════════╣
║  These numbers do NOT yet measure tracking performance correctly. Treat them  ║
║  as a smoke test, not a result. More investigation is needed before any        ║
║  conclusion is drawn for the paper.                                            ║
║                                                                                ║
║  Known issues:                                                                  ║
║   • Measured from a FIXED start in STEADY conditions — this rewards luck in     ║
║     the initial operating point, not real tracking ability.                    ║
║   • Under arbitrary irradiance changes, some (possibly all) algorithms fail     ║
║     to re-acquire the MPP — this is not captured here.                          ║
║   • In full sun every algorithm should sit at ~100 % (ripple-limited and        ║
║     negligible), so this scenario does not discriminate between them.           ║
║                                                                                ║
║  A valid efficiency measurement must be DYNAMIC, over a cyclic irradiance       ║
║  profile, e.g.:  full sun → panel A shaded → full → panel B shaded →            ║
║  both shaded → full → (repeat).  Tracking efficiency = captured energy /        ║
║  ideal energy integrated over the whole profile.                               ║
║                                                                                ║
║  That measurement exists now: run `harness/compare_cyclic.py`, which scores     ║
║  each algorithm with `metrics.energy_efficiency` against the time-varying      ║
║  global MPP. Prefer its numbers over the ones printed here.                    ║
╚══════════════════════════════════════════════════════════════════════════════╝"""


def print_methodology_warning() -> None:
    """Print the big preliminary-metrics warning banner (see ``METHODOLOGY_WARNING``)."""
    print(METHODOLOGY_WARNING)


def _as_array(power: Sequence[float]) -> np.ndarray:
    a = np.asarray(power, dtype=float)
    if a.ndim != 1 or a.size == 0:
        raise ValueError("power must be a non-empty 1-D sequence")
    return a


def tracking_efficiency(power: Sequence[float], p_mpp: float) -> float:
    r"""Energy-based tracking efficiency over the whole trace.

    $$\eta = \frac{\langle P \rangle}{P_\text{mpp}}
           = \frac{1}{N P_\text{mpp}} \sum_{k} P_k.$$

    This is the headline MPPT metric: the fraction of the ideally-available
    energy the controller actually captured over the run (including the
    transient). ``1.0`` is perfect.
    """
    p = _as_array(power)
    if p_mpp <= 0:
        raise ValueError("p_mpp must be > 0")
    return float(p.mean() / p_mpp)


def energy_efficiency(power: Sequence[float], p_mpp: float | Sequence[float]) -> float:
    r"""Captured / ideal energy with a (possibly time-varying) MPP reference.

    $$\eta_E = \frac{\sum_k P_k}{\sum_k P_{\text{mpp},k}}.$$

    This is the valid dynamic measurement the methodology warning asks for:
    ``p_mpp`` may be an array giving the ideal (global-MPP) power at *every
    step* — e.g. a staircase following a cyclic shading profile — so the
    controller is graded on the energy it captured out of the energy that was
    actually available at each instant. With a scalar ``p_mpp`` it reduces to
    :func:`tracking_efficiency`.
    """
    p = _as_array(power)
    ref = np.broadcast_to(np.asarray(p_mpp, dtype=float), p.shape)
    if not np.all(ref > 0):
        raise ValueError("p_mpp must be > 0 everywhere")
    return float(p.sum() / ref.sum())


def staircase_energy_efficiency(
    power: Sequence[float],
    times: Sequence[float],
    starts: Sequence[float],
    levels: Sequence[float],
) -> float:
    r"""Captured over ideal energy against a piecewise-constant reference.

    Level ``levels[k]`` holds from ``starts[k]`` to ``starts[k+1]``. The first
    level also holds before ``starts[0]`` and the last one after ``starts[-1]``.
    Both integrals run from the first to the last sample time. Each power
    sample is held until the next sample, so uneven sample spacing is
    weighted by time (``energy_efficiency`` weights every sample the same).
    """
    p = _as_array(power)
    t = _times_like(times, p)
    if p.size < 2:
        raise ValueError("need at least two samples")
    s = np.asarray(starts, dtype=float)
    lv = np.asarray(levels, dtype=float)
    if s.ndim != 1 or s.shape != lv.shape or s.size == 0:
        raise ValueError("starts and levels must be non-empty 1-D sequences of equal length")
    if np.any(np.diff(s) <= 0):
        raise ValueError("starts must be strictly increasing")
    if not np.all(lv > 0):
        raise ValueError("levels must be > 0")
    lo = np.concatenate(([-np.inf], s[1:]))
    hi = np.concatenate((s[1:], [np.inf]))
    overlap = np.clip(np.minimum(hi, t[-1]) - np.maximum(lo, t[0]), 0.0, None)
    ideal = float(np.dot(lv, overlap))
    return float(np.dot(p[:-1], np.diff(t)) / ideal)


def final_efficiency(power: Sequence[float], p_mpp: float, last_n: int = 100) -> float:
    """Steady-state efficiency: mean of the last ``last_n`` samples over ``p_mpp``.

    Ignores the startup transient, so it reflects where the controller *settled*
    — close to 1.0 for a converged local tracker, lower for one trapped on a
    local maximum.
    """
    p = _as_array(power)
    if p_mpp <= 0:
        raise ValueError("p_mpp must be > 0")
    n = min(last_n, p.size)
    return float(p[-n:].mean() / p_mpp)


def settling_time_steps(power: Sequence[float], p_mpp: float, band: float = 0.05) -> int | None:
    """Index of the first sample after which the whole trace stays at or above ``(1-band)·p_mpp``.

    ``0`` if the trace never leaves the band, ``None`` if it never settles
    (including when the last sample is still below it).
    """
    p = _as_array(power)
    if p_mpp <= 0:
        raise ValueError("p_mpp must be > 0")
    outside_idx = np.where(p < (1.0 - band) * p_mpp)[0]
    if outside_idx.size == 0:
        return 0
    last_outside = int(outside_idx[-1])
    if last_outside == p.size - 1:
        return None
    return last_outside + 1


def settling_time(
    power: Sequence[float],
    p_mpp: float,
    dt: float = 1.0,
    band: float = 0.05,
    times: Sequence[float] | None = None,
) -> float | None:
    """Time to enter - and stay within - ``±band`` of the MPP.

    Returns the time (in units of ``dt``) of the first sample after which the
    whole trace remains inside ``[(1-band)·p_mpp, ∞)``. Returns ``None`` if the
    controller never settles within the band (e.g. trapped below it).
    If ``times`` is given (one timestamp per sample, e.g. from a hardware run
    with uneven steps), the result is that sample's timestamp (seconds since
    the run start, as in a run record) and ``dt`` is ignored.
    """
    p = _as_array(power)
    idx = settling_time_steps(p, p_mpp, band)
    if idx is None:
        return None
    if times is None:
        return float(idx * dt)
    t = _times_like(times, p)
    return float(t[idx])


def _times_like(times: Sequence[float], p: np.ndarray) -> np.ndarray:
    t = np.asarray(times, dtype=float)
    if t.shape != p.shape:
        raise ValueError("times must have the same length as power")
    if t.size > 1 and not np.all(np.diff(t) > 0):
        raise ValueError("times must be strictly increasing")
    return t


def steady_state_rmse(power: Sequence[float], p_mpp: float, last_n: int = 100) -> float:
    """RMS error of the last ``last_n`` samples against ``p_mpp`` [W]."""
    p = _as_array(power)
    if p_mpp <= 0:
        raise ValueError("p_mpp must be > 0")
    tail = p[-min(last_n, p.size) :]
    return float(np.sqrt(np.mean((tail - p_mpp) ** 2)))


def nrmse(power: Sequence[float], p_mpp: float, last_n: int = 100) -> float:
    """Steady-state RMSE divided by ``p_mpp``, as a fraction (multiply by 100 for %)."""
    return steady_state_rmse(power, p_mpp, last_n) / p_mpp


def transient_energy_loss(
    power: Sequence[float],
    p_mpp: float,
    times: Sequence[float],
    band: float = 0.05,
) -> float:
    """Energy [J] lost against ``p_mpp`` from the start to the settling sample.

    Trapezoid integral of ``p_mpp - P`` over the sample times. If the trace
    never settles, the whole run is integrated.
    """
    p = _as_array(power)
    t = _times_like(times, p)
    idx = settling_time_steps(p, p_mpp, band)
    end = p.size - 1 if idx is None else idx
    if end < 1:
        return 0.0
    return float(np.trapezoid(p_mpp - p[: end + 1], t[: end + 1]))


def reacquisition_time(
    power: Sequence[float],
    times: Sequence[float],
    t_step: float,
    p_new_mpp: float,
    band: float = 0.05,
) -> float | None:
    """Seconds from ``t_step`` until the trace is back at or above ``(1-band)·p_new_mpp`` for good.

    Only samples at ``t >= t_step`` count. ``None`` if the trace never gets
    back (or ends below the threshold, or has no sample after ``t_step``).
    """
    p = _as_array(power)
    t = _times_like(times, p)
    if p_new_mpp <= 0:
        raise ValueError("p_new_mpp must be > 0")
    after = t >= t_step
    if not after.any():
        return None
    idx = settling_time_steps(p[after], p_new_mpp, band)
    if idx is None:
        return None
    return float(t[after][idx] - t_step)


HOLD_DIP_S = 0.25
"""`time_to_hold` ignores a dip below the target that is shorter than this."""


def time_to_hold(
    power: Sequence[float], times: Sequence[float], target: float, hold_s: float = 2.0
) -> float | None:
    """Time of the first sample from which the power stays at or above ``target`` for ``hold_s``.

    A scan that only passes over the peak does not count, and a short dip much
    later does not move the result (``settling_time`` has that weakness).
    A dip shorter than ``HOLD_DIP_S`` does not break the hold: the ripple of a
    tracker that sits on the peak can touch the target.
    ``None`` if the trace never holds the target for that long.
    """
    p = _as_array(power)
    t = _times_like(times, p)
    start = below = None
    for k in range(p.size):
        # The tolerance keeps the result independent of float sums in the times.
        if p[k] >= target:
            below = None
            if start is None:
                start = k
            if t[k] - t[start] >= hold_s - 1e-9:
                return float(t[start])
        elif start is not None:
            if below is None:
                below = k
            if t[k] - t[below] >= HOLD_DIP_S - 1e-9:
                start = below = None
    return None


def recovery_time(
    power: Sequence[float],
    times: Sequence[float],
    t_step: float,
    target: float,
    hold_s: float = 2.0,
    dip_s: float = 0.5,
) -> float | None:
    """Seconds from ``t_step`` until the trace holds ``target`` again for ``hold_s``.

    ``0`` if the power never stays below ``target`` for ``dip_s`` or longer.
    A dip ends only when the power stays at or above ``target`` for
    ``HOLD_DIP_S``. ``None`` if the trace ends inside a dip of that length or more.
    The search starts at the first such dip: after a step to less light, the old
    power is above the new target for a moment, and that is not tracking.
    """
    p = _as_array(power)
    t = _times_like(times, p)
    after = t >= t_step
    p, t = p[after], t[after]
    if p.size == 0:
        return None
    dip = above = None
    for k in range(p.size):
        if p[k] >= target:
            if above is None:
                above = k
            if t[k] - t[above] >= HOLD_DIP_S - 1e-9:
                dip = None
            continue
        above = None
        if dip is None:
            dip = k
        if t[k] - t[dip] >= dip_s - 1e-9:
            back = time_to_hold(p[dip:], t[dip:], target, hold_s)
            return None if back is None else back - float(t_step)
    # A single low sample near the end is not a dip: the dip itself must have that length.
    ends_in_dip = dip is not None and t[-1] - t[dip] >= HOLD_DIP_S - 1e-9
    if ends_in_dip and (above is None or t[above] - t[dip] >= HOLD_DIP_S - 1e-9):
        return None
    return 0.0


def voltage_ripple(voltage: Sequence[float], last_n: int = 100) -> float:
    """Peak-to-peak panel voltage over the last ``last_n`` samples [V]."""
    return steady_state_ripple(voltage, last_n)


def gmpp_hit_rate(settled_powers: Sequence[float], p_global: float, tol: float = 0.05) -> float:
    """Fraction of runs whose settled power is within ``±tol`` of ``p_global``."""
    p = _as_array(settled_powers)
    if p_global <= 0:
        raise ValueError("p_global must be > 0")
    return float(np.mean(np.abs(p - p_global) <= tol * p_global))


def steady_state_ripple(power: Sequence[float], last_n: int = 100) -> float:
    """Peak-to-peak power oscillation over the last ``last_n`` samples [W]."""
    p = _as_array(power)
    n = min(last_n, p.size)
    tail = p[-n:]
    return float(tail.max() - tail.min())


def overshoot(power: Sequence[float], last_n: int = 100) -> float:
    """Relative overshoot of the peak power above the settled value.

    $$\\text{OS} = \\frac{\\max_k P_k - P_\\text{settled}}{P_\\text{settled}},$$

    where ``P_settled`` is the mean of the last ``last_n`` samples. ``0`` if the
    response is monotonic (no overshoot).
    """
    p = _as_array(power)
    n = min(last_n, p.size)
    settled = p[-n:].mean()
    if settled <= 0:
        return 0.0
    return float(max(0.0, p.max() - settled) / settled)


def trap_depth(power: Sequence[float], p_global: float, last_n: int = 100) -> float:
    """Settled power as a fraction of the *global* MPP.

    $$\\text{depth} = \\frac{P_\\text{settled}}{P_\\text{global}}.$$

    ``1.0`` means the global peak was found; ``< 1.0`` quantifies how deep a
    local-maximum trap the controller fell into under partial shading.
    """
    return final_efficiency(power, p_global, last_n=last_n)


def summarize(
    power: Sequence[float],
    p_mpp: float,
    dt: float = 1.0,
    last_n: int = 100,
    band: float = 0.05,
) -> dict[str, float | None]:
    """Convenience: all metrics in one dict, ready for a results table."""
    return {
        "tracking_efficiency": tracking_efficiency(power, p_mpp),
        "final_efficiency": final_efficiency(power, p_mpp, last_n),
        "settling_time": settling_time(power, p_mpp, dt, band),
        "steady_state_ripple": steady_state_ripple(power, last_n),
        "overshoot": overshoot(power, last_n),
    }
