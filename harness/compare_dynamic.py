"""Dynamic comparison — transient response under full sun and partial shade.

Runs each algorithm against the capacitor-dynamics source so you can see how
it reaches the MPP over time (settling, overshoot, oscillation). Two scenarios
side by side: full sun (unimodal P-V) and partial shade (two-peak P-V, where
plain P&O can get trapped on the local maximum).

Saves a PNG to ``harness/output/`` (does not block on a window).

Run with::

    uv run harness/compare_dynamic.py
"""

from itertools import cycle
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless — save PNG instead of showing a window
import matplotlib.pyplot as plt
import numpy as np

import mpp_sdk
from harness import common
from harness.panel_config import (
    CONTROL_PERIOD_MS,
    make_dynamic_source,
    series_string,
    shaded_string,
)

N_STEPS = 1500
INITIAL_DUTY = 0.5

ALGORITHMS = [(s.label, s.make) for s in common.algorithm_specs()]

SCENARIOS = [
    ("Full sun (1000, 1000 W/m²)", series_string),
    ("Partial shade (1000, 400 W/m²)", shaded_string),
]


def run(make_ctl, panel):
    src = make_dynamic_source(panel=panel, initial_duty=INITIAL_DUTY)
    ctl = make_ctl(INITIAL_DUTY)
    powers = np.empty(N_STEPS)
    for k in range(N_STEPS):
        v, i = src.read()
        src.write(ctl.step(v, i))
        powers[k] = v * i
    return powers


def main() -> None:
    common.warn_untuned(label for label, *_ in ALGORITHMS)
    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    fig.suptitle("Dynamic MPPT response — 2× Hissuma PSF10MONO series", fontweight="bold")
    colors = plt.rcParams["axes.prop_cycle"].by_key()["color"]
    time_ms = np.arange(N_STEPS) * CONTROL_PERIOD_MS

    mpp_sdk.metrics.print_methodology_warning()
    header = (
        f"\n{'Scenario':<28}{'Algorithm':<14}{'η energy':<10}"
        f"{'η final':<10}{'settle [ms]':<13}{'ripple [W]':<11}"
    )
    print(header)
    print("-" * len(header))

    for ax, (title, panel_fn) in zip(axes, SCENARIOS, strict=True):
        panel = panel_fn()
        p_mpp = panel.mpp()[2]
        ax.axhline(p_mpp, color="k", lw=1, ls="--", label=f"global MPP = {p_mpp:.2f} W")
        for (label, make_ctl), color in zip(ALGORITHMS, cycle(colors), strict=False):
            powers = run(make_ctl, panel_fn())
            ax.plot(time_ms, powers, label=label, color=color, lw=1.2)
            m = mpp_sdk.metrics.summarize(powers, p_mpp, dt=CONTROL_PERIOD_MS, last_n=100)
            settle = "—" if m["settling_time"] is None else f"{m['settling_time']:.0f}"
            print(
                f"{title:<27} {label:<14}{m['tracking_efficiency'] * 100:6.2f} %  "
                f"{m['final_efficiency'] * 100:6.2f} %  {settle:>9}    "
                f"{m['steady_state_ripple']:8.3f}"
            )
        ax.set_title(title)
        ax.set_xlabel("Time [ms]")
        ax.set_ylabel("Power [W]")
        ax.legend(fontsize=8)
        ax.grid(True, alpha=0.3)
        ax.set_ylim(bottom=0)

    out = Path(__file__).parent / "output" / "compare_dynamic.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out, dpi=120)
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()
