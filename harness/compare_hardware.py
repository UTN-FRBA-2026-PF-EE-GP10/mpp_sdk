"""Compare recorded hardware runs with a simulation of the same captured curve.

Each run is simulated with the same algorithm, start duty, number of control
steps and load, on the reference curve of that run (``MeasuredPanel`` behind
the ideal SEPIC). Nothing is fitted to the hardware results. The text is in
``docs/hardware_v1/hardware_vs_simulation.md``.

Run with::

    uv run mpp-sdk compare-hardware
"""

from pathlib import Path

import numpy as np

from harness import common
from mpp_sdk.converters.sepic import SEPICConverter
from mpp_sdk.curves import library as curve_library
from mpp_sdk.io.bench_like import BenchLikeSource
from mpp_sdk.io.simulated import SimulatedSource
from mpp_sdk.models.measured import MeasuredPanel
from mpp_sdk.runs import library as run_library

DATA_DIR = Path(__file__).parent.parent / "data" / "bench" / "two_panels_50R_20261017"
LOAD_OHM = 50.0
TAIL = 0.30  # steady state: last 30 % of a run, as in bench_session_metrics.md

# A run passes when all three are inside these limits.
TOL_ETA_POINTS = 5.0  # efficiency, percentage points
TOL_V_FRACTION = 0.05  # settled voltage, fraction of the curve Voc
TOL_DUTY = 0.02  # settled duty, ten 0.002 steps

# These start from a fixed duty that the operator chose. The others scan first.
_START_FROM_D0 = ("P&O", "Adaptive P&O", "InCond", "Fuzzy")


def settled(values) -> float:
    return float(np.mean(values[-max(1, round(TAIL * len(values))) :]))


def start_duty(run) -> float:
    """The first recorded duty is one small step away from the start duty."""
    return round(run.samples[0].duty, 2) if run.algorithm in _START_FROM_D0 else 0.5


def simulate(run, panel) -> tuple[list[float], list[float], list[float]]:
    """Return ``(V, P, D)`` traces with one entry per hardware sample."""
    specs = {s.label: s for s in common.algorithm_specs()}
    d0 = start_duty(run)
    algorithm = specs[run.algorithm].make(d0)
    period = run.samples[-1].t / len(run.samples)
    # No lag: the firmware waits for a settled reading. Only mV / mA rounding.
    source = BenchLikeSource(
        SimulatedSource(panel, SEPICConverter(), LOAD_OHM, initial_duty=d0),
        sample_period_s=period,
        settle_tau_s=0.0,
        exchange_period_s=period,
    )
    source.write(d0)
    volts, powers, duties = [], [], []
    for _ in run.samples:
        v, i = source.read()
        duty = algorithm.step(v, i)
        source.write(duty)
        volts.append(v)
        powers.append(v * i)
        duties.append(duty)
    return volts, powers, duties


def compare(data_dir: Path = DATA_DIR) -> list[dict]:
    rows = []
    for path in sorted(data_dir.glob("run_*.json")):
        run = run_library.load(path)
        panel = MeasuredPanel(curve_library.load(data_dir / f"{run.curve_ref}.json"))
        # Best sweep point, the reference that the data README uses.
        p_ref = max(v * i for v, i in panel.record.points)
        v_hw = [s.voltage for s in run.samples]
        p_hw = [s.voltage * s.current for s in run.samples]
        d_hw = [s.duty for s in run.samples]
        v_sim, p_sim, d_sim = simulate(run, panel)
        row = {
            "run": path.stem.removeprefix("run_"),
            "eta_hw": 100 * settled(p_hw) / p_ref,
            "eta_sim": 100 * settled(p_sim) / p_ref,
            "v_hw": settled(v_hw),
            "v_sim": settled(v_sim),
            "d_hw": settled(d_hw),
            "d_sim": settled(d_sim),
        }
        row["failed"] = [
            name
            for name, diff, limit in (
                ("eta", row["eta_sim"] - row["eta_hw"], TOL_ETA_POINTS),
                ("V", row["v_sim"] - row["v_hw"], TOL_V_FRACTION * panel.open_circuit_voltage),
                ("D", row["d_sim"] - row["d_hw"], TOL_DUTY),
            )
            if abs(diff) > limit
        ]
        rows.append(row)
    return rows


def format_table(rows: list[dict]) -> str:
    lines = [
        "| Run | eta hw | eta sim | V hw | V sim | D hw | D sim | Result |",
        "|-----|-------:|--------:|-----:|------:|-----:|------:|--------|",
    ]
    for r in rows:
        result = "pass" if not r["failed"] else "fail: " + ", ".join(r["failed"])
        lines.append(
            f"| {r['run']} | {r['eta_hw']:.1f} % | {r['eta_sim']:.1f} % "
            f"| {r['v_hw']:.1f} V | {r['v_sim']:.1f} V "
            f"| {r['d_hw']:.3f} | {r['d_sim']:.3f} | {result} |"
        )
    return "\n".join(lines)


def main() -> None:
    rows = compare()
    print(format_table(rows))
    for name in ("eta", "V", "D"):
        ok = sum(name not in r["failed"] for r in rows)
        print(f"{name} within tolerance: {ok}/{len(rows)}")
    print(f"all three within tolerance: {sum(not r['failed'] for r in rows)}/{len(rows)}")


if __name__ == "__main__":
    main()
