"""Simulated shade cases from the measured two-panel curves, for all trackers of the harness.

The bench cannot change the shade during a run, so these cases exist only in simulation.
Trackers use the frozen ``BENCH_TUNING`` settings. The plant is the bench-like one of
``scripts/tune_trackers.py``, but its load depends on the duty, fitted to the bench runs.

Usage::

    uv run python scripts/shade_sim.py [--out-dir docs/results]
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import NamedTuple

import numpy as np

import mpp_sdk
from harness.common import BENCH_TUNING, algorithm_specs, warn_untuned
from mpp_sdk.converters.sepic import SEPICConverter
from mpp_sdk.curves import library
from mpp_sdk.io.simulated import SimulatedSource
from mpp_sdk.models.base import PanelModel
from mpp_sdk.models.measured import MeasuredPanel
from mpp_sdk.runs import library as run_library
from scripts.tune_trackers import (
    LOAD_OHM,
    LOCAL_D0,
    NOISE_I,
    NOISE_V,
    PERIOD_S,
    SEARCH,
    TAUS_S,
    _shaded,
    count_peaks,
)

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "bench" / "two_panels_50R_20261226_comparison"
# The first static sweep of each block.
CLEAR = DATA / "curve_20261226_0018_2p_sweep_b90_before.json"  # panel B at 90 degrees
SHADED = DATA / "curve_20261226_0018_2p_sweep_b57_before.json"  # panel B at 57 degrees

# Fixed scenario choices.
CHANGING_SEGMENT_S = 12.0  # as the changing-light runs of the session
STATIC_S = 15.0  # as the static runs of the session
# Two more starts on the high-voltage side, away from the winning peak of the made curve.
LOW_PEAK_STARTS = (0.10, 0.12, *LOCAL_D0)
LOW_PEAK_LIGHT_B = 0.3  # current of the second half panel, as a fraction of the first
SEEDS = (0, 1, 2, 3, 4)  # sensor noise and PSO
FIGURE_START = 0.5
FIGURE_SEED = 0
TAIL_FRACTION = 0.3  # "power kept" window, as in the session metrics
# Load fit: the median per duty bin. Fitted on the 90 degree static runs only,
# so that the 57 degree runs are left for the check.
LOAD_BINS = (0.095, 0.11, 0.13, 0.15, 0.17, 0.19, 0.21, 0.23, 0.26, 0.3,
             0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.7, 0.9)  # fmt: skip


class Scenario(NamedTuple):
    key: str
    title: str
    segments: list[tuple[str, PanelModel]]  # equal length, in time order
    segment_s: float
    local_starts: tuple[float, ...] = LOCAL_D0


def fit_load() -> tuple[np.ndarray, np.ndarray]:
    """(duty, ohm) points of the load the converter shows, from the bench runs.

    ``R_load = V/I * (D/(1-D))^2``. A sample counts when the duty was nearly still.
    """
    duties, loads = [], []
    for path in sorted(DATA.glob("run_*_b90_*.json")):
        samples = run_library.load(path).samples
        for before, held, now in zip(samples, samples[1:], samples[2:], strict=False):
            d = held.duty  # in force while `now` was measured
            if abs(before.duty - d) < 0.02 and now.current > 0.005 and now.voltage > 1.0:
                duties.append(d)
                loads.append(now.voltage / now.current * (d / (1.0 - d)) ** 2)
    d, r = np.array(duties), np.array(loads)
    bins = [(d >= lo) & (d < hi) for lo, hi in zip(LOAD_BINS, LOAD_BINS[1:], strict=False)]
    return (
        np.array([np.median(d[m]) for m in bins if m.any()]),
        np.array([np.median(r[m]) for m in bins if m.any()]),
    )


class _FittedSepic(SEPICConverter):
    """Ideal SEPIC whose load depends on the duty. It ignores the fixed load argument."""

    def __init__(self, duties: np.ndarray, loads: np.ndarray) -> None:
        super().__init__()
        self._duties, self._loads = duties, loads

    def reflected_resistance(self, duty: float, load_resistance: float) -> float:
        load = float(np.interp(self.clamp(duty), self._duties, self._loads))
        return super().reflected_resistance(duty, load)


class _Switch(PanelModel):
    """The panel of the current segment, so one source keeps its state across a change."""

    def __init__(self, panel: PanelModel) -> None:
        self.panel = panel

    def current(self, voltage):
        return self.panel.current(voltage)

    @property
    def open_circuit_voltage(self) -> float:
        return self.panel.open_circuit_voltage

    @property
    def short_circuit_current(self) -> float:
        return self.panel.short_circuit_current


def scenarios() -> list[Scenario]:
    clear = MeasuredPanel(library.load(CLEAR))
    shaded = MeasuredPanel(library.load(SHADED))
    first = [("B90", clear), ("B57", shaded)] * 2
    reverse = [("B57", shaded), ("B90", clear)] * 2
    low = [("made", _shaded(CLEAR, LOW_PEAK_LIGHT_B))]
    return [
        Scenario("changing", "Changing shade, clear first", first, CHANGING_SEGMENT_S),
        Scenario("reversed", "Changing shade, shaded first", reverse, CHANGING_SEGMENT_S),
        Scenario("low_peak", "Low-voltage peak is the best", low, STATIC_S, LOW_PEAK_STARTS),
    ]


def bench_case() -> Scenario:
    """The static 57 degree runs of the bench, in simulation."""
    shaded = MeasuredPanel(library.load(SHADED))
    return Scenario("static57", "Static 57 degrees", [("B57", shaded)], STATIC_S)


def on_best_peak(panel: PanelModel, voltage: float) -> bool | None:
    """Is `voltage` on the side of the best peak? None when the curve has one peak."""
    if count_peaks(panel) == 1:
        return None
    (low_v, low_p), (high_v, high_p) = peaks(panel)
    v = np.linspace(low_v, high_v, 2000)
    valley = v[np.argmin(v * panel.current(v))]
    return bool((voltage < valley) == (low_p > high_p))


def run(
    scenario: Scenario,
    controller,
    start: float,
    seed: int,
    load: tuple[np.ndarray, np.ndarray],
    noise_v: float = NOISE_V,
    noise_i: float = NOISE_I,
) -> dict:
    """One closed-loop run: the traces and the scores. `load` is (duty, ohm) points."""
    panels = [panel for _, panel in scenario.segments]
    best = [panel.mpp(4001)[2] for panel in panels]
    switch = _Switch(panels[0])
    source = mpp_sdk.BenchLikeSource(
        SimulatedSource(switch, _FittedSepic(*load), 1.0, initial_duty=start),
        sample_period_s=0.1,
        settle_tau_s=TAUS_S[seed % len(TAUS_S)],
        exchange_period_s=PERIOD_S,
        v_step=1e-3,
        i_step=1e-3,
    )
    noise = np.random.default_rng(seed)
    per_segment = int(scenario.segment_s / PERIOD_S)
    steps = per_segment * len(panels)
    power, volts, pmax = np.empty(steps), np.empty(steps), np.empty(steps)
    for k in range(steps):
        v, i = source.read()
        volts[k], power[k], pmax[k] = v, v * i, best[k // per_segment]
        duty = controller.step(
            max(0.0, v + noise.normal(0.0, noise_v)), max(0.0, i + noise.normal(0.0, noise_i))
        )
        switch.panel = panels[min((k + 1) // per_segment, len(panels) - 1)]
        source.write(duty)
    tail = int(per_segment * TAIL_FRACTION)
    kept, hits = [], []
    for n, end in enumerate(range(per_segment, steps + 1, per_segment)):
        kept.append(float(np.mean(power[end - tail : end]) / best[n]))
        hits.append(on_best_peak(panels[n], float(np.mean(volts[end - tail : end]))))
    energy = float(power.sum() / pmax.sum())
    return {"power": power, "pmax": pmax, "energy": energy, "kept": kept, "hits": hits}


def roster(*, seed: int | None = None, published_only: bool = False) -> list:
    """The trackers to simulate. The published folder keeps the roster of its tables."""
    extra = {} if seed is None else {"pso_seed": seed}
    specs = algorithm_specs(**BENCH_TUNING, **extra)
    return [s for s in specs if not published_only or s.label in PUBLISHED]


def tracker(label: str, start: float, seed: int):
    """A new controller with the frozen settings."""
    return next(s for s in roster(seed=seed) if s.label == label).make(start)


def evaluate(
    cases: list[Scenario],
    load: tuple[np.ndarray, np.ndarray],
    seeds: tuple[int, ...] = SEEDS,
    published_only: bool = False,
) -> list[dict]:
    """One row per run and segment. Global trackers use one start duty."""
    rows = []
    for case in cases:
        for spec in roster(published_only=published_only):
            for start in (0.5,) if spec.label in SEARCH else case.local_starts:
                for seed in seeds:
                    controller = tracker(spec.label, start, seed)
                    result = run(case, controller, start, seed, load)
                    for n, (curve, _) in enumerate(case.segments):
                        rows.append(
                            {
                                "scenario": case.key,
                                "algorithm": spec.label,
                                "start_duty": start,
                                "seed": seed,
                                "segment": n + 1,
                                "curve": curve,
                                "power_kept_pct": round(100 * result["kept"][n], 2),
                                "peak_hit": ""
                                if result["hits"][n] is None
                                else int(result["hits"][n]),
                                "run_energy_pct": round(100 * result["energy"], 2),
                            }
                        )
    return rows


def table(case: Scenario, rows: list[dict]) -> list[str]:
    """Markdown table of one scenario: means over start duties and seeds."""
    heads = [f"{n + 1}: {curve}" for n, (curve, _) in enumerate(case.segments)]
    lines = [
        "| Tracker | Runs | Energy [%] | "
        + " | ".join(f"Kept {h} [%] (hits)" for h in heads)
        + " |",
        "|---" * (3 + len(heads)) + "|",
    ]
    mine = [r for r in rows if r["scenario"] == case.key]
    for label in dict.fromkeys(r["algorithm"] for r in mine):
        runs = [r for r in mine if r["algorithm"] == label]
        cells = []
        for n in range(len(case.segments)):
            seg = [r for r in runs if r["segment"] == n + 1]
            kept = np.mean([r["power_kept_pct"] for r in seg])
            hits = [r["peak_hit"] for r in seg if r["peak_hit"] != ""]
            cells.append(f"{kept:.1f}" + (f" ({sum(hits)}/{len(hits)})" if hits else ""))
        energy = np.mean([r["run_energy_pct"] for r in runs])
        count = len(runs) // len(case.segments)
        lines.append(f"| {label} | {count} | {energy:.1f} | " + " | ".join(cells) + " |")
    return lines


def peaks(panel: PanelModel) -> list[tuple[float, float]]:
    """(V, P) of the best point below and above half of the open-circuit voltage."""
    v = np.linspace(0.0, panel.open_circuit_voltage, 4001)
    p = v * panel.current(v)
    half = len(v) // 2
    return [(float(v[k]), float(p[k])) for k in (p[:half].argmax(), half + p[half:].argmax())]


def plot(
    case: Scenario,
    load: tuple[np.ndarray, np.ndarray],
    path: Path,
    published_only: bool = False,
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    specs = roster(published_only=published_only)
    fig, axes = plt.subplots(len(specs), 1, figsize=(9, 11), sharex=True, sharey=True)
    for ax, spec in zip(axes, specs, strict=True):
        controller = tracker(spec.label, FIGURE_START, FIGURE_SEED)
        result = run(case, controller, FIGURE_START, FIGURE_SEED, load)
        t = np.arange(len(result["power"])) * PERIOD_S
        ax.plot(t, result["pmax"], "k--", lw=1, label="best power")
        ax.plot(t, result["power"], color=spec.color, lw=1.3)
        ax.set_title(
            f"{spec.label}: {100 * result['energy']:.1f} % of the energy", fontsize=9, loc="left"
        )
        ax.set_ylabel("P [W]")
        ax.grid(True, alpha=0.3)
    axes[0].set_ylim(bottom=0)
    axes[0].legend(fontsize=8, loc="lower right")
    axes[-1].set_xlabel("Time [s]")
    fig.suptitle(f"{case.title}\nsimulation, start duty {FIGURE_START}, seed {FIGURE_SEED}")
    fig.tight_layout()
    fig.savefig(path, dpi=110, metadata={"Software": None})
    plt.close(fig)


def bench_check(load: tuple[np.ndarray, np.ndarray], published_only: bool = False) -> list[str]:
    """Table: the static 57 degree runs on the bench against the same case in simulation."""
    case = bench_case()
    panel = case.segments[0][1]
    with (DATA / "metrics.csv").open() as handle:
        bench = [r for r in csv.DictReader(handle) if r["block"].endswith("b57")]
    bench = [r for r in bench if r["status"] == "ok"]
    constant = (np.array([0.0, 1.0]), np.array([LOAD_OHM, LOAD_OHM]))
    sims = [evaluate([case], fit, published_only=published_only) for fit in (load, constant)]
    lines = [
        "| Tracker | Bench kept [%] (hits) | Sim, fitted load | Sim, constant load |",
        "|---|---|---|---|",
    ]
    for spec in roster(published_only=published_only):
        files = [r["run_id"] for r in bench if r["algorithm"] == spec.label]
        hits = 0
        for name in files:
            samples = run_library.load(DATA / f"{name}.json").samples
            tail = samples[-int(len(samples) * TAIL_FRACTION) :]
            hits += bool(on_best_peak(panel, float(np.mean([s.voltage for s in tail]))))
        kept = [float(r["eta_ss_pct"]) for r in bench if r["algorithm"] == spec.label]
        # A tracker that is newer than the session has no bench runs.
        cells = [f"{np.median(kept):.1f} ({hits}/{len(files)})" if files else "not run"]
        for rows in sims:
            mine = [r for r in rows if r["algorithm"] == spec.label]
            median = np.median([r["power_kept_pct"] for r in mine])
            cells.append(f"{median:.1f} ({sum(r['peak_hit'] for r in mine)}/{len(mine)})")
        lines.append(f"| {spec.label} | " + " | ".join(cells) + " |")
    return lines


def aee_checks(cases: list[Scenario], load: tuple[np.ndarray, np.ndarray]) -> list[str]:
    """Page lines: how much AEE moves with the load, its track step and the sensor noise."""
    _, reverse, low = cases
    changing = cases[0]

    frozen = BENCH_TUNING["params"]["AEE"]

    def mean(case, fit=load, change=None, **noise) -> tuple[float, float]:
        """(energy, kept) of AEE in percent, mean of the seeds. `change` replaces settings."""
        runs = []
        for seed in SEEDS:
            controller = mpp_sdk.AntExploreExploit(
                initial_duty=0.5, min_duty=0.1, max_duty=0.9, **{**frozen, **(change or {})}
            )
            runs.append(run(case, controller, 0.5, seed, fit, **noise))
        return (
            100 * float(np.mean([r["energy"] for r in runs])),
            100 * float(np.mean([r["kept"] for r in runs])),
        )

    scaled = [(load[0], load[1] * factor) for factor in (0.9, 1.0, 1.1)]
    energy = [mean(changing, fit)[0] for fit in scaled]
    kept = [mean(low, fit)[1] for fit in scaled]
    wide = 2 * frozen["track_step"]
    changes = ({}, {"track_step": wide}, {"restart_threshold": 0.15})
    quiet = mean(low, noise_v=0.0, noise_i=0.0)[0]
    table_rows = []
    for name, case in (("Low-voltage peak", low), ("Shaded first", reverse)):
        cells = [f"{mean(case, change=change)[0]:.1f}" for change in changes]
        cells.append(f"{quiet:.1f}" if case is low else "-")
        table_rows.append(f"| {name} | " + " | ".join(cells) + " |")
    return [
        "- Differences of a few percent between the global trackers are within the model",
        "  uncertainty. For AEE it is more: with the load scaled by 0.9 to 1.1 it gets",
        f"  {min(energy):.0f} to {max(energy):.0f} % of the energy (clear first),",
        f"  and keeps {min(kept):.0f} to {max(kept):.0f} % in the low-voltage case.",
        f"- The load fit has no points between duty {load[0][1]:.3f} and {load[0][2]:.3f}.",
        "",
        "## Why AEE is weak in some cases",
        "",
        "The main measured cause is the small `track_step`"
        f" ({frozen['track_step']}) with sensor noise.",
        "In a trace, AEE started no new search when the light rose: P&O walked to the new peak.",
        "A lower `restart_threshold` alone did not fix the result.",
        "Measured in this simulation (AEE, mean energy of the seeds):",
        "",
        f"| Case | Frozen settings | `track_step` {wide:.4f} | `restart_threshold` 0.15 "
        "| No sensor noise |",
        "|---|---|---|---|---|",
        *table_rows,
        "",
        "These are checks only. The frozen settings are unchanged.",
    ]


def report(cases: list[Scenario], rows: list[dict], load: tuple[np.ndarray, np.ndarray]) -> str:
    changing, reverse, low = cases
    (lv, lp), (hv, hp) = peaks(low.segments[0][1])
    measured = []
    for name, panel in changing.segments[:2]:
        (a, pa), (b, pb) = peaks(panel)
        if count_peaks(panel) == 1:
            v, p = max(peaks(panel), key=lambda point: point[1])
            measured.append(f"{name}: one peak, {p:.2f} W at {v:.1f} V")
        else:
            measured.append(
                f"{name}: two peaks, {pa:.2f} W at {a:.1f} V and {pb:.2f} W at {b:.1f} V"
            )
    starts = ", ".join(f"{d:.2f}" for d in low.local_starts)
    return "\n".join(
        [
            "<!-- written by scripts/shade_sim.py: do not edit by hand -->",
            "<!-- markdownlint-disable MD013 -->",
            "",
            "# Shade cases in simulation",
            "",
            "These are simulations, not bench runs. The bench cannot change the "
            "shade during a run.",
            "",
            "Remake the figures, the CSV and this page:",
            "",
            "```sh",
            "uv run python scripts/shade_sim.py",
            "```",
            "",
            "Data: `data/bench/two_panels_50R_20261226_comparison`.",
            "Every run of the three cases: [shade_sim.csv](shade_sim.csv).",
            "Trackers use the frozen `BENCH_TUNING` of `harness/common.py`. Noise seeds: 0 to 4.",
            "In the changing cases local trackers start at duty 0.35, 0.50 and 0.70.",
            "Global trackers always start at 0.50.",
            "",
            "- **Energy**: energy of the whole run against a perfect tracker.",
            f"- **Kept**: mean power of the last {TAIL_FRACTION:.0%} of a segment, "
            f"against the best power.",
            "  It includes the loss from ripple.",
            "- **Hits**: runs whose mean voltage in that window is on the side of the best peak.",
            "  A curve with one peak has no hit count.",
            "",
            "## Load of the plant",
            "",
            "The load that the converter shows is not constant. It comes from the bench runs:",
            "`R = V/I * (D/(1-D))^2`, median per duty bin, linear between the points.",
            "Only the 90 degree static runs are used, so the 57 degree runs can check the result.",
            "",
            "| Duty | " + " | ".join(f"{d:.3f}" for d in load[0]) + " |",
            "|---" * (len(load[0]) + 1) + "|",
            "| Ohm | " + " | ".join(f"{r:.1f}" for r in load[1]) + " |",
            "",
            "## Check against the bench",
            "",
            "Static run, panel B at 57 degrees. Median of the power kept, and hits.",
            f"The last column uses a constant load of {LOAD_OHM} Ohm.",
            "The bench values use the power available at the time of each run.",
            "",
            *bench_check(load, published_only=all(r["algorithm"] in PUBLISHED for r in rows)),
            "",
            "The frozen settings were tuned with the constant load, not with the fitted one.",
            "",
            "## Changing shade",
            "",
            f"Four segments of {CHANGING_SEGMENT_S:.0f} s. Each segment is one "
            f"measured sweep of the two",
            "panels in series (the first static sweep of its block). The order "
            "matters, so both are shown.",
            "",
            *[f"- {line}." for line in measured],
            "",
            "### Clear first: panel B at 90, 57, 90, 57 degrees",
            "",
            "![Power of each tracker, clear first](shade_sim_changing.png)",
            "",
            *table(changing, rows),
            "",
            "### Shaded first: panel B at 57, 90, 57, 90 degrees",
            "",
            "![Power of each tracker, shaded first](shade_sim_reversed.png)",
            "",
            *table(reverse, rows),
            "",
            "## Low-voltage peak is the best",
            "",
            "No curve of the session has its best point at low voltage, so this curve is **made**.",
            "The voltage of the 90 degree sweep is halved to get one half panel.",
            f"Two half panels are put in series. The second one gets "
            f"{LOW_PEAK_LIGHT_B:.0%} of the current.",
            f"Best points: {lp:.2f} W at {lv:.1f} V (best), {hp:.2f} W at {hv:.1f} V.",
            f"Run length: {STATIC_S:.0f} s. Local trackers start at duty {starts}.",
            "",
            "![Power of each tracker on the made curve](shade_sim_low_peak.png)",
            "",
            *table(low, rows),
            "",
            "## Assumptions and limits",
            "",
            "- A shade change is an instant switch between two measured curves. No "
            "curve between them is made up.",
            "  A real shadow moves gradually, and this does not show that.",
            "- The shade is a tilt of panel B (less light on it), not an object that covers cells.",
            "- The best point of both measured curves is at high voltage. The "
            "changing cases move the peaks,",
            "  but the best one does not jump to low voltage.",
            "- The made curve assumes two identical panels that share the voltage "
            "equally. The real panels are",
            "  different models. It also assumes that current scales with light, "
            "that Voc does not change,",
            "  and an ideal bypass diode of 0.7 V.",
            f"- Plant: ideal SEPIC with the fitted load, {1000 * PERIOD_S:.0f} ms per step,",
            "  a first-order lag of 50 or 100 ms and sensor noise (from "
            "`scripts/tune_trackers.py`).",
            "- The load depends only on the duty here. On the bench it can also "
            "depend on the power.",
            "- The tuner also makes shaded curves with the same half-panel method. "
            "So the low-voltage case",
            "  is not a fully independent test of the frozen settings.",
            "- Temperature is not modelled. The lamp watts are not comparable with sunlight.",
            *aee_checks(cases, load),
            "",
        ]
    )


# The trackers of docs/results/shade_sim.md, which other documents quote.
PUBLISHED = ("P&O", "InCond", "Fuzzy", "Adaptive P&O", "Scan&Track", "PSO", "AEE")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    published = ROOT / "docs" / "results"
    parser.add_argument("--out-dir", type=Path, default=published)
    out: Path = parser.parse_args().out_dir
    # Other documents quote the published tables: a newer tracker goes to another folder.
    published_only = out.resolve() == published
    out.mkdir(parents=True, exist_ok=True)
    warn_untuned(s.label for s in roster(published_only=published_only))
    cases, load = scenarios(), fit_load()
    rows = evaluate(cases, load, published_only=published_only)
    with (out / "shade_sim.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for case in cases:
        plot(case, load, out / f"shade_sim_{case.key}.png", published_only)
    text = report(cases, rows, load)
    (out / "shade_sim.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
