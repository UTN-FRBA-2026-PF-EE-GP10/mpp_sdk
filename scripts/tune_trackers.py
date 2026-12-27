"""Tune every tracker with the same budget, on simulated runs of measured curves.

Each tracker gets the same number of settings to try: the current defaults, then
random settings, then small changes around the best ones. The score is the mean
energy taken from the true maximum power, with sensor noise. A setting must also
stay near the peak: on the static single-peak curves, the last 5 s must average
96 % of the maximum, or the score is cut. Energy alone picks very large steps,
which ripple around the peak. The curves in ``--tune`` choose the settings. The
curves in ``--test`` only report them.

    uv run python scripts/tune_trackers.py --curves data/curves \
        --tune a.json b.json --test c.json d.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import mpp_sdk
from harness.common import BENCH_TUNING, algorithm_specs
from mpp_sdk.converters.sepic import SEPICConverter
from mpp_sdk.curves import library
from mpp_sdk.io.simulated import SimulatedSource
from mpp_sdk.models.base import PanelModel
from mpp_sdk.models.measured import MeasuredPanel
from mpp_sdk.models.string import PvString

# Fitted to real bench runs: the load seen by the converter and the loop period.
LOAD_OHM = 26.3
PERIOD_S = 0.105
NOISE_V = 0.2
NOISE_I = 0.001
TAUS_S = (0.05, 0.1)
STATIC_S = 15.0
PLATEAU_S = 12.0
LOCAL_D0 = (0.35, 0.5, 0.7)
SEARCH = ("Scan&Track", "PSO", "AEE", "Probe&Track")
# The ripple rule: see the module docstring.
STEADY_S = 5.0
STEADY_FLOOR = 0.96
STEADY_PENALTY = 5.0

# name -> (low, high) on a log scale, or a tuple of choices in a list.
_STEP = (0.002, 0.03)
_RESTART = {"restart_threshold": [0.05, 0.1, 0.15, 0.2, 0.3], "restart_samples": [2, 3, 5]}
SPACES: dict[str, dict] = {
    "P&O": {"step_size": _STEP},
    "Adaptive P&O": {"min_step": (0.001, 0.01), "max_step": (0.005, 0.05), "gain": (0.0005, 0.02)},
    "InCond": {"step_size": _STEP},
    "Fuzzy": {"max_step": _STEP, "e_scale": (0.02, 2.0), "de_scale": (0.02, 2.0)},
    "Scan&Track": {"scan_step": (0.02, 0.1), "track_step": _STEP, **_RESTART},
    "PSO": {
        "n_particles": [3, 4, 5, 6, 8],
        "inertia": (0.2, 0.9),
        "cognitive": (0.5, 2.5),
        "social": (0.5, 2.5),
        "max_iterations": [2, 3, 4, 6, 8],
        "track_step": _STEP,
        **_RESTART,
    },
    "AEE": {
        "track_step": _STEP,
        "memory_size": [2, 3, 4, 6],
        "evaporation": (0.4, 0.95),
        "margin": (0.01, 0.15),
        "min_gap": (0.04, 0.15),
        "accept": (0.9, 0.995),
        **_RESTART,
    },
    # The probe duties are part of the design, so they are not tuned.
    "Probe&Track": {"track_step": _STEP, **_RESTART},
}


@dataclass
class Case:
    name: str
    panels: list[PanelModel]  # one per plateau; one only for a static case
    pmax: list[float]
    single_peak: bool = False


class _Scaled(PanelModel):
    """A panel at a fraction of the light: the current scales, Voc stays."""

    def __init__(self, base: PanelModel, fraction: float) -> None:
        self._base = base
        self._fraction = fraction

    def current(self, voltage):
        return self._fraction * self._base.current(voltage)

    @property
    def open_circuit_voltage(self) -> float:
        return self._base.open_circuit_voltage

    @property
    def short_circuit_current(self) -> float:
        return self._fraction * self._base.short_circuit_current


def _load_panel(path: Path) -> MeasuredPanel:
    points = sorted(library.load(path).points)
    return MeasuredPanel.from_points(points, label=path.stem)


def _shaded(path: Path, light_b: float) -> PanelModel:
    """Two series panels made from one two-panel curve, the second one shaded."""
    points = sorted((v / 2, i) for v, i in library.load(path).points)
    half = MeasuredPanel.from_points(points, label="half")
    string = PvString([half, _Scaled(half, light_b)], samples=800)
    # The string solves its curve on each call, too slow for thousands of runs.
    return mpp_sdk.TabulatedPanel(string, n=1500)


def count_peaks(panel: PanelModel) -> int:
    """Maxima of P(V) that stand out by 2 % of the largest one."""
    v = np.linspace(0.0, panel.open_circuit_voltage, 2000)
    power = v * panel.current(v)
    drop = 0.02 * power.max()
    peaks, high, low, rising = 0, 0.0, 0.0, True
    for value in power:
        if rising:
            high = max(high, value)
            if value < high - drop:
                peaks, low, rising = peaks + 1, value, False
        else:
            low = min(low, value)
            if value > low + drop:
                high, rising = value, True
    return peaks


def _case(name: str, panels: list[PanelModel]) -> Case:
    single = len(panels) == 1 and count_peaks(panels[0]) == 1
    return Case(name, panels, [p.mpp(4001)[2] for p in panels], single)


def build_cases(args: argparse.Namespace, group: str) -> list[Case]:
    """The static curves, the made shade cases and the changing-light runs of one group."""
    root = Path(args.curves)
    curves = getattr(args, group)
    cases = [_case(name, [_load_panel(root / name)]) for name in curves]
    shade = getattr(args, f"{group}_shade")
    fractions = getattr(args, f"{group}_fractions")
    if shade:
        cases += [_case(f"shade {f}", [_shaded(root / shade, f)]) for f in fractions]
    for steps in getattr(args, f"{group}_steps"):
        names = steps.split(",")
        cases.append(_case("steps " + steps, [_load_panel(root / n) for n in names]))
    return cases


def run_energy(
    label: str, params: dict, case: Case, d0: float, tau_s: float, seed: int
) -> tuple[float, float, float]:
    """Energy, last-second and last-5-s power of one run, as fractions of the maximum."""
    bench = {k: v for k, v in BENCH_TUNING.items() if k != "params"}
    specs = algorithm_specs(**bench, pso_seed=seed, params={label: params})
    controller = next(s for s in specs if s.label == label).make(d0)
    seconds = STATIC_S if len(case.panels) == 1 else PLATEAU_S * len(case.panels)
    per_panel = seconds / len(case.panels)
    converter = SEPICConverter()
    sources = [
        mpp_sdk.BenchLikeSource(
            SimulatedSource(panel, converter, LOAD_OHM, initial_duty=d0),
            sample_period_s=0.1,
            settle_tau_s=tau_s,
            exchange_period_s=PERIOD_S,
            v_step=1e-3,
            i_step=1e-3,
        )
        for panel in case.panels
    ]
    noise = np.random.default_rng(seed)
    steps = int(seconds / PERIOD_S)
    duty = d0
    active = -1
    ratios = np.empty(steps)
    for k in range(steps):
        index = min(int(k * PERIOD_S / per_panel), len(case.panels) - 1)
        if index != active:
            active = index
            sources[index].write(duty)
        source = sources[index]
        v, i = source.read()
        ratios[k] = v * i / case.pmax[index]
        duty = controller.step(
            max(0.0, v + noise.normal(0.0, NOISE_V)), max(0.0, i + noise.normal(0.0, NOISE_I))
        )
        source.write(duty)
    tail, steady = int(1.0 / PERIOD_S), int(STEADY_S / PERIOD_S)
    return float(ratios.mean()), float(ratios[-tail:].mean()), float(ratios[-steady:].mean())


def evaluate(job: tuple[str, dict, list[Case], int]) -> dict:
    """Mean scores of one setting. Static and changing light weigh the same."""
    label, params, cases, noise_seeds = job
    starts = (0.5,) if label in SEARCH else LOCAL_D0
    groups: dict[bool, list[tuple[float, float, float]]] = {True: [], False: []}
    steady: list[float] = []
    for case in cases:
        static = len(case.panels) == 1
        for d0 in starts if static else (0.5,):
            for seed in range(noise_seeds):
                tau = TAUS_S[seed % len(TAUS_S)]
                result = run_energy(label, params, case, d0, tau, seed)
                groups[static].append(result)
                if case.single_peak:
                    steady.append(result[2])
    means = [np.mean(runs, axis=0) for runs in groups.values() if runs]
    energy, end, _ = np.mean(means, axis=0)
    worst = min(run[1] for runs in groups.values() for run in runs)
    held = float(np.mean(steady)) if steady else 1.0
    score = float(energy) - STEADY_PENALTY * max(0.0, STEADY_FLOOR - held)
    return {
        "energy": float(energy),
        "end": float(end),
        "worst_end": float(worst),
        "steady": held,
        "score": score,
    }


def _draw(space: dict, rng: random.Random) -> dict:
    out: dict = {}
    for name, spec in space.items():
        if isinstance(spec, list):
            out[name] = rng.choice(spec)
        else:
            low, high = spec
            out[name] = round(math.exp(rng.uniform(math.log(low), math.log(high))), 5)
    return out


def _nudge(space: dict, base: dict, rng: random.Random) -> dict:
    """A setting close to `base`: the search around the best ones."""
    out = dict(base)
    for name, spec in space.items():
        if name not in base or rng.random() < 0.5:
            continue
        if isinstance(spec, list):
            at = spec.index(base[name])
            out[name] = spec[max(0, min(len(spec) - 1, at + rng.choice((-1, 1))))]
        else:
            low, high = spec
            out[name] = round(min(high, max(low, base[name] * math.exp(rng.gauss(0.0, 0.2)))), 5)
    return out


def _valid(params: dict) -> bool:
    return params.get("min_step", 0.0) <= params.get("max_step", math.inf)


def tune(label: str, cases: list[Case], args: argparse.Namespace, pool) -> tuple[dict, dict, dict]:
    """(best settings, their tune score, the score of the current defaults)."""
    space = SPACES[label]
    rng = random.Random(f"{args.seed}-{label}")
    tried: list[tuple[dict, dict]] = []

    def run(settings: list[dict]) -> None:
        jobs = [(label, p, cases, args.noise_seeds) for p in settings]
        tried.extend(zip(settings, pool.map(evaluate, jobs), strict=True))

    def fill(count: int, make) -> list[dict]:
        out: list[dict] = []
        while len(out) < count:
            params = make()
            if _valid(params):
                out.append(params)
        return out

    wide = args.budget * 3 // 4
    run([{}, *fill(wide - 1, lambda: _draw(space, rng))])
    best = sorted(tried, key=lambda t: -t[1]["score"])[:5]
    # The defaults ({}) have no values to change around.
    bases = [p for p, _ in best if p] or [_draw(space, rng)]
    run(fill(args.budget - wide, lambda: _nudge(space, rng.choice(bases), rng)))
    params, score = max(tried, key=lambda t: t[1]["score"])
    return params, score, tried[0][1]


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--curves", default="data/curves", help="directory of the curve files")
    for group in ("tune", "test"):
        dash = f"--{group}"
        parser.add_argument(dash, nargs="+", required=True, help=f"curve files of the {group} set")
        parser.add_argument(f"{dash}-shade", help="two-panel curve to make shade cases from")
        parser.add_argument(f"{dash}-fractions", nargs="*", type=float, default=[])
        parser.add_argument(
            f"{dash}-steps",
            nargs="*",
            default=[],
            help="curve files joined by commas: one changing-light run",
        )
    parser.add_argument("--budget", type=int, default=240, help="settings tried per tracker")
    parser.add_argument("--noise-seeds", type=int, default=2)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=None)
    parser.add_argument("--only", nargs="*", choices=list(SPACES), help="trackers to tune")
    parser.add_argument("--out", type=Path, help="write the result as JSON")
    args = parser.parse_args()

    tune_cases = build_cases(args, "tune")
    test_cases = build_cases(args, "test")
    result: dict = {"args": {k: str(v) for k, v in vars(args).items()}, "trackers": {}}
    names = ("energy", "end", "worst end", "steady")
    print(f"{'tracker':13} {'set':5}", *(f"{n:>15}" for n in names))
    print(" " * 19, *(f"{'default tuned':>15}" for _ in names))
    with ProcessPoolExecutor(args.jobs) as pool:
        for label in args.only or SPACES:
            params, tuned, default = tune(label, tune_cases, args, pool)
            jobs = [(label, p, test_cases, args.noise_seeds) for p in ({}, params)]
            test_default, test_tuned = pool.map(evaluate, jobs)
            rows = {"tune": (default, tuned), "test": (test_default, test_tuned)}
            for name, (old, new) in rows.items():
                cells = " ".join(
                    f"{100 * old[k]:7.1f} {100 * new[k]:7.1f}"
                    for k in ("energy", "end", "worst_end", "steady")
                )
                print(f"{label:13} {name:5} {cells}", flush=True)
            print(f"{'':13} {params}", flush=True)
            result["trackers"][label] = {
                "params": params,
                "tune": {"default": default, "tuned": tuned},
                "test": {"default": test_default, "tuned": test_tuned},
            }
    if args.out:
        args.out.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
