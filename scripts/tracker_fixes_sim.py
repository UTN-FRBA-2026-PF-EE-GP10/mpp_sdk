"""Compare the opt-in tracker fixes with the default trackers, in simulation only.

Same plant, cases, noise and frozen ``BENCH_TUNING`` as ``scripts/shade_sim.py``.
Each variant adds opt-in parameters to the frozen settings.

It prints three tables: the invariant test families without noise, the shade cases
with noise, and steady light with ``verify_tolerance``.

Usage::

    uv run python scripts/tracker_fixes_sim.py
"""

import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

import mpp_sdk
import tests.test_tracker_invariants as invariants
from harness.common import BENCH_TUNING
from mpp_sdk.io.simulated import SimulatedSource
from mpp_sdk.models.base import PanelModel
from scripts.shade_sim import (
    CHANGING_SEGMENT_S,
    TAIL_FRACTION,
    Scenario,
    _FittedSepic,
    _Switch,
    bench_case,
    fit_load,
    run,
    scenarios,
)
from scripts.tune_trackers import NOISE_I, NOISE_V, PERIOD_S, SEARCH, TAUS_S

SEEDS = tuple(range(10))
# Fixed before the first run. Not tuned.
VERIFY = {"verify_tolerance": 0.1}
TWO = {"two_sided_accept": True}
# A plain larger tracking step, an existing setting. For the slow climb of AEE.
WIDE = {"track_step": 2 * BENCH_TUNING["params"]["AEE"]["track_step"]}
ESCAPE = {"escape_limits": True}
CLASSES = {
    "P&O": mpp_sdk.PerturbAndObserve,
    "Adaptive P&O": mpp_sdk.AdaptivePerturbAndObserve,
    "InCond": mpp_sdk.IncrementalConductance,
    "Scan&Track": mpp_sdk.ScanAndTrack,
    "PSO": mpp_sdk.ParticleSwarm,
    "AEE": mpp_sdk.AntExploreExploit,
}
VARIANTS = [
    ("P&O", "default", {}),
    ("P&O", "escape", ESCAPE),
    ("Adaptive P&O", "default", {}),
    ("Adaptive P&O", "escape", ESCAPE),
    ("InCond", "default", {}),
    ("InCond", "escape", ESCAPE),
    ("Scan&Track", "default", {}),
    ("Scan&Track", "verify", VERIFY),
    ("PSO", "default", {}),
    ("PSO", "verify", VERIFY),
    ("AEE", "default", {}),
    ("AEE", "two-sided", TWO),
    ("AEE", "verify", VERIFY),
    ("AEE", "two-sided + verify", {**TWO, **VERIFY}),
    ("AEE", "track_step x2", WIDE),
    ("AEE", "two-sided + x2", {**TWO, **WIDE}),
    ("AEE", "two fixes + x2", {**TWO, **VERIFY, **WIDE}),
]
# Ticks of the light change in the "change during a search" cases.
CHANGE_TICKS = tuple(range(1, 25, 2))


def make(label: str, extra: dict, start: float, seed: int):
    params = {**BENCH_TUNING["params"][label], **extra}
    if label == "PSO":
        params["seed"] = seed
    return CLASSES[label](initial_duty=start, min_duty=0.1, max_duty=0.9, **params)


class _Dim(PanelModel):
    """A curve with its current scaled: the same shade in less light (an assumption)."""

    def __init__(self, panel: PanelModel, level: float) -> None:
        self._panel, self._level = panel, level

    def current(self, voltage):
        return self._level * self._panel.current(voltage)

    @property
    def open_circuit_voltage(self) -> float:
        return self._panel.open_circuit_voltage

    @property
    def short_circuit_current(self) -> float:
        return self._level * self._panel.short_circuit_current


def rising_light() -> Scenario:
    """The unshaded curve with the light going from 40 % to full, twice."""
    name, clear = scenarios()[0].segments[0]
    segments = [("dim", _Dim(clear, 0.4)), (name, clear)] * 2
    return Scenario("rising", "Rising light", segments, CHANGING_SEGMENT_S)


def during_search(label: str, extra: dict, load) -> float:
    """Mean power kept [%] when the curve changes at an early tick, both ways."""
    changing = scenarios()[0]
    clear, shaded = changing.segments[0], changing.segments[1]
    kept = []
    for pair in ((clear, shaded), (shaded, clear)):
        for tick in CHANGE_TICKS:
            for seed in SEEDS[:5]:
                controller = make(label, extra, 0.5, seed)
                kept.append(_switched(controller, pair, tick, load, seed))
    return 100 * float(np.mean(kept))


def _switched(controller, segments, tick: int, load, seed: int) -> float:
    """One run whose curve changes at step `tick`. Power kept in the last 30%."""
    before, after = segments[0][1], segments[1][1]
    switch = _Switch(before)
    source = mpp_sdk.BenchLikeSource(
        SimulatedSource(switch, _FittedSepic(*load), 1.0, initial_duty=0.5),
        sample_period_s=0.1,
        settle_tau_s=TAUS_S[seed % len(TAUS_S)],
        exchange_period_s=PERIOD_S,
        v_step=1e-3,
        i_step=1e-3,
    )
    noise = np.random.default_rng(seed)
    steps = int(12.0 / PERIOD_S)
    power = []
    for k in range(steps):
        v, i = source.read()
        power.append(v * i)
        duty = controller.step(
            max(0.0, v + noise.normal(0.0, NOISE_V)), max(0.0, i + noise.normal(0.0, NOISE_I))
        )
        if k + 1 >= tick:
            switch.panel = after
        source.write(duty)
    tail = int(steps * TAIL_FRACTION)
    return float(np.mean(power[-tail:]) / after.mpp(4001)[2])


# Start duty of the family runs: local trackers at the upper limit, searches mid-range.
FAMILY_START = {label: 0.5 if label in SEARCH else 0.9 for label in CLASSES}


def _family(job) -> str:
    """One cell: runs that end below 85 % of the best power, out of the runs judged."""
    label, extra, family = job
    # The trackers of the invariant tests are built from this dict, not from BENCH_TUNING.
    params = invariants.PARAMS
    frozen = params[label]
    # Add the options for this cell only.
    params[label] = {**frozen, **extra}
    # The checks per step assume the default search length.
    check, invariants._check_step = invariants._check_step, lambda *args: 0
    try:
        if label in invariants.LOCAL and family == "shade":
            return "-"
        bad, judged = invariants._judge(label, family, FAMILY_START[label])
    finally:
        params[label], invariants._check_step = frozen, check
    return f"{bad}/{judged}"


def families_table() -> None:
    families = list(invariants.FAMILIES)
    jobs = [(label, extra, family) for label, _, extra in VARIANTS for family in families]
    with ProcessPoolExecutor() as pool:
        cells = iter(pool.map(_family, jobs))
    print("| Tracker | Variant | " + " | ".join(families) + " |")
    print("|---" * (len(families) + 2) + "|")
    for label, name, _ in VARIANTS:
        row = [next(cells) for _ in families]
        print(f"| {label} | {name} | " + " | ".join(row) + " |", flush=True)


STEADY_SEEDS = tuple(range(30))
STEADY_STEPS = 200


def _steady(label: str, extra: dict, panel: PanelModel, load, seed: int) -> tuple[bool, float]:
    """One run in steady light: did it search again in the check, and energy kept."""
    controller = make(label, extra, 0.5, seed)
    source = mpp_sdk.BenchLikeSource(
        SimulatedSource(panel, _FittedSepic(*load), 1.0, initial_duty=0.5),
        sample_period_s=0.1,
        settle_tau_s=TAUS_S[seed % len(TAUS_S)],
        exchange_period_s=PERIOD_S,
        v_step=1e-3,
        i_step=1e-3,
    )
    noise = np.random.default_rng(seed)
    again, power = False, []
    for _ in range(STEADY_STEPS):
        v, i = source.read()
        power.append(v * i)
        source.write(
            controller.step(
                max(0.0, v + noise.normal(0.0, NOISE_V)), max(0.0, i + noise.normal(0.0, NOISE_I))
            )
        )
        # No default: a moved field must fail here, not count as zero.
        check = controller._check
        again = again or (check is not None and check._rechecks > 0)
    return again, float(np.mean(power) / panel.mpp(4001)[2])


def start_table() -> None:
    """The step family from other start duties: verify depends on the duty it checks."""
    # Imported here: the invariant tests are the definition of the family.
    from tests.test_tracker_invariants import FAMILIES, _fraction, _read

    lights = list(FAMILIES["steps"]())
    print("| Start duty | Scan&Track | PSO | AEE, two-sided |")
    print("|---" * 4 + "|")
    for start in (0.1, 0.3, 0.5, 0.7, 0.9):
        cells = []
        for label, extra in (("Scan&Track", {}), ("PSO", {}), ("AEE", TWO)):
            counts = []
            for fix in ({}, VERIFY):
                bad = 0
                for run_lights in lights:
                    params = {**BENCH_TUNING["params"][label], **extra, **fix}
                    controller = CLASSES[label](
                        initial_duty=start, min_duty=0.1, max_duty=0.9, **params
                    )
                    duty, tail = controller.duty, []
                    for light in run_lights:
                        duty = controller.step(*_read(duty, light))
                        tail.append(_fraction(duty, light))
                    bad += min(tail[-20:]) < 0.85
                counts.append(bad)
            cells.append(f"{counts[0]} to {counts[1]}")
        print(f"| {start} | " + " | ".join(cells) + " |", flush=True)


def steady_table(load) -> None:
    segments = scenarios()[0].segments
    clear, shaded = segments[0][1], segments[1][1]
    lights = [
        ("clear 100 %", clear),
        ("clear 40 %", _Dim(clear, 0.4)),
        ("clear 10 %", _Dim(clear, 0.1)),
        ("shaded 100 %", shaded),
        ("shaded 20 %", _Dim(shaded, 0.2)),
    ]
    print("| Tracker | Light | Runs that search again | Energy default | Energy verify |")
    print("|---" * 5 + "|")
    for label in ("Scan&Track", "PSO", "AEE"):
        for light, panel in lights:
            base = [_steady(label, {}, panel, load, s) for s in STEADY_SEEDS]
            fixed = [_steady(label, VERIFY, panel, load, s) for s in STEADY_SEEDS]
            energy = [100 * np.mean([e for _, e in r]) for r in (base, fixed)]
            print(
                f"| {label} | {light} | {sum(a for a, _ in fixed)}/{len(fixed)} | "
                f"{energy[0]:.1f} | {energy[1]:.1f} |",
                flush=True,
            )


def main() -> None:
    for table in (families_table, start_table):
        print(f"running {table.__name__}", file=sys.stderr, flush=True)
        table()
    load = fit_load()
    cases = [*scenarios(), rising_light(), bench_case()]
    heads = [c.key for c in cases]
    print("| Tracker | Variant | " + " | ".join(heads) + " | change in search |")
    print("|---" * (len(heads) + 3) + "|")
    for label, name, extra in VARIANTS:
        cells = []
        for case in cases:
            starts = (0.5,) if label in SEARCH else case.local_starts
            results = [
                run(case, make(label, extra, start, seed), start, seed, load)
                for start in starts
                for seed in SEEDS
            ]
            hits = [h for r in results for h in r["hits"] if h is not None]
            energy = 100 * np.mean([r["energy"] for r in results])
            cells.append(f"{energy:.1f}" + (f" ({sum(hits)}/{len(hits)})" if hits else ""))
        cells.append(f"{during_search(label, extra, load):.1f}")
        print(f"| {label} | {name} | " + " | ".join(cells) + " |", flush=True)
    steady_table(load)


if __name__ == "__main__":
    main()
