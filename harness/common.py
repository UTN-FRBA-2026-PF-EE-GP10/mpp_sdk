"""Shared roster, run loop and irradiance-condition builder for the harness.

One place for these, shared by the ``compare_*``, ``animate`` and ``snapshot``
scripts: add an algorithm to the harness in :func:`algorithm_specs`.
"""

from collections.abc import Callable, Iterable
from itertools import cycle
from typing import NamedTuple

import numpy as np

import mpp_sdk
from harness.panel_config import (
    CONTROL_PERIOD_MS,
    make_dynamic_source,
    make_static_source,
    shaded_string,
)


class AlgorithmSpec(NamedTuple):
    """One roster entry: display label, plot color, and a controller factory."""

    label: str
    color: str
    make: Callable[..., object]  # make(initial_duty, **constructor_overrides)


# The bench string gives about 3 W. With the simulation settings the local
# trackers need 15 s or more to reach the peak, and Fuzzy never does, because
# dP/dV stays small.
# `params` replaces those two for the bench runs. `scripts/tune_trackers.py`
# chose the values, with the same number of trials for each tracker. Do not edit
# one by hand: the comparison then stops being fair.
BENCH_TUNING = {
    "step": 0.005,
    "fuzzy_e_scale": 0.1,
    "params": {
        "P&O": {"step_size": 0.012},
        "Adaptive P&O": {"min_step": 0.0054, "max_step": 0.047, "gain": 0.0021},
        "InCond": {"step_size": 0.012},
        "Fuzzy": {"max_step": 0.013, "e_scale": 0.025, "de_scale": 1.13},
        "Scan&Track": {
            "scan_step": 0.09,
            "track_step": 0.0083,
            "restart_threshold": 0.3,
            "restart_samples": 2,
        },
        "PSO": {
            "n_particles": 3,
            "inertia": 0.23,
            "cognitive": 2.5,
            "social": 1.98,
            "max_iterations": 6,
            "track_step": 0.008,
            "restart_threshold": 0.3,
            "restart_samples": 3,
        },
        "AEE": {
            "track_step": 0.0056,
            "memory_size": 3,
            "evaporation": 0.48,
            "margin": 0.092,
            "min_gap": 0.052,
            "accept": 0.935,
            "restart_threshold": 0.3,
            "restart_samples": 2,
        },
        "Probe&Track": {
            "track_step": 0.0069,
            "restart_threshold": 0.3,
            "restart_samples": 2,
        },
    },
}


AEE_NO_MEMORY = "AEE no memory"
"""AEE with its frozen settings and nothing remembered."""

AEE_V2 = "AEE v2"
"""AEE that also rejects a remembered peak that gives much more power than before
(the light is another one), and tracks with twice the step. Chosen from simulation,
docs/results/tracker_fixes.md; the factor of 2 was picked by hand, not tuned."""
AEE_V2_CHANGES = {
    "two_sided_accept": True,
    "track_step": 2 * BENCH_TUNING["params"]["AEE"]["track_step"],
}


def algorithm_specs(
    rescan_period: int | None = None,
    pso_particles: int = 5,
    pso_seed: int = 0,
    step: float = 0.002,
    fuzzy_e_scale: float = 0.5,
    params: dict[str, dict] | None = None,
    ablation: bool = False,
) -> list[AlgorithmSpec]:
    """The registered MPPT algorithms, configured for one call site.

    ``rescan_period`` and ``pso_particles`` map onto today's call sites:

    - static / dynamic / animate / snapshot: defaults ``(None, 5)``.
    - cyclic / noise: deployed config ``(1000, 8)``.
    - bank: detector-only ``(None, 8)`` (no periodic backstop - see
      ``compare_bank.py`` for why).

    ``params`` maps a tracker label to constructor arguments that replace the
    ones above, for example ``{"P&O": {"step_size": 0.01}}``.

    ``ablation`` adds the control arms of the bench recall test. They are not part
    of any comparison, so the harness and the CLI leave it off.
    """

    # Omitted, not None: the controllers then keep their own default.
    rescan = {} if rescan_period is None else {"rescan_period": rescan_period}
    params = params or {}

    def _spec(
        label: str,
        color: str,
        cls: type,
        tuned_as: str | None = None,
        forced: dict | None = None,
        **kwargs: object,
    ) -> AlgorithmSpec:
        tuned = params.get(tuned_as or label, {})
        # `forced` is what makes a control arm: it wins over the tuning.
        settings = {**kwargs, **tuned, **(forced or {}), "min_duty": 0.1, "max_duty": 0.9}
        return AlgorithmSpec(
            label, color, lambda d, **over: cls(initial_duty=d, **{**settings, **over})
        )

    specs = [
        _spec("P&O", "tab:blue", mpp_sdk.PerturbAndObserve, step_size=step),
        # From `step` to 4 x `step`: capped at `step` it could never be faster than P&O.
        _spec(
            "Adaptive P&O",
            "tab:cyan",
            mpp_sdk.AdaptivePerturbAndObserve,
            min_step=step,
            max_step=4 * step,
        ),
        _spec("InCond", "tab:red", mpp_sdk.IncrementalConductance, step_size=step),
        _spec("Fuzzy", "tab:green", mpp_sdk.FuzzyLogic, e_scale=fuzzy_e_scale, max_step=step),
        _spec("Scan&Track", "tab:purple", mpp_sdk.ScanAndTrack, track_step=step, **rescan),
        _spec(
            "PSO",
            "tab:orange",
            mpp_sdk.ParticleSwarm,
            track_step=step,
            n_particles=pso_particles,
            seed=pso_seed,
            **rescan,
        ),
        _spec("AEE", "tab:brown", mpp_sdk.AntExploreExploit, track_step=step, **rescan),
        _spec("Probe&Track", "tab:gray", mpp_sdk.ProbeAndTrack, track_step=step, **rescan),
    ]
    if ablation:
        specs.append(
            _spec(
                AEE_NO_MEMORY,
                "tab:pink",
                mpp_sdk.AntExploreExploit,
                tuned_as="AEE",
                track_step=step,
                forced={"memory_size": 0},
                **rescan,
            )
        )
        specs.append(
            _spec(
                AEE_V2,
                "tab:olive",
                mpp_sdk.AntExploreExploit,
                tuned_as="AEE",
                track_step=step,
                forced=AEE_V2_CHANGES,
                **rescan,
            )
        )
    return specs


def warn_untuned(labels: Iterable[str]) -> None:
    """Say which trackers have no entry in ``BENCH_TUNING["params"]``."""
    known = {*BENCH_TUNING["params"], AEE_NO_MEMORY, AEE_V2}
    missing = [label for label in labels if label not in known]
    if missing:
        print(
            f"WARNING: UNTUNED: {', '.join(missing)} - no settings in BENCH_TUNING. "
            "Do not compare with the tuned trackers (docs/adding_a_tracker.md).",
            flush=True,
        )


def final_point(
    make_ctl, panel, *, n_steps: int = 2000, initial_duty: float = 0.5
) -> tuple[float, float]:
    """Settle one controller against a static (no-dynamics) source and return
    its final ``(V, P)`` operating point.

    Shared by every comparison script that reports a single settled point
    rather than a transient trace (``compare_static.py``,
    ``compare_measured.py``) - this is the "static" analogue of
    :func:`run_schedule`.
    """
    src = make_static_source(panel=panel, initial_duty=initial_duty)
    ctl = make_ctl(initial_duty)
    v = i = 0.0
    for _ in range(n_steps):
        v, i = src.read()
        src.write(ctl.step(v, i))
    return v, v * i


class FinalPointResult(NamedTuple):
    """One algorithm's settled operating point, as returned by
    :func:`plot_pv_with_final_points` for the caller's own table print."""

    label: str
    v: float
    p: float
    eta: float


def plot_pv_with_final_points(
    ax,
    panel_factory: Callable[[], object],
    algorithms: Iterable[tuple[str, Callable[[float], object]]],
    colors,
    *,
    n_steps: int = 2000,
    initial_duty: float = 0.5,
    n_curve_points: int = 400,
    decimals: int = 2,
    mpp_label: str = "global MPP",
    legend_fontsize: int = 8,
) -> tuple[float, list[FinalPointResult]]:
    """Draw one P-V curve with the global MPP starred and every algorithm's
    settled final operating point marked - the shared plot body of
    `compare_static.py` and `compare_measured.py`.

    ``panel_factory`` is called once for the curve/MPP and once per
    algorithm (matching `final_point`'s signature) - **not** memoized here.
    Pass a factory that returns a fresh panel each call (as
    `compare_static.py`'s per-scenario ``panel_fn`` does) or one that
    always returns the same instance (``lambda: panel``, as
    `compare_measured.py` needs for a `MeasuredPanel` built once from a
    `CurveRecord`) depending on which behavior the call site needs - this
    function does not decide that for you.

    Sets everything about the axes except its title (callers' title calls
    differ in text and kwargs) and does not print or save anything -
    returns ``(p_mpp, results)`` so the caller can print its own table.
    """
    panel = panel_factory()
    v_curve, i_curve = panel.iv_curve(n=n_curve_points)
    p_curve = v_curve * i_curve
    v_mpp, _, p_mpp = panel.mpp()

    ax.plot(v_curve, p_curve, "k-", lw=1.5, label="P-V curve", zorder=1)
    ax.plot(v_mpp, p_mpp, "k*", ms=14, zorder=3, label=f"{mpp_label} ({p_mpp:.{decimals}f} W)")

    results = []
    for (label, make_ctl), color in zip(algorithms, cycle(colors), strict=False):
        v_f, p_f = final_point(
            make_ctl, panel_factory(), n_steps=n_steps, initial_duty=initial_duty
        )
        eta = p_f / p_mpp if p_mpp else 0.0
        ax.plot(v_f, p_f, "o", color=color, ms=10, zorder=4, label=f"{label}: {p_f:.{decimals}f} W")
        results.append(FinalPointResult(label, v_f, p_f, eta))

    ax.set_xlabel("Voltage [V]")
    ax.set_ylabel("Power [W]")
    ax.legend(fontsize=legend_fontsize)
    ax.grid(True, alpha=0.3)
    ax.set_xlim(left=0)
    ax.set_ylim(bottom=0)

    return p_mpp, results


def build_conditions(irradiance_pairs: Iterable[tuple[float, float]]):
    """Tabulate each distinct irradiance pair once: ``{irr: (panel, p_mpp)}``."""
    conditions = {}
    for irr in irradiance_pairs:
        if irr not in conditions:
            panel = mpp_sdk.TabulatedPanel(shaded_string(irr))
            conditions[irr] = (panel, panel.mpp()[2])
    return conditions


def run_schedule(
    make_ctl,
    schedule,
    conditions,
    *,
    initial_duty: float,
    noise_v_std: float = 0.0,
    noise_i_std: float = 0.0,
    noise_seed: int = 0,
    control_period_ms: float = CONTROL_PERIOD_MS,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Run one controller through a schedule; returns the TRUE ``(v, i, d)`` traces.

    Builds a fresh ``DynamicSimulatedSource`` from the first schedule entry's
    panel (``load_resistance=10.0``, ``dt`` of ``control_period_ms``), swaps the panel
    at every schedule step (``irr, n_steps, _``) via ``set_panel``, and steps
    the controller for ``n_steps``. ``initial_duty`` seeds both the source and
    the controller - callers vary it per scenario (e.g. ``compare_bank``'s
    "shade trap" starts at 0.15).

    When ``noise_v_std`` / ``noise_i_std`` are nonzero, the controller sees a
    ``NoisySource``-wrapped reading while the returned arrays record the true
    (noise-free) plant values - exactly as ``compare_noise.py`` did.
    ``NoisySource.read()`` is idempotent between writes (it caches its noisy
    sample, drawn once per ``write()``), so duty is written through the
    wrapper (``(noisy or inner).write(d)``) rather than through ``inner``
    directly - that's what advances the noise stream for the next step.
    """
    inner = make_dynamic_source(
        panel=conditions[schedule[0][0]][0],
        load_resistance=10.0,
        initial_duty=initial_duty,
        tabulate=False,
        control_period_ms=control_period_ms,
    )
    noisy = None
    if noise_v_std or noise_i_std:
        noisy = mpp_sdk.NoisySource(inner, v_std=noise_v_std, i_std=noise_i_std, seed=noise_seed)

    ctl = make_ctl(initial_duty)
    n_total = sum(n for _, n, _ in schedule)
    vs, is_, ds = np.empty(n_total), np.empty(n_total), np.empty(n_total)
    k = 0
    for irr, n_steps, _ in schedule:
        inner.set_panel(conditions[irr][0])
        for _ in range(n_steps):
            v_true, i_true = inner.read()
            v_ctl, i_ctl = noisy.read() if noisy is not None else (v_true, i_true)
            d = ctl.step(v_ctl, i_ctl)
            (noisy or inner).write(d)
            vs[k], is_[k], ds[k] = v_true, i_true, d
            k += 1
    return vs, is_, ds


__all__ = ["AlgorithmSpec", "algorithm_specs", "build_conditions", "final_point", "run_schedule"]
