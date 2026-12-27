"""How much the bench conclusions depend on choices the bench did not vary. Simulation only.

Four questions, on the measured two-panel curves and with the frozen settings:

* baseline: does P&O that starts near open circuit remove the need for a global search?
* start: does the start duty decide whether a local tracker wins?
* wait: how much of a global tracker's result comes from its settle wait, its tracking step
  and the settling time of the converter?
* current: does cutting the current to whole mA leave trackers stuck after the light changes?

The plant is the one of ``scripts/shade_sim.py``, so its limits apply here too.

Usage::

    uv run python scripts/sensitivity_sim.py [--out-dir docs/results]
"""

from __future__ import annotations

import argparse
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

import mpp_sdk
from harness.common import BENCH_TUNING, algorithm_specs
from mpp_sdk.algorithms import explore_exploit
from mpp_sdk.curves import library
from mpp_sdk.io.simulated import SimulatedSource
from mpp_sdk.models.measured import MeasuredPanel
from scripts.shade_sim import (
    CLEAR,
    SHADED,
    Scenario,
    _FittedSepic,
    _Switch,
    bench_case,
    fit_load,
    roster,
    run,
    scenarios,
    tracker,
)
from scripts.tune_trackers import LOCAL_D0, NOISE_I, NOISE_V, PERIOD_S, SEARCH, TAUS_S

ROOT = Path(__file__).resolve().parent.parent
LAMP = ROOT / "data" / "bench" / "tuning_20261225" / "curves"
# Sweeps of the shaded pair at lamp settings 0.59, 0.35 and 0.25.
LAMP_SWEEPS = {
    59: "20261225T034408Z-ref57-lamp-0-59.json",
    35: "20261225T034447Z-ref57-lamp-0-35.json",
    25: "20261225T034525Z-ref57-lamp-0-25.json",
}
MIN_DUTY = 0.1  # as in algorithm_specs
STATIC_S = 15.0
SEGMENT_S = 12.0
STARTS = (0.10, 0.12, 0.15, 0.20, 0.25, 0.35, 0.50, 0.70, 0.80, 0.90)
SEEDS = tuple(range(10))
TAUS_WAIT = (0.005, 0.015, 0.035, 0.1)


class _WaitAfterJump:
    """Give any tracker AEE's rule: after a large duty step, ignore one reading."""

    def __init__(self, inner, start: float):
        self.inner, self.duty, self.wait = inner, start, False

    def step(self, voltage: float, current: float) -> float:
        if self.wait:
            self.wait = False
            return self.duty
        duty = self.inner.step(voltage, current)
        self.wait = abs(duty - self.duty) > explore_exploit._BIG_JUMP
        self.duty = duty
        return duty


def _controller(label: str, start: float, seed: int, variant: str):
    params = {name: dict(value) for name, value in BENCH_TUNING["params"].items()}
    if variant == "same step":
        for name in ("Scan&Track", "PSO"):
            params[name]["track_step"] = params["AEE"]["track_step"]
    specs = algorithm_specs(**{**BENCH_TUNING, "params": params}, pso_seed=seed)
    controller = next(s for s in specs if s.label == label).make(start)
    if variant == "all wait" and label != "AEE":
        return _WaitAfterJump(controller, start)
    return controller


def _run(case, controller, start, seed, load, tau, current, noise_i):
    panels = [panel for _, panel in case.segments]
    best = [panel.mpp(4001)[2] for panel in panels]
    switch = _Switch(panels[0])
    source = mpp_sdk.BenchLikeSource(
        SimulatedSource(switch, _FittedSepic(*load), 1.0, initial_duty=start),
        sample_period_s=0.1,
        settle_tau_s=tau,
        exchange_period_s=PERIOD_S,
        v_step=1e-3,
        i_step=1e-9,  # the current is quantised below, after the noise
    )
    noise = np.random.default_rng(seed)
    per_segment = int(case.segment_s / PERIOD_S)
    steps = per_segment * len(panels)
    power, pmax, duties = np.empty(steps), np.empty(steps), np.empty(steps)
    duty = start
    for k in range(steps):
        v, i = source.read()
        power[k], pmax[k], duties[k] = v * i, best[k // per_segment], duty
        measured = max(0.0, i + noise.normal(0.0, noise_i))
        if current == "cut to 1 mA":
            measured = math.floor(measured * 1000.0) / 1000.0
        elif current == "rounded to 1 mA":
            measured = round(measured * 1000.0) / 1000.0
        duty = controller.step(max(0.0, v + noise.normal(0.0, NOISE_V)), measured)
        switch.panel = panels[min((k + 1) // per_segment, len(panels) - 1)]
        source.write(duty)
    tail = int(per_segment * 0.3)
    ends = range(per_segment, steps + 1, per_segment)
    kept = [float(np.mean(power[e - tail : e]) / best[n]) for n, e in enumerate(ends)]
    stuck = [float(np.mean(duties[e - tail : e])) <= MIN_DUTY + 0.02 for e in ends]
    return float(power.sum() / pmax.sum()), kept, stuck


def _job(job):
    case, label, start, seed, load, variant, tau, current, noise_i = job
    if variant == "AEE no wait":
        explore_exploit._BIG_JUMP = 10.0
    try:
        controller = _controller(label, start, seed, variant)
        energy, kept, stuck = _run(case, controller, start, seed, load, tau, current, noise_i)
    finally:
        explore_exploit._BIG_JUMP = 0.1
    return (case.key, label, start, variant, tau, current, noise_i), energy, kept, stuck


def _collect(pool, jobs):
    grouped: dict[tuple, list] = {}
    for key, energy, kept, stuck in pool.map(_job, jobs, chunksize=4):
        grouped.setdefault(key, []).append((energy, kept, stuck))
    return grouped


def _labels(published_only: bool) -> list[str]:
    return [s.label for s in roster(published_only=published_only)]


def _search(published_only: bool) -> list[str]:
    """The global trackers of this run."""
    return [label for label in SEARCH if label in _labels(published_only)]


def baseline_study(pool, load, published_only: bool = False) -> list[str]:
    """P&O from the lowest duty, which is near open circuit, against the global trackers."""
    cases = [bench_case(), *scenarios()]
    rows = (("P&O", MIN_DUTY), *((label, 0.5) for label in _search(published_only)))
    lines = [
        "## Baseline: P&O from near open circuit",
        "",
        "Energy harvested (%), mean of 5 noise seeds, the plant of `scripts/shade_sim.py`.",
        "P&O starts at the lowest duty (0.10). The global trackers start at 0.50.",
        "The low-voltage case uses a made curve (see [the shade cases](shade_sim.md)).",
        "",
        "| Case | " + " | ".join(f"{label} from {start:.2f}" for label, start in rows) + " |",
        "| --- |" + " ---: |" * len(rows),
    ]
    for case in cases:
        cells = []
        for label, start in rows:
            energy = [
                run(case, tracker(label, start, seed), start, seed, load)["energy"]
                for seed in SEEDS[:5]
            ]
            cells.append(f"{100 * np.mean(energy):.1f}")
        lines.append(f"| {case.title} | " + " | ".join(cells) + " |")
    return lines


def start_study(pool, load, published_only: bool = False) -> list[str]:
    cases = [
        Scenario("B57", "shaded", [("B57", MeasuredPanel(library.load(SHADED)))], STATIC_S),
        Scenario("B90", "clear", [("B90", MeasuredPanel(library.load(CLEAR)))], STATIC_S),
    ]
    jobs = [
        (case, label, start, seed, load, "frozen", TAUS_S[seed % 2], "rounded to 1 mA", NOISE_I)
        for case in cases
        for label in _labels(published_only)
        for start in STARTS
        for seed in SEEDS[:5]
    ]
    grouped = _collect(pool, jobs)
    lines = [
        "## Start duty",
        "",
        "Energy harvested (%), 15 s static runs, median of 5 noise seeds.",
    ]
    for case in cases:
        lines += ["", f"### {case.title.capitalize()} pair", ""]
        lines.append("| Tracker | " + " | ".join(f"{s:.2f}" for s in STARTS) + " |")
        lines.append("| --- |" + " ---: |" * len(STARTS))
        for label in _labels(published_only):
            cells = []
            for start in STARTS:
                key = (case.key, label, start, "frozen")
                rows = [v for k, v in grouped.items() if k[:4] == key]
                cells.append(f"{100 * np.median([e for row in rows for e, _, _ in row]):.0f}")
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return lines


def wait_study(pool, load, published_only: bool = False) -> list[str]:
    cases = [
        Scenario("B57", "Static shade", [("B57", MeasuredPanel(library.load(SHADED)))], STATIC_S),
        next(s for s in scenarios() if s.key == "changing"),
    ]
    variants = ("frozen", "AEE no wait", "all wait", "same step")
    jobs = [
        (case, label, 0.5, seed, load, variant, tau, "rounded to 1 mA", NOISE_I)
        for case in cases
        for label in _search(published_only)
        for variant in variants
        for tau in TAUS_WAIT
        for seed in SEEDS
    ]
    grouped = _collect(pool, jobs)
    lines = [
        "## Settle wait, tracking step and settling time",
        "",
        "Energy harvested (%), global trackers, start duty 0.5, median of 10 noise seeds.",
        "`AEE no wait` removes AEE's extra reading after a large step. `all wait` gives the",
        "same rule to Scan&Track and PSO. `same step` gives them AEE's tracking step.",
    ]
    for case in cases:
        lines += ["", f"### {case.title}", ""]
        lines.append(
            "| Tracker | Variant | "
            + " | ".join(f"tau {1000 * t:.0f} ms" for t in TAUS_WAIT)
            + " |"
        )
        lines.append("| --- | --- |" + " ---: |" * len(TAUS_WAIT))
        for label in _search(published_only):
            for variant in variants:
                if (variant == "AEE no wait") != (label == "AEE") and variant != "frozen":
                    continue
                cells = []
                for tau in TAUS_WAIT:
                    rows = grouped[(case.key, label, 0.5, variant, tau, "rounded to 1 mA", NOISE_I)]
                    cells.append(f"{100 * np.median([e for e, _, _ in rows]):.1f}")
                lines.append(f"| {label} | {variant} | " + " | ".join(cells) + " |")
    return lines


def current_study(pool, load, published_only: bool = False) -> list[str]:
    sweeps = {
        level: MeasuredPanel(library.load(LAMP / name)) for level, name in LAMP_SWEEPS.items()
    }
    order = (59, 35, 59, 25, 59)
    case = Scenario("lamp", "Lamp steps", [(str(n), sweeps[n]) for n in order], SEGMENT_S)
    modes = ("cut to 1 mA", "rounded to 1 mA", "not quantised")
    noises = (0.0002, 0.001)
    jobs = [
        (case, label, start, seed, load, "frozen", TAUS_S[seed % 2], mode, noise_i)
        for label in _labels(published_only)
        for start in ((0.5,) if label in SEARCH else LOCAL_D0)
        for mode in modes
        for noise_i in noises
        for seed in SEEDS
    ]
    grouped = _collect(pool, jobs)
    lines = [
        "## Current resolution",
        "",
        "Shaded pair, lamp 59, 35, 59, 25, 59 %, 12 s each. `stuck` counts the returns to 59 %",
        f"that end at the duty floor ({MIN_DUTY}). `energy` is the median over runs, in %.",
    ]
    for noise_i in noises:
        lines += ["", f"### Current noise {1000 * noise_i:.1f} mA", ""]
        lines.append("| Tracker | " + " | ".join(f"{m}: stuck, energy" for m in modes) + " |")
        lines.append("| --- |" + " ---: |" * len(modes))
        for label in _labels(published_only):
            cells = []
            for mode in modes:
                rows = [
                    row
                    for key, value in grouped.items()
                    if key[1] == label and key[5] == mode and key[6] == noise_i
                    for row in value
                ]
                returns = sum(stuck[2] + stuck[4] for _, _, stuck in rows)
                energy = 100 * np.median([e for e, _, _ in rows])
                cells.append(f"{returns} of {2 * len(rows)}, {energy:.1f}")
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    published = ROOT / "docs" / "results"
    parser.add_argument("--out-dir", type=Path, default=published)
    args = parser.parse_args()
    # Other documents quote the published page: a newer tracker goes to another folder.
    published_only = args.out_dir.resolve() == published
    args.out_dir.mkdir(parents=True, exist_ok=True)
    load = fit_load()
    lines = [
        "# Sensitivity checks (simulation)",
        "",
        "Generated by `scripts/sensitivity_sim.py`. These are simulations on the measured",
        "curves, with the settings frozen before the bench comparison. They are not bench results.",
    ]
    with ProcessPoolExecutor() as pool:
        for study in (baseline_study, start_study, wait_study, current_study):
            print(f"running {study.__name__}", file=sys.stderr, flush=True)
            lines += ["", *study(pool, load, published_only)]
    (args.out_dir / "sensitivity.md").write_text("\n".join(lines) + "\n")
    print(args.out_dir / "sensitivity.md")


if __name__ == "__main__":
    main()
