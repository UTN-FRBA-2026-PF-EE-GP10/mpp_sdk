"""Write the Probe&Track cross-check fixtures for firmware/mppt-probe.

Runs the Python class on the simulated shaded strings of ``gen_aee_traces.py``. Duties are
whole u16 counts (65536 is 1.0) and the class reads whole mV and mA, so the float
reference matches the Rust integers exactly.

    uv run python scripts/gen_probe_traces.py
"""

from __future__ import annotations

import random
from pathlib import Path

from harness.common import BENCH_TUNING
from mpp_sdk.algorithms.probe_and_track import ProbeAndTrack
from mpp_sdk.converters.sepic import SEPICConverter
from mpp_sdk.io.simulated import SimulatedSource
from mpp_sdk.models.ideal import IdealSingleDiode
from mpp_sdk.models.string import PvString
from mpp_sdk.models.tabulated import TabulatedPanel
from scripts.gen_aee_traces import SCENARIOS

FIXTURE_DIR = (
    Path(__file__).resolve().parent.parent / "firmware" / "mppt-probe" / "tests" / "fixtures"
)
SCALE = 65536
PROBES = (9830, 22938, 36045)
BENCH_STEP = round(BENCH_TUNING["params"]["Probe&Track"]["track_step"] * SCALE)

# name -> (track step, min duty, max duty, rescan period), duties in counts
CASES = {
    "bench": (BENCH_STEP, 6554, 58982, None),
    "default": (66, 3277, 62258, None),
    "rescan": (BENCH_STEP, 6554, 58982, 25),
}


def tracker(step: int, min_duty: int, max_duty: int, rescan: int | None) -> ProbeAndTrack:
    restart = {
        k: BENCH_TUNING["params"]["Probe&Track"][k]
        for k in ("restart_threshold", "restart_samples")
    }
    return ProbeAndTrack(
        initial_duty=0.5,
        probe_duties=tuple(p / SCALE for p in PROBES),
        track_step=step / SCALE,
        min_duty=min_duty / SCALE,
        max_duty=max_duty / SCALE,
        rescan_period=rescan,
        **restart,
    )


def simulate(algo: ProbeAndTrack, scenario, limits: tuple[float, float], seed: int):
    """Yield one ``(v_mv, i_ma, duty)`` row per control step."""
    rng = random.Random(seed)
    converter = SEPICConverter(*limits)
    duty = 0.5
    for steps, *currents in scenario:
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
            duty = algo.step(float(v_mv), float(i_ma))
            yield v_mv, i_ma, round(duty * SCALE)


def render() -> dict[str, str]:
    out = {}
    for name, (step, min_duty, max_duty, rescan) in CASES.items():
        lines = ["v_mv,i_ma,duty_u16"]
        for seed, (title, scenario) in enumerate(SCENARIOS.items()):
            algo = tracker(step, min_duty, max_duty, rescan)
            lines.append(f"# {title}")
            limits = (min_duty / SCALE, max_duty / SCALE)
            lines += [f"{v},{i},{d}" for v, i, d in simulate(algo, scenario, limits, seed)]
        out[f"probe_sim_{name}.csv"] = "\n".join(lines) + "\n"
    return out


def main() -> None:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in render().items():
        (FIXTURE_DIR / name).write_text(text)
        print(f"wrote {name}")


if __name__ == "__main__":
    main()
