"""Simulated one-hour session: the real algorithms on `PvString` through `SimulatedSource`.

Two panels in series. At 57 degrees panel B gets less light than A, so the power
curve has a local peak near 16 V and the best peak near 35 V. No hardware data.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

import mpp_sdk
from mpp_sdk.curves.record import CurveRecord, PanelSetup
from mpp_sdk.models.string import PvString
from mpp_sdk.reports import load_from_directory
from mpp_sdk.runs.record import RunRecord, RunSample
from mpp_sdk.sessions import get_protocol, plan_session
from tests.dynamic_session import BENCH, WHEN

DT = 0.1
STEP = 0.005  # duty step of the bench runs
MAKE = {
    "P&O": lambda d0: mpp_sdk.PerturbAndObserve(d0, step_size=STEP),
    "InCond": lambda d0: mpp_sdk.IncrementalConductance(d0, step_size=STEP),
    "Fuzzy": lambda d0: mpp_sdk.FuzzyLogic(d0, e_scale=0.1, max_step=STEP),
    "Scan&Track": lambda d0: mpp_sdk.ScanAndTrack(d0, track_step=STEP),
    "PSO": lambda d0: mpp_sdk.ParticleSwarm(d0, track_step=STEP),
}


def panel(light_a: float, light_b: float):
    diodes = [
        mpp_sdk.IdealSingleDiode(photocurrent=0.11 * x, cells_in_series=26)
        for x in (light_a, light_b)
    ]
    return mpp_sdk.TabulatedPanel(PvString(diodes))


STATIC = {"b90": (1.0, 0.95), "b57": (1.0, 0.7)}
LEVEL = {"l100": 1.0, "l060": 0.6, "l042": 0.42}


def curve(model, label: str) -> CurveRecord:
    v = np.linspace(0, model.open_circuit_voltage, 60)
    points = tuple((float(x), float(y)) for x, y in zip(v, model.current(v), strict=True))
    return CurveRecord(
        captured_at=WHEN,
        label=label,
        measurement="sweep",
        panels=(PanelSetup("B", 90.0),),
        points=points,
        source="hardware",
    )


def simulate(algorithm: str, plateaus, d0: float, seconds: float, label: str = "run") -> RunRecord:
    """Closed loop. `plateaus` is a list of `(start_s, model)`."""
    sources = [
        (start, mpp_sdk.SimulatedSource(m, mpp_sdk.SEPICConverter(), 50.0, d0))
        for start, m in plateaus
    ]
    controller, duty, samples = MAKE[algorithm](d0), d0, []
    for k in range(round(seconds / DT) + 1):
        t = k * DT
        source = [s for start, s in sources if t >= start - 1e-9][-1]
        source.write(duty)
        v, i = source.read()
        samples.append(RunSample(t=t, voltage=v, current=i, duty=duty))
        duty = controller.step(v, i)
    return RunRecord(
        captured_at=WHEN,
        label=label,
        algorithm=algorithm,
        samples=tuple(samples),
        settings={"initial_duty": d0},
    )


def build():
    """Return `(session, curves, runs)` of the finished one-hour protocol."""
    session, _, _ = load_from_directory(BENCH)
    plan = plan_session(get_protocol("one-hour"), seed=3, lamp={"alpha_deg": 60})
    static = {k: panel(*x) for k, x in STATIC.items()}
    levels = {k: panel(x, 0.95 * x) for k, x in LEVEL.items()}
    results, curves, runs = {}, {}, {}
    for item in plan.items:
        if item.kind == "sweep":
            model = static.get(item.block) or levels[item.id.rsplit("-", 1)[1]]
            curves[f"curve_{item.id}"] = curve(model, item.id)
            results[item.id] = {"status": "done", "curve_id": f"curve_{item.id}"}
        elif item.kind == "run":
            if item.lamp_profile:
                plateaus = [
                    (p["start_s"], levels[p["curve_ref"].rsplit("-", 1)[1]])
                    for p in item.lamp_profile
                ]
            else:
                plateaus = [(0.0, static[item.block])]
            run = simulate(
                item.algorithm, plateaus, item.initial_duty or 0.5, item.duration_s, item.name
            )
            ref = f"curve_{item.curve_ref}" if item.curve_ref else None
            runs[f"run_{item.name}"] = replace(run, curve_ref=ref)
            results[item.id] = {"status": "done", "run_id": f"run_{item.name}"}
    session = replace(session, plan=plan.to_dict(), results=results, protocol_id="one-hour")
    return session, curves, runs
