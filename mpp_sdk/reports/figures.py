"""Vector PDF figures for the session report.

matplotlib is imported inside the functions: the base install does not need
it. The `Figure` class is used without pyplot, so no global state is touched
and the server can build reports from worker threads.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import numpy as np

from ..curves.record import CurveRecord
from ..runs.record import RunRecord
from .analysis import curve_facts, run_power, sorted_points, tail_length

# Okabe-Ito: readable by people with colour-vision differences.
PALETTE = (
    "#0072B2",
    "#D55E00",
    "#009E73",
    "#CC79A7",
    "#E69F00",
    "#56B4E9",
    "#000000",
    "#F0E442",
)


def algorithm_colors(algorithms: Sequence[str]) -> dict[str, str]:
    """One stable colour per algorithm name across the whole report."""
    names = sorted(set(algorithms))
    return {n: PALETTE[i % len(PALETTE)] for i, n in enumerate(names)}


def _plain(text: str) -> str:
    """Stop matplotlib reading user text as math. Glyphs the font lacks become `?`."""
    from matplotlib import font_manager

    covered = _covered_codepoints(font_manager)
    text = "".join(c if ord(c) in covered or c.isascii() else "?" for c in text)
    text = "".join(c if c.isprintable() else " " for c in text)
    return text.replace("$", r"\$")


_COVERED: set[int] = set()


def _covered_codepoints(font_manager) -> set[int]:
    """Code points of the default plot font, cached."""
    if not _COVERED:
        from matplotlib import rcParams
        from matplotlib.ft2font import FT2Font

        path = font_manager.findfont(rcParams["font.sans-serif"][0], fallback_to_default=True)
        _COVERED.update(FT2Font(path).get_charmap())
    return _COVERED


def _save(fig, path: Path) -> None:
    fig.savefig(path, format="pdf", bbox_inches="tight", metadata={"Creator": "mpp-sdk"})


def _new_figure(width: float, height: float):
    from matplotlib.figure import Figure

    fig = Figure(figsize=(width, height))
    # The default font ships with matplotlib, so no system font is needed.
    return fig


def _style(ax) -> None:
    ax.grid(True, linewidth=0.4, alpha=0.5)
    ax.tick_params(labelsize=8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)


def plot_curve(curve: CurveRecord, path: Path) -> None:
    """I-V and P-V of one sweep, with the best sweep point marked."""
    pts = sorted_points(curve)
    v, i = pts[:, 0], pts[:, 1]
    p = v * i
    facts = curve_facts(curve)
    fig = _new_figure(6.4, 2.5)
    ax1, ax2 = fig.subplots(1, 2)
    ax1.plot(v, i, "-o", color=PALETTE[0], markersize=3, linewidth=1.2)
    ax1.plot([facts.v_mpp], [facts.i_mpp], "*", color=PALETTE[1], markersize=11, label="best point")
    ax1.set_xlabel("Voltage [V]", fontsize=9)
    ax1.set_ylabel("Current [A]", fontsize=9)
    ax2.plot(v, p, "-o", color=PALETTE[0], markersize=3, linewidth=1.2)
    ax2.plot([facts.v_mpp], [facts.p_max], "*", color=PALETTE[1], markersize=11, label="best point")
    ax2.set_xlabel("Voltage [V]", fontsize=9)
    ax2.set_ylabel("Power [W]", fontsize=9)
    ax2.legend(fontsize=8, frameon=False, loc="lower center")
    for ax in (ax1, ax2):
        _style(ax)
    fig.tight_layout()
    _save(fig, path)


def plot_power_time(
    runs: Sequence[tuple[str, RunRecord]],
    p_mpp: float,
    colors: dict[str, str],
    path: Path,
) -> None:
    """Power over time of every run, one colour per algorithm."""
    fig = _new_figure(6.4, 3.0)
    ax = fig.subplots()
    seen: set[str] = set()
    for _, run in runs:
        t = [s.t for s in run.samples]
        label = _plain(run.algorithm) if run.algorithm not in seen else None
        seen.add(run.algorithm)
        ax.plot(
            t,
            run_power(run),
            color=colors[run.algorithm],
            linewidth=0.8,
            alpha=0.75,
            label=label,
        )
    ax.axhline(p_mpp, color="#444444", linestyle="--", linewidth=1.0, label="$P_{mpp}$ (sweep)")
    ax.set_xlabel("Time [s]", fontsize=9)
    ax.set_ylabel("Power [W]", fontsize=9)
    ax.set_ylim(bottom=0)
    ax.legend(fontsize=7, frameon=False, ncol=3, loc="lower right")
    _style(ax)
    fig.tight_layout()
    _save(fig, path)


def plot_plain(chart: dict, colors: dict[str, str], path: Path) -> None:
    """The chart of one `plain.summarise` scenario: the middle run of each algorithm."""
    fig = _new_figure(6.4, 2.5)
    ax = fig.subplots()
    for s in chart["series"]:
        t, y = zip(*s["points"], strict=True)
        name = s["algorithm"]
        ax.plot(t, y, color=colors[name], linewidth=1.2, alpha=0.85, label=_plain(name))
    t, y = zip(*chart["target"], strict=True)
    ax.plot(t, y, color="#444444", linestyle="--", linewidth=1.0, label="95 % line")
    ax.set_xlabel("Time [s]", fontsize=9)
    ax.set_ylabel(chart["y_label"].replace(" [", "\n["), fontsize=9)
    ax.set_ylim(bottom=0)
    ax.legend(fontsize=7, frameon=False, ncol=3, loc="lower right")
    _style(ax)
    fig.tight_layout()
    _save(fig, path)


def plot_trajectories(
    curve: CurveRecord,
    runs: Sequence[tuple[str, RunRecord]],
    colors: dict[str, str],
    path: Path,
) -> None:
    """Run trajectories on the P-V curve. Tail samples are drawn as dots."""
    pts = sorted_points(curve)
    fig = _new_figure(6.4, 3.0)
    ax = fig.subplots()
    ax.plot(pts[:, 0], pts[:, 0] * pts[:, 1], "-", color="#999999", linewidth=1.6, zorder=1)
    seen: set[str] = set()
    for _, run in runs:
        v = np.array([s.voltage for s in run.samples])
        p = run_power(run)
        c = colors[run.algorithm]
        label = _plain(run.algorithm) if run.algorithm not in seen else None
        seen.add(run.algorithm)
        ax.plot(v, p, "-", color=c, linewidth=0.5, alpha=0.5, zorder=2, label=label)
        n = tail_length(len(v))
        ax.plot(v[-n:], p[-n:], ".", color=c, markersize=2.5, alpha=0.8, zorder=3)
    ax.set_xlabel("Panel voltage [V]", fontsize=9)
    ax.set_ylabel("Power [W]", fontsize=9)
    ax.set_ylim(bottom=0)
    ax.legend(fontsize=7, frameon=False, ncol=3, loc="lower center")
    _style(ax)
    fig.tight_layout()
    _save(fig, path)


def plot_dynamic_power(
    rows: Sequence[tuple[str, Sequence[tuple[str, RunRecord]]]],
    plateaus: Sequence[tuple[float, float, float | None]],
    colors: dict[str, str],
    path: Path,
) -> None:
    """Power over time of the dynamic runs, one panel per algorithm.

    `rows` is `(algorithm, [(run_id, run), ...])`. `plateaus` is
    `(start_s, end_s, p_ref)`. Thin lines are the repeats, the thick line is
    their mean on a common time grid, the dashed line is the reference staircase.
    """
    fig = _new_figure(6.4, 1.55 * len(rows) + 0.5)
    axes = fig.subplots(len(rows), 1, sharex=True, sharey=True, squeeze=False)[:, 0]
    top = max(
        [r for *_, r in plateaus if r is not None]
        + [float(np.max(run_power(run))) for _, runs in rows for _, run in runs if run.samples]
        + [1e-9]
    )
    t_end = max(e for _, e, _ in plateaus)
    for ax, (algo, runs) in zip(axes, rows, strict=True):
        color = colors[algo]
        series = []
        for _, run in runs:
            t = np.array([s.t for s in run.samples], dtype=float)
            p = run_power(run)
            series.append((t, p))
            ax.plot(t, p, color=color, linewidth=0.5, alpha=0.5, label="run")
        step = float(np.median([np.median(np.diff(t)) for t, _ in series if t.size > 1] or [0.1]))
        grid = np.arange(0.0, t_end + 1e-9, max(step, 1e-3))
        ys = np.array([np.interp(grid, t, p, left=np.nan, right=np.nan) for t, p in series])
        count = np.sum(np.isfinite(ys), axis=0)
        mean = np.where(count > 0, np.nansum(ys, axis=0) / np.maximum(count, 1), np.nan)
        ax.plot(grid, mean, color=color, linewidth=1.5, label="mean of runs")
        for k, (a, b, ref) in enumerate(plateaus):
            if ref is not None:
                ax.hlines(
                    ref, a, b, color="#222222", linestyle="--", linewidth=1.0,
                    label="$P_{ref}(t)$" if k == 0 else None,
                )  # fmt: skip
            if k > 0:
                ax.axvline(a, color="#888888", linestyle=":", linewidth=0.6)
        ax.set_title(f"{_plain(algo)}  ({len(runs)} run(s))", fontsize=8, loc="left")
        ax.set_ylabel("Power [W]", fontsize=8)
        ax.set_ylim(0, 1.12 * top)
        ax.set_xlim(0, t_end)
        _style(ax)
    axes[-1].set_xlabel("Time since run start [s]", fontsize=9)
    handles, labels = axes[0].get_legend_handles_labels()
    keep = dict(zip(labels, handles, strict=True))
    fig.legend(
        keep.values(), keep.keys(), fontsize=7, frameon=False, ncol=3, loc="upper center",
        bbox_to_anchor=(0.5, 1.0),
    )  # fmt: skip
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    _save(fig, path)


def plot_angle_efficiency(
    algorithms: Sequence[str],
    angles: Sequence[tuple[str, Sequence[Sequence[float]]]],
    path: Path,
) -> None:
    """Efficiency of every run as a point, with the median as a bar.

    `angles` is `(title, values)`, where `values[k]` holds the percentages of
    `algorithms[k]`. An empty list draws nothing.
    """
    fig = _new_figure(6.4, 3.2)
    ax = fig.subplots()
    slot = 0.8 / len(angles)
    for a, (title, values) in enumerate(angles):
        color = PALETTE[a % len(PALETTE)]
        marker = "osD^v"[a % 5]
        label = _plain(title)
        for k, ys in enumerate(values):
            if not ys:
                continue
            x = k + (a - (len(angles) - 1) / 2) * slot
            # Spread the points sideways so equal values stay visible.
            spread = np.linspace(-0.3, 0.3, len(ys)) * slot if len(ys) > 1 else np.zeros(1)
            ax.plot(x + spread, ys, marker, color=color, markersize=3, alpha=0.7, label=label)
            label = None
            ax.hlines(np.median(ys), x - 0.42 * slot, x + 0.42 * slot, color="#222222", zorder=3)
    ax.set_xticks(range(len(algorithms)), [_plain(a) for a in algorithms])
    ax.set_xlim(-0.5, len(algorithms) - 0.5)
    ax.set_ylabel("Steady-state efficiency [%]", fontsize=9)
    ax.set_ylim(bottom=0)
    ax.legend(fontsize=7, frameon=False, ncol=3, loc="lower center", bbox_to_anchor=(0.5, 1.0))
    _style(ax)
    fig.tight_layout()
    _save(fig, path)
