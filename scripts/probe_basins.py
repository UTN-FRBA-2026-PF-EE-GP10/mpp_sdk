"""Where Probe&Track loses: the basin of the best peak against the three probe duties.

Simulation only, with the plant and the test curves of ``data/bench/tuning_20261225``
and the frozen ``BENCH_TUNING`` settings. Prints Markdown tables.

Usage::

    uv run python scripts/probe_basins.py
"""

from __future__ import annotations

import inspect
from pathlib import Path

import numpy as np

import mpp_sdk
from harness.common import BENCH_TUNING, algorithm_specs
from mpp_sdk.converters.sepic import SEPICConverter
from mpp_sdk.io.simulated import SimulatedSource
from mpp_sdk.models.base import PanelModel
from scripts.tune_trackers import LOAD_OHM, _case, _load_panel, _shaded, run_energy

CURVES = Path(__file__).resolve().parent.parent / "data" / "bench" / "tuning_20261225" / "curves"
# The static curves and the two-panel curve of the test set in run.sh.
STATIC = (
    "20261225-0156-2p-sweep-b90-before",
    "20261225T032904Z-probe-lamp-0-35",
    "20261225T033009Z-probe-lamp-0-25",
    "20261225T034408Z-ref57-lamp-0-59",
    "20261225T034447Z-ref57-lamp-0-35",
    "20261225T034525Z-ref57-lamp-0-25",
)
TWO_PANEL = STATIC[0]
# Light of the second half panel. The test set uses 0.35, 0.55 and 0.7.
FRACTIONS = (0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.8, 0.9)
LABELS = ("P&O", "Scan&Track", "PSO", "AEE", "Probe&Track")
PROBES = tuple(
    inspect.signature(mpp_sdk.ProbeAndTrack).parameters["probe_duties"].default,
)
# Duty limits of the trackers.
LOW, HIGH = 0.1, 0.9


def power_of_duty(panel: PanelModel):
    source = SimulatedSource(panel, SEPICConverter(), LOAD_OHM, initial_duty=0.5)

    def power(duty: float) -> float:
        source.write(duty)
        v, i = source.read()
        return v * i

    return power


def best_basin(duties: np.ndarray, power: np.ndarray) -> tuple[float, float, float]:
    """(best duty, low end, high end) of the hill around the best power.

    A hill ends at the lowest point before the power rises again by 2 % of the best.
    """
    top = int(np.argmax(power))
    ends = []
    for side in (-1, 1):
        low = k = top
        while 0 <= k + side < len(power):
            k += side
            if power[k] < power[low]:
                low = k
            elif power[k] > power[low] + 0.02 * power[top]:
                break
        else:
            low = k
        ends.append(float(duties[low]))
    return float(duties[top]), ends[0], ends[1]


def classify(panel: PanelModel) -> tuple[float, str]:
    """(best duty, what the probes find)."""
    power = power_of_duty(panel)
    duties = np.linspace(LOW, HIGH, 801)
    best, low, high = best_basin(duties, np.array([power(float(d)) for d in duties]))
    if not any(low <= p <= high for p in PROBES):
        return best, "no probe in it"
    chosen = max(PROBES, key=power)
    return best, "found" if low <= chosen <= high else "a probe in it, another reads more"


def first_search_steps(label: str, panel: PanelModel) -> int:
    """Control steps before the first search hands over to P&O. No noise."""
    spec = next(s for s in algorithm_specs(**BENCH_TUNING) if s.label == label)
    controller = spec.make(0.5)
    source = SimulatedSource(panel, SEPICConverter(), LOAD_OHM, initial_duty=0.5)
    for step in range(1, 200):
        duty = controller.step(*source.read())
        source.write(duty)
        if not any(getattr(controller, a, False) for a in ("scanning", "optimizing", "searching")):
            return step
    raise RuntimeError(f"{label} did not end its first search")


def end_power(label: str, panel: PanelModel, starts: tuple[float, ...] | None = None) -> float:
    """Power of the last second of a 15 s run, mean of both settling times, in percent."""
    case = _case(label, [panel])
    params = BENCH_TUNING["params"][label]
    starts = starts or ((0.35, 0.5, 0.7) if label == "P&O" else (0.5,))
    runs = [
        run_energy(label, params, case, d0, tau, seed)[1]
        for d0 in starts
        for seed, tau in enumerate((0.05, 0.1))
    ]
    return 100.0 * float(np.mean(runs))


def main() -> None:
    cases = [(name, _load_panel(CURVES / f"{name}.json")) for name in STATIC]
    cases += [(f"shade {f}", _shaded(CURVES / f"{TWO_PANEL}.json", f)) for f in FRACTIONS]

    print(
        "| Case | Best D | Probes | "
        + " | ".join(f"{n} end [%]" for n in LABELS)
        + f" | P&O from {PROBES[0]} end [%] |"
    )
    print("|---" * (4 + len(LABELS)) + "|")
    for name, panel in cases:
        best, verdict = classify(panel)
        ends = " | ".join(f"{end_power(n, panel):.1f}" for n in LABELS)
        # Control added after the run: is the probe needed, or only its first duty?
        low_start = end_power("P&O", panel, (PROBES[0],))
        print(f"| {name} | {best:.2f} | {verdict} | {ends} | {low_start:.1f} |")

    print("\n| Tracker | Steps of the first search |")
    print("|---|---|")
    for label in LABELS[1:]:
        steps = {first_search_steps(label, panel) for _, panel in cases}
        print(f"| {label} | {min(steps)} to {max(steps)} |")


if __name__ == "__main__":
    main()
