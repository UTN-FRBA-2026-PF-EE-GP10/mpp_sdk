"""Simulated shade cases from the measured two-panel curves, for all seven trackers.

The bench cannot change the shade during a run, so these cases exist only in simulation.
The scenarios below were fixed before the first results. Trackers use the frozen
``BENCH_TUNING`` settings. The plant is the bench-like one of ``scripts/tune_trackers.py``.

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
from harness.common import BENCH_TUNING, algorithm_specs
from mpp_sdk.converters.sepic import SEPICConverter
from mpp_sdk.curves import library
from mpp_sdk.io.simulated import SimulatedSource
from mpp_sdk.models.base import PanelModel
from mpp_sdk.models.measured import MeasuredPanel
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
LOW_PEAK_S = 15.0  # as the static runs of the session
LOW_PEAK_LIGHT_B = 0.3  # current of the second half panel, as a fraction of the first
SEEDS = (0, 1, 2, 3, 4)  # sensor noise and PSO
FIGURE_START = 0.5
FIGURE_SEED = 0
TAIL_FRACTION = 0.3  # "power kept" window, as in the session metrics
HIT_BAND = 0.05  # global peak hit: power kept within 5 % of the best


class Scenario(NamedTuple):
    key: str
    title: str
    segments: list[tuple[str, PanelModel]]  # equal length, in time order
    segment_s: float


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
    changing = [("B90", clear), ("B57", shaded), ("B90", clear), ("B57", shaded)]
    low = [("made", _shaded(CLEAR, LOW_PEAK_LIGHT_B))]
    return [
        Scenario("changing", "Changing shade: measured curves", changing, CHANGING_SEGMENT_S),
        Scenario("low_peak", "Low-voltage peak is the best: made curve", low, LOW_PEAK_S),
    ]


def run(scenario: Scenario, label: str, start: float, seed: int) -> dict:
    """One closed-loop run: the power trace, the best power per step and the scores."""
    spec = next(s for s in algorithm_specs(**BENCH_TUNING, pso_seed=seed) if s.label == label)
    controller = spec.make(start)
    panels = [panel for _, panel in scenario.segments]
    best = [panel.mpp(4001)[2] for panel in panels]
    switch = _Switch(panels[0])
    source = mpp_sdk.BenchLikeSource(
        SimulatedSource(switch, SEPICConverter(), LOAD_OHM, initial_duty=start),
        sample_period_s=0.1,
        settle_tau_s=TAUS_S[seed % len(TAUS_S)],
        exchange_period_s=PERIOD_S,
        v_step=1e-3,
        i_step=1e-3,
    )
    noise = np.random.default_rng(seed)
    per_segment = int(scenario.segment_s / PERIOD_S)
    steps = per_segment * len(panels)
    power, pmax = np.empty(steps), np.empty(steps)
    for k in range(steps):
        v, i = source.read()
        power[k], pmax[k] = v * i, best[k // per_segment]
        duty = controller.step(
            max(0.0, v + noise.normal(0.0, NOISE_V)), max(0.0, i + noise.normal(0.0, NOISE_I))
        )
        switch.panel = panels[min((k + 1) // per_segment, len(panels) - 1)]
        source.write(duty)
    tail = int(per_segment * TAIL_FRACTION)
    kept = [
        float(np.mean(power[end - tail : end]) / best[n])
        for n, end in enumerate(range(per_segment, steps + 1, per_segment))
    ]
    return {"power": power, "pmax": pmax, "energy": float(power.sum() / pmax.sum()), "kept": kept}


def evaluate(cases: list[Scenario], seeds: tuple[int, ...] = SEEDS) -> list[dict]:
    """One row per run. Local trackers use three start duties, global trackers one."""
    rows = []
    for case in cases:
        for spec in algorithm_specs(**BENCH_TUNING):
            for start in (0.5,) if spec.label in SEARCH else LOCAL_D0:
                for seed in seeds:
                    result = run(case, spec.label, start, seed)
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
                                "peak_hit": int(result["kept"][n] >= 1 - HIT_BAND),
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
            cells.append(f"{kept:.1f} ({sum(r['peak_hit'] for r in seg)}/{len(seg)})")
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


def plot(case: Scenario, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    specs = algorithm_specs(**BENCH_TUNING)
    fig, axes = plt.subplots(len(specs), 1, figsize=(9, 11), sharex=True, sharey=True)
    for ax, spec in zip(axes, specs, strict=True):
        result = run(case, spec.label, FIGURE_START, FIGURE_SEED)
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


def report(cases: list[Scenario], rows: list[dict]) -> str:
    changing, low = cases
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
            "Data: `data/bench/two_panels_50R_20261226_comparison`. Every run: "
            "[shade_sim.csv](shade_sim.csv).",
            "Trackers use the frozen `BENCH_TUNING` of `harness/common.py`. Noise seeds: 0 to 4.",
            "Local trackers start at duty 0.35, 0.50 and 0.70. Global trackers start at 0.50.",
            "",
            "- **Energy**: energy of the whole run against a perfect tracker.",
            f"- **Kept**: mean power of the last {TAIL_FRACTION:.0%} of a segment, "
            f"against the best power.",
            f"- **Hits**: runs that keep at least {1 - HIT_BAND:.0%} of the best power.",
            "",
            "## Changing shade",
            "",
            f"Four segments of {CHANGING_SEGMENT_S:.0f} s: panel B at 90, 57, 90 and 57 degrees.",
            "Each segment is one measured sweep of the two panels in series (the "
            "first static sweep of its block).",
            "",
            *[f"- {line}." for line in measured],
            "",
            "![Power of each tracker while the shade changes](shade_sim_changing.png)",
            "",
            *table(changing, rows),
            "",
            "## Low-voltage peak is the best",
            "",
            "No curve of the session has its best point at low voltage, so this curve is **made**.",
            "The voltage of the 90 degree sweep is halved to get one half panel.",
            f"Two half panels are put in series. The second one gets "
            f"{LOW_PEAK_LIGHT_B:.0%} of the current.",
            f"Best points: {lp:.2f} W at {lv:.1f} V (best), {hp:.2f} W at {hv:.1f} "
            f"V. Run length: {LOW_PEAK_S:.0f} s.",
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
            "changing case moves the peaks,",
            "  but the best one does not jump to low voltage.",
            "- The made curve assumes two identical panels that share the voltage "
            "equally. The real panels are",
            "  different models. It also assumes that current scales with light, "
            "that Voc does not change,",
            "  and an ideal bypass diode of 0.7 V.",
            f"- Plant: ideal SEPIC with a {LOAD_OHM} Ohm load seen by the "
            f"converter, {1000 * PERIOD_S:.0f} ms per step,",
            "  a first-order lag of 50 or 100 ms and sensor noise. These values "
            "come from `scripts/tune_trackers.py`.",
            "  The bench load was 50 Ohm; the lower value was fitted to bench runs.",
            "- The tuner also makes shaded curves with the same half-panel method. "
            "So the low-voltage case",
            "  is not a fully independent test of the frozen settings.",
            "- Temperature is not modelled. The lamp watts are not comparable with sunlight.",
            "",
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out-dir", type=Path, default=ROOT / "docs" / "results")
    out: Path = parser.parse_args().out_dir
    out.mkdir(parents=True, exist_ok=True)
    cases = scenarios()
    rows = evaluate(cases)
    with (out / "shade_sim.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for case in cases:
        plot(case, out / f"shade_sim_{case.key}.png")
    text = report(cases, rows)
    (out / "shade_sim.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
