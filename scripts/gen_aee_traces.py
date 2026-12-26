"""Write the AEE cross-check fixtures for firmware/mppt-aee.

Two sources: the AEE runs recorded on the bench, and the Python class run on simulated
shaded strings. V and I are whole mV and mA. The duty column is the Python duty in u16
counts (65535 is 1.0), not rounded.

    uv run python scripts/gen_aee_traces.py
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from harness.common import AEE_V2_CHANGES, BENCH_TUNING
from mpp_sdk.algorithms.explore_exploit import AntExploreExploit
from mpp_sdk.converters.sepic import SEPICConverter
from mpp_sdk.io.simulated import SimulatedSource
from mpp_sdk.models.ideal import IdealSingleDiode
from mpp_sdk.models.string import PvString
from mpp_sdk.models.tabulated import TabulatedPanel

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_DIR = ROOT / "firmware" / "mppt-aee" / "tests" / "fixtures"
BENCH_DIRS = [
    ROOT / "data" / "bench" / f"two_panels_50R_20261226_{name}"
    for name in ("comparison", "replication")
]
SCALE = 65535
# The duty limits of the bench runs.
BENCH_SETTINGS = {**BENCH_TUNING["params"]["AEE"], "min_duty": 0.1, "max_duty": 0.9}
HEADER = "v_mv,i_ma,duty_counts"

# Each scenario is a list of (steps, photocurrent of panel 1 in A, of panel 2 in A).
SCENARIOS = {
    "steady": [(150, 0.55, 0.55)],
    "light_steps": [(80, 0.55, 0.55), (60, 0.2, 0.2), (60, 0.55, 0.55), (60, 0.2, 0.2)],
    "shade_moves": [
        (80, 0.55, 0.55),
        (80, 0.55, 0.2),
        (80, 0.55, 0.55),
        (80, 0.55, 0.2),
        (80, 0.2, 0.55),
        (80, 0.55, 0.08),
        (80, 0.55, 0.35),
        (80, 0.55, 0.55),
    ],
    "dark": [(80, 0.55, 0.3), (40, 0.0, 0.0), (80, 0.55, 0.3), (40, 0.002, 0.002), (80, 0.4, 0.4)],
    "ramp": [(2, 0.2 + 0.005 * k, 0.2 + 0.005 * k) for k in range(70)],
    # New light every few steps: restarts during a search and while it settles.
    "flicker": [(n, 0.1 + 0.05 * (n * 7 % 10), 0.1 + 0.05 * (n * 3 % 10)) for n in range(3, 40)],
}


def row(v_mv: int, i_ma: int, duty: float) -> str:
    return f"{v_mv},{i_ma},{duty * SCALE:.3f}"


def simulate(algo: AntExploreExploit, scenario, limits: tuple[float, float], seed: int):
    """Yield one fixture row per control step."""
    rng = random.Random(seed)
    converter = SEPICConverter(*limits)
    duty = 0.5
    for steps, *currents in scenario:
        # Tabulated, so that the pytest check of the fixtures stays fast.
        panel = TabulatedPanel(
            PvString(
                [IdealSingleDiode(photocurrent=max(a, 1e-6), cells_in_series=36) for a in currents],
                samples=200,
            ),
            n=200,
        )
        source = SimulatedSource(panel, converter, 50.0, duty, bisection_iterations=30)
        for _ in range(steps):
            source.write(duty)
            v, i = source.read()
            v_mv = max(0, round(v * 1000) + rng.randint(-20, 20))
            i_ma = max(0, round(i * 1000) + rng.choice((-1, 0, 0, 0, 1)))
            duty = algo.step(v_mv / 1000, i_ma / 1000)
            yield row(v_mv, i_ma, duty)


def sim_traces(settings: dict, limits: tuple[float, float]) -> str:
    lines = [HEADER]
    for seed, (name, scenario) in enumerate(SCENARIOS.items()):
        lines.append(f"# {name}")
        lines += simulate(AntExploreExploit(**settings), scenario, limits, seed)
    return "\n".join(lines) + "\n"


def bench_traces() -> str:
    lines = [HEADER]
    for folder in BENCH_DIRS:
        for path in sorted(folder.glob("run_*_aee_*.json")):
            run = json.loads(path.read_text())
            params = run["settings"]["algorithm_params"]
            if params != BENCH_SETTINGS or run["settings"]["initial_duty"] != 0.5:
                raise ValueError(f"{path.name} does not use the frozen settings")
            lines.append(f"# {folder.name.rsplit('_', 1)[1]} {path.stem.split('_2p_')[1]}")
            lines += [
                row(round(s["v"] * 1000), round(s["i"] * 1000), s["d"]) for s in run["samples"]
            ]
    return "\n".join(lines) + "\n"


def render() -> dict[str, str]:
    return {
        "aee_bench.csv": bench_traces(),
        "aee_sim_bench.csv": sim_traces(BENCH_SETTINGS, (0.1, 0.9)),
        "aee_sim_v2.csv": sim_traces(BENCH_SETTINGS | AEE_V2_CHANGES, (0.1, 0.9)),
        "aee_sim_default.csv": sim_traces({}, (0.05, 0.95)),
    }


def main() -> None:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in render().items():
        (FIXTURE_DIR / name).write_text(text)
        print(f"wrote {name}")


if __name__ == "__main__":
    main()
