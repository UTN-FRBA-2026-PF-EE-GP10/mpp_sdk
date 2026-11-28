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
