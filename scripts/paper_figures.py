"""Rebuild the figures and tables of the paper from the committed data only.

Reads the three bench sessions of 2026-12-26 (comparison, recall, replication)
and the simulation table `docs/results/shade_sim.csv`. Writes PNG figures and
`tables.md`. No result is written in this file: every number comes from the data.

Usage::

    uv run python scripts/paper_figures.py [--out-dir docs/results/paper] [--format pdf]
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from mpp_sdk import nonparametric as npt
from mpp_sdk.reports import dynamic
from mpp_sdk.reports.loaders import load_from_directory

ROOT = Path(__file__).resolve().parent.parent
SESSIONS = {
    name: ROOT / "data" / "bench" / f"two_panels_50R_20261226_{name}"
    for name in ("comparison", "recall", "replication")
}
SIMULATION = ROOT / "docs" / "results" / "shade_sim.csv"

GLOBAL = ("AEE", "PSO", "Scan&Track")
LOCAL = ("Adaptive P&O", "InCond", "Fuzzy", "P&O")
ORDER = GLOBAL + LOCAL
RECALL_ORDER = ("AEE", "AEE no memory", "PSO", "Scan&Track", "P&O")
NO_MEMORY = "AEE no memory"
METRICS = {
    "eta_ss_pct": "Power kept [%]",
    "eta_run_pct": "Energy harvested [%]",
    "settling_s": "Time to 95 % [s]",
}
# Two hues only: the tracker is always named in text next to its marks.
BLUE, ORANGE, INK, GREY = "#257de0", "#f47230", "#191919", "#666666"
ONE_COLUMN, TWO_COLUMNS = 3.5, 7.16  # IEEE widths, inches
STYLE = {
    "font.size": 8,
    "axes.titlesize": 8,
    "axes.labelsize": 8,
    "xtick.labelsize": 7,
    "ytick.labelsize": 7,
    "legend.fontsize": 7,
    "text.color": INK,
    "axes.labelcolor": INK,
    "axes.edgecolor": GREY,
    "xtick.color": GREY,
    "ytick.color": GREY,
    "xtick.labelcolor": INK,
    "ytick.labelcolor": INK,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "grid.color": "#e4e4e4",
    "grid.linewidth": 0.6,
    "axes.axisbelow": True,
}


def color(tracker: str) -> str:
    return ORANGE if tracker in LOCAL else BLUE


# --- data -----------------------------------------------------------------


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def static_rows(session: str) -> list[dict]:
    """The graded static runs of a session. `settling_s` is None if never."""
    rows = []
    for row in read_csv(SESSIONS[session] / "metrics.csv"):
        if row["status"] != "ok":
            continue
        for key in ("p_ref_w", "eta_ss_pct", "eta_run_pct", "initial_duty"):
            row[key] = float(row[key])
        row["settling_s"] = float(row["settling_s"]) if row["settling_s"] else None
        rows.append(row)
    return rows


def stats(session: str, block: str, metric: str, test: str) -> list[dict]:
    return [
        r
        for r in read_csv(SESSIONS[session] / "stats.csv")
        if (r["block"], r["metric"], r["test"]) == (block, metric, test)
    ]


def dynamic_energy(session: str) -> dict[str, dict[str, list[float]]]:
    """Energy [%] of each changing-light run: block -> tracker -> runs in round order."""
    out: dict[str, dict[str, list[float]]] = {}
    for group in dynamic.analyse_session(*load_from_directory(SESSIONS[session])):
        runs = defaultdict(list)
        for entry in group.entries:
            if entry.result is None or entry.result.eta_dyn is None:
                raise ValueError(f"{entry.item_id}: not graded, {entry.reason}")
            runs[entry.algorithm].append((entry.run_id, 100 * entry.result.eta_dyn))
        # Run ids end in the round number (_r1 .. _r7).
        out[group.block] = {
            name: [e for _, e in sorted(rows, key=lambda x: int(x[0].rsplit("_r", 1)[1]))]
            for name, rows in runs.items()
        }
    return out


def recall_tests(energy: dict[str, list[float]]) -> list[tuple[str, float, float, str]]:
    """AEE against each other arm, paired by round: (arm, median diff, p, kind).

    The pair with the no memory copy is the planned main test and stands alone.
    The others share a Holm correction."""
    found = []
    for name in RECALL_ORDER[1:]:
        diff = [a - b for a, b in zip(energy["AEE"], energy[name], strict=True)]
        p = npt.wilcoxon_signed_rank(diff, decimals=3, method="exact").p_value
        found.append((name, median(diff), p))
    adjusted = iter(npt.holm([p for name, _, p in found if name != NO_MEMORY]).adjusted)
    return [
        (name, d, p, "main") if name == NO_MEMORY else (name, d, next(adjusted), "secondary, Holm")
        for name, d, p in found
    ]


def simulation_energy() -> dict[str, dict[str, list[float]]]:
    """Energy [%] of each simulated run: scenario -> tracker -> runs."""
    runs: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(dict))
    for r in read_csv(SIMULATION):
        # The run energy is repeated on each segment row of the run.
        key = (r["start_duty"], r["seed"])
        runs[r["scenario"]][r["algorithm"]][key] = float(r["run_energy_pct"])
    return {s: {a: list(v.values()) for a, v in by.items()} for s, by in runs.items()}


def example_runs(rows: list[dict], block: str, start: str = "0.5") -> dict[str, dict]:
    """One run per tracker: start duty 0.50, energy nearest to the median of those runs."""
    chosen = {}
    for name in ORDER:
        runs = [
            r
            for r in rows
            if (r["block"], r["algorithm"]) == (block, name) and r["initial_duty"] == float(start)
        ]
        middle = median(r["eta_run_pct"] for r in runs)
        chosen[name] = min(runs, key=lambda r: (abs(r["eta_run_pct"] - middle), int(r["pass_no"])))
    return chosen


# --- figures --------------------------------------------------------------


def dots(ax, groups: list[tuple[str, list[float], str]]) -> None:
    """One row per group: every run as a dot and the median as a bar."""
    for y, (_, values, hue) in enumerate(groups):
        n = len(values)
        spread = [0.0] if n == 1 else [0.44 * k / (n - 1) - 0.22 for k in range(n)]
        ax.scatter(values, [y + s for s in spread], s=9, color=hue, alpha=0.6, lw=0, zorder=3)
        ax.plot([median(values)] * 2, [y - 0.36, y + 0.36], color=INK, lw=1.6, zorder=4)
    ax.set_yticks(range(len(groups)), [g[0] for g in groups])
    ax.set_ylim(len(groups) - 0.45, -0.55)
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)


def key(fig, *, local: bool = True) -> None:
    def dot(hue, label):
        return plt.Line2D([], [], ls="", marker="o", ms=4, color=hue, label=label)

    handles = [dot(BLUE, "global search")]
    if local:
        handles.append(dot(ORANGE, "local search"))
    handles.append(plt.Line2D([], [], color=INK, lw=1.6, label="median"))
    fig.legend(handles=handles, loc="outside lower center", ncols=3, frameon=False)


def figure_curves():
    _, curves, _ = load_from_directory(SESSIONS["comparison"])
    fig, axes = plt.subplots(1, 2, figsize=(TWO_COLUMNS, 2.4), layout="constrained")
    for ax, angle in zip(axes, ("90", "57"), strict=True):
        sweeps = [c for name, c in curves.items() if f"_sweep_b{angle}_" in name]
        best = []
        for curve in sweeps:
            points = sorted(curve.points)
            ax.plot(
                [v for v, _ in points], [v * i for v, i in points], color=BLUE, lw=0.7, alpha=0.4
            )
            best.append(max((v * i, v) for v, i in points))
        p, v = median(b[0] for b in best), median(b[1] for b in best)
        ax.plot(v, p, "o", ms=5, color=INK, zorder=4)
        ax.annotate(
            f"best point (median)\n{p:.2f} W at {v:.1f} V",
            (v, p),
            xytext=(-8, 2),
            textcoords="offset points",
            ha="right",
        )
        ax.set_title(f"Panel B at {angle} degrees, {len(sweeps)} sweeps")
        ax.set_xlabel("Voltage of the two panels in series [V]")
        ax.set_xlim(left=0)
        ax.set_ylim(0, 1.18 * max(b[0] for b in best))
    axes[0].set_ylabel("Power [W]")
    return fig


def figure_examples():
    chosen = example_runs(static_rows("comparison"), "b57")
    _, _, runs = load_from_directory(SESSIONS["comparison"])
    fig, axes = plt.subplots(
        2, 4, figsize=(TWO_COLUMNS, 3.0), sharex=True, sharey=True, layout="constrained"
    )
    for ax, (name, row) in zip(axes.flat, chosen.items(), strict=False):
        samples = runs[row["run_id"]].samples
        ax.axhline(row["p_ref_w"], color=INK, lw=0.9, ls="--")
        ax.plot(
            [s.t for s in samples],
            [s.voltage * s.current for s in samples],
            color=color(name),
            lw=1.1,
        )
        ax.set_title(name)
        ax.set_ylim(bottom=0)
    for ax in axes[1]:
        ax.set_xlabel("Time [s]")
    axes[0, 3].tick_params(labelbottom=True)
    for ax in axes[:, 0]:
        ax.set_ylabel("Power [W]")
    last = axes.flat[-1]
    last.axis("off")
    last.legend(
        handles=[
            plt.Line2D([], [], color=BLUE, label="global search"),
            plt.Line2D([], [], color=ORANGE, label="local search"),
            plt.Line2D([], [], color=INK, ls="--", lw=0.9, label="best power (sweeps)"),
        ],
        loc="center",
        frameon=False,
    )
    return fig


def figure_static():
    rows = static_rows("comparison")
    fig, axes = plt.subplots(
        2, 3, figsize=(TWO_COLUMNS, 4.0), sharey=True, sharex="col", layout="constrained"
    )
    for row, (line, angle) in enumerate(zip(axes, ("90", "57"), strict=True)):
        for ax, (metric, label) in zip(line, METRICS.items(), strict=True):
            groups, never = [], []
            for y, name in enumerate(ORDER):
                values = [
                    r[metric] for r in rows if (r["b_angle"], r["algorithm"]) == (angle, name)
                ]
                reached = [v for v in values if v is not None]
                if len(reached) < len(values):
                    never.append((y, len(values) - len(reached), len(values), bool(reached)))
                groups.append((name, reached, color(name)))
            shown = [(n, v, c) if v else (n, [float("nan")], c) for n, v, c in groups]
            dots(ax, shown)
            for y, missing, total, some in never:
                ax.annotate(
                    f"never in {missing} of {total}",
                    (0.98 if some else 0.5, y),
                    xycoords=("axes fraction", "data"),
                    ha="right" if some else "center",
                    va="center",
                    color=GREY,
                    fontsize=7,
                )
            if row == 1:
                ax.set_xlabel(label)
            if metric == "settling_s":
                ax.set_xlim(left=0)
            else:
                ax.axvline(100, color=GREY, lw=0.8, ls=":")
        line[1].set_title(f"Panel B at {angle} degrees")
    key(fig)
    return fig


def figure_changing():
    comparison = dynamic_energy("comparison")
    recall = dynamic_energy("recall")["rec57"]
    parts = [
        ("Four light steps, 90 degrees", ORDER, comparison["dyn90"]),
        ("Four light steps, 57 degrees", ORDER, comparison["dyn57"]),
        ("Two repeated lights, 57 degrees", RECALL_ORDER, recall),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(TWO_COLUMNS, 2.5), sharex=True, layout="constrained")
    for ax, (title, order, energy) in zip(axes, parts, strict=True):
        dots(ax, [(name, energy[name], color(name)) for name in order])
        ax.set_title(f"{title}\n(n = {len(energy[order[0]])} each)")
        ax.set_xlabel(METRICS["eta_run_pct"])
    axes[1].tick_params(labelleft=False)
    key(fig)
    return fig


def replication_groups(rows: list[dict], metric: str) -> list[tuple[str, list[float], str]]:
    groups = [
        (name, [r[metric] for r in rows if r["algorithm"] == name], color(name)) for name in GLOBAL
    ]
    for duty in sorted({r["initial_duty"] for r in rows if r["algorithm"] == "P&O"}):
        values = [r[metric] for r in rows if r["algorithm"] == "P&O" and r["initial_duty"] == duty]
        groups.append((f"P&O from D = {duty:.2f}", values, color("P&O")))
    return groups


def figure_replication():
    rows = static_rows("replication")
    fig, axes = plt.subplots(2, 1, figsize=(ONE_COLUMN, 3.9), sharex=True, layout="constrained")
    for ax, metric in zip(axes, ("eta_ss_pct", "eta_run_pct"), strict=True):
        dots(ax, replication_groups(rows, metric))
        ax.axvline(100, color=GREY, lw=0.8, ls=":")
        ax.set_xlabel(METRICS[metric])
        ax.tick_params(labelbottom=True)
    key(fig)
    return fig


FIGURES = {
    "fig1_curves": figure_curves,
    "fig2_example_runs": figure_examples,
    "fig3_static": figure_static,
    "fig4_changing_light": figure_changing,
    "fig5_replication": figure_replication,
}


# --- tables ---------------------------------------------------------------


def spread(values: list[float], digits: int) -> str:
    return f"{median(values):.{digits}f} ({min(values):.{digits}f} to {max(values):.{digits}f})"


def table(header: list[str], rows: list[list[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def settling_text(values: list[float | None]) -> str:
    """Median over all runs. A run that never settles counts as slower than any other."""
    reached = [v for v in values if v is not None]
    middle = median(float("inf") if v is None else v for v in values)
    text = "never" if middle == float("inf") else f"{middle:.2f}"
    return f"{text} ({len(reached)} of {len(values)} runs)"


def static_line(name: str, runs: list[dict]) -> list[str]:
    hits = sum(r["global_peak_hit"] == "yes" for r in runs)
    return [
        name,
        spread([r["eta_ss_pct"] for r in runs], 1),
        spread([r["eta_run_pct"] for r in runs], 1),
        settling_text([r["settling_s"] for r in runs]),
        f"{hits} of {len(runs)}",
    ]


STATIC_HEADER = [
    "Tracker",
    "Power kept [%]",
    "Energy [%]",
    "Time to 95 % [s]",
    "Runs on the best peak",
]


def interval_level(session: str, block: str, metric: str) -> str:
    levels = {float(r["confidence"]) for r in stats(session, block, metric, "wilcoxon")}
    return " / ".join(f"{100 * level:.0f} %" for level in sorted(levels))


def pair_table(session: str, block: str, metric: str) -> str:
    equivalent = {
        (r["treatment_a"], r["treatment_b"]): r["equivalent"]
        for r in stats(session, block, metric, "equivalence")
    }
    header = ["Pair", "Difference", "Interval", "p (Holm)"]
    if equivalent:
        header.append("Equivalent")
    rows = []
    for r in stats(session, block, metric, "wilcoxon"):
        a, b = r["treatment_a"], r["treatment_b"]
        low, high = f"{float(r['ci_low']):+.2f}", f"{float(r['ci_high']):+.2f}"
        row = [
            f"{a} minus {b}",
            f"{float(r['estimate_a_minus_b']):+.2f}",
            f"{low} to {high}",
            f"{float(r['p_holm']):.3g}",
        ]
        if equivalent:
            row.append(equivalent.get((a, b), "") or "not tested")
        rows.append(row)
    return table(header, rows)


def tables() -> str:
    parts = [
        "<!-- markdownlint-disable MD013 -->",
        "# Tables of the paper",
        "Written by `scripts/paper_figures.py`. Do not edit by hand. "
        "Each value is a median with the lowest and the highest run in brackets, "
        "unless the table says another thing.",
    ]
    rows = static_rows("comparison")
    for angle in ("57", "90"):
        parts += [
            f"## Static light, panel B at {angle} degrees",
            table(
                STATIC_HEADER,
                [
                    static_line(
                        n, [r for r in rows if (r["b_angle"], r["algorithm"]) == (angle, n)]
                    )
                    for n in ORDER
                ],
            ),
        ]
    for angle in ("57", "90"):
        for metric, label in METRICS.items():
            level = interval_level("comparison", f"b{angle}", metric)
            parts += [
                f"## Paired differences at {angle} degrees: {label}",
                f"Hodges-Lehmann estimate with its {level} "
                "interval, exact Wilcoxon test, Holm over the pairs of this table."
                + (
                    " A run that never settles counts with the end of its run, so its "
                    "differences are limits, not measured times."
                    if metric == "settling_s"
                    else ""
                ),
                pair_table("comparison", f"b{angle}", metric),
            ]
    energy = dynamic_energy("comparison")
    parts += [
        "## Changing light: energy [%] of a perfect tracker",
        "Three runs per cell: descriptive only, no test.",
        table(
            ["Tracker", "90 degrees", "57 degrees"],
            [[n, spread(energy["dyn90"][n], 1), spread(energy["dyn57"][n], 1)] for n in ORDER],
        ),
    ]
    recall = dynamic_energy("recall")["rec57"]
    parts += [
        "## Memory test: energy [%] of a perfect tracker",
        table(
            ["Tracker", "Energy [%]", "Runs"],
            [[n, spread(recall[n], 1), str(len(recall[n]))] for n in RECALL_ORDER],
        ),
        "The difference is the median of the round by round differences. The other "
        "tables use the Hodges-Lehmann estimate, which can differ in sign.",
        table(
            ["Pair", "Median paired difference", "p", "Test"],
            [
                [f"AEE minus {n}", f"{d:+.1f}", f"{p:.3f}", kind]
                for n, d, p, kind in recall_tests(recall)
            ],
        ),
    ]
    rows = static_rows("replication")
    replication = [static_line(n, [r for r in rows if r["algorithm"] == n]) for n in GLOBAL]
    for duty in sorted({r["initial_duty"] for r in rows if r["algorithm"] == "P&O"}):
        runs = [r for r in rows if r["algorithm"] == "P&O" and r["initial_duty"] == duty]
        replication.append(static_line(f"P&O from D = {duty:.2f}", runs))
    parts += [
        "## Replication, panel B at 57 degrees",
        table(STATIC_HEADER, replication),
        "Paired differences of the power kept, Holm over the pairs of this table:",
        pair_table("replication", "b57", "eta_ss_pct"),
        "Paired differences of the energy, Holm over the pairs of this table:",
        pair_table("replication", "b57", "eta_run_pct"),
    ]
    simulation = simulation_energy()
    parts += [
        "## Changing shade, simulation only: mean energy [%]",
        "Not a bench result. See `docs/results/shade_sim.md`.",
        table(
            ["Tracker", *simulation],
            [[n, *(f"{mean(by[n]):.1f}" for by in simulation.values())] for n in ORDER],
        ),
    ]
    return "\n\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", type=Path, default=ROOT / "docs" / "results" / "paper")
    ap.add_argument("--format", choices=("png", "pdf"), default="png")
    args = ap.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    with plt.rc_context(STYLE):
        for name, build in FIGURES.items():
            fig = build()
            fig.savefig(args.out_dir / f"{name}.{args.format}", dpi=300)
            plt.close(fig)
    (args.out_dir / "tables.md").write_text(tables(), encoding="utf-8")
    for name, row in example_runs(static_rows("comparison"), "b57").items():
        print(f"example run, {name}: {row['run_id']}")


if __name__ == "__main__":
    main()
