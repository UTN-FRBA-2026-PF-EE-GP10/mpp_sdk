"""Regenerate the Quint traces of the MPPT models, or check their invariants.

Both need the ``quint`` command (tested with 0.35.0). The pytest replay of the
committed traces does not.

    uv run python scripts/quint_mppt.py traces
    uv run python scripts/quint_mppt.py check
    uv run python scripts/quint_mppt.py verify   # bounded model checking, also needs Java
"""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MODEL_DIR = REPO / "quint" / "mppt"
TRACE_DIR = MODEL_DIR / "traces"
FIRMWARE_DIR = REPO / "firmware" / "mppt-po" / "tests" / "fixtures"
PROBE_DIR = REPO / "firmware" / "mppt-probe" / "tests" / "fixtures"

# name: (model file, instance, seed, steps). The name prefix picks the replay.
TRACES = {
    "local_panel": ("local_sys", "local_panel", 1, 120),
    "local_wide": ("local_sys", "local_wide", 2, 120),
    "local_chaos": ("local_sys", "local_chaos", 3, 150),
    "scan_bench": ("scan_and_track", "scan_bench", 1, 160),
    "scan_fast": ("scan_and_track", "scan_fast", 2, 100),
    "scan_chaos": ("scan_and_track", "scan_chaos", 3, 120),
    "pso_bench": ("particle_swarm", "pso_bench", 1, 160),
    "pso_fast": ("particle_swarm", "pso_fast", 2, 100),
    "pso_chaos": ("particle_swarm", "pso_chaos", 3, 150),
    "aee_bench": ("explore_exploit", "aee_bench", 1, 160),
    "aee_fast": ("explore_exploit", "aee_fast", 9, 150),
    "aee_mid": ("explore_exploit", "aee_mid", 4, 100),
    "aee_chaos": ("explore_exploit", "aee_chaos", 3, 150),
    "local_drift": ("local_sys", "local_drift", 4, 150),
    "scan_drift": ("scan_and_track", "scan_drift", 4, 160),
    "probe_bench": ("probe_and_track", "probe_bench", 1, 160),
    "probe_fast": ("probe_and_track", "probe_fast", 2, 100),
    "probe_chaos": ("probe_and_track", "probe_chaos", 3, 120),
    "probe_drift": ("probe_and_track", "probe_drift", 4, 160),
    "pso_drift": ("particle_swarm", "pso_drift", 4, 160),
    "aee_drift": ("explore_exploit", "aee_drift", 4, 160),
}
# Trace state variables that the replay reads.
KEEP = ("cfg", "light", "obs", "params", "po", "ic", "ap", "s")

_SAFE = "duty_in_bounds search_ends sizes_bounded no_spurious_restart"
_AEE_SAFE = f"{_SAFE} handoff_was_measured"
# (model file, instance, invariants, samples, steps, expected to hold)
CHECKS = [
    *(
        ("local_sys", m, "duty_in_bounds adaptive_step_in_bounds", 1000, 150, True)
        for m in ("local_panel", "local_wide", "local_chaos", "local_drift")
    ),
    ("local_sys", "local_wide", "not_frozen_at_limit", 5000, 150, False),
    *(
        (f, f"{n}_{kind}", inv, 1000, 200, True)
        for f, n, inv in (
            ("scan_and_track", "scan", _SAFE),
            ("particle_swarm", "pso", f"{_SAFE} best_is_kept"),
            ("explore_exploit", "aee", _AEE_SAFE),
            ("probe_and_track", "probe", _SAFE),
        )
        for kind in ("bench", "fast", "chaos", "drift")
    ),
    # Long runs: stored points get old.
    *(
        (f, f"{n}_drift", inv, 20, 3000, True)
        for f, n, inv in (
            ("scan_and_track", "scan", _SAFE),
            ("particle_swarm", "pso", f"{_SAFE} best_is_kept"),
            ("explore_exploit", "aee", _AEE_SAFE),
            ("probe_and_track", "probe", _SAFE),
        )
    ),
    ("explore_exploit", "aee_bench", "full_search_near_peak", 1000, 400, True),
    ("explore_exploit", "aee_fast", "dark_never_stored", 1000, 200, False),
    ("explore_exploit", "aee_bench", "recall_near_peak", 1000, 400, False),
    ("explore_exploit", "aee_bench", "settled_near_peak", 1000, 400, False),
    ("explore_exploit", "aee_mid", "settled_near_peak", 2000, 120, False),
    ("scan_and_track", "scan_bench", "settled_near_peak", 1000, 400, False),
    ("scan_and_track", "scan_mid", "settled_near_peak", 2000, 120, False),
    ("particle_swarm", "pso_bench", "settled_near_peak", 1000, 400, False),
    ("particle_swarm", "pso_mid", "settled_near_peak", 2000, 120, False),
    ("probe_and_track", "probe_bench", "settled_near_peak", 1000, 400, False),
    ("probe_and_track", "probe_mid", "settled_near_peak", 2000, 120, False),
]

# (model file, instance, invariants, steps). Bounded checks with `quint verify`: every
# execution of at most `steps` actions, not a sample. In the `chaos` instances the
# readings are any values of a small set, not a panel. Only cases that end in minutes.
_BOUNDS = "duty_in_bounds search_ends sizes_bounded"
BOUNDED = [
    ("local_sys", "local_chaos", "duty_in_bounds adaptive_step_in_bounds", 10),
    # More steps than a whole search (10 and 18), or `search_ends` cannot fail.
    ("scan_and_track", "scan_chaos", _BOUNDS, 12),
    ("particle_swarm", "pso_chaos", _BOUNDS, 20),
    ("probe_and_track", "probe_chaos", _BOUNDS, 10),
]


def model_hash() -> str:
    """Hash of all model sources, to find traces that are older than a model."""
    digest = hashlib.sha256()
    for path in sorted(MODEL_DIR.glob("*.qnt")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def decode(value):
    """ITF JSON to plain Python values."""
    if isinstance(value, dict):
        if "#bigint" in value:
            return int(value["#bigint"])
        return {k: decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode(v) for v in value]
    return value


def load_trace(name: str) -> list[dict]:
    """The states of a committed trace."""
    return decode(json.loads((TRACE_DIR / f"{name}.itf.json").read_text())["states"])


def _short(name: str) -> str:
    return name if name.startswith("mbt::") else name.split("::")[-1]


def normalise(itf: dict, name: str) -> str:
    """Small and stable ITF: one state per line and only what the replay reads.

    Integers are plain JSON numbers, names have no module prefix, there are no
    timestamps, and the constant settings are only in the first state.
    """
    states = []
    for n, state in enumerate(itf["states"]):
        wanted = {"mbt::actionTaken", *KEEP} - ({"cfg", "params"} if n else set())
        short = {_short(k): decode(v) for k, v in state.items() if _short(k) in wanted}
        states.append(json.dumps(short, separators=(",", ":")))
    meta = json.dumps({"format": "ITF", "source": name, "models": model_hash()})
    return f'{{"#meta":{meta},"states":[\n' + ",\n".join(states) + "\n]}\n"


def firmware_csv(states: list[dict]) -> str:
    """The fixed-step P&O part of a local trace, for the firmware crate."""
    p = states[0]["params"]
    lines = [
        "step,min_duty,max_duty,initial_duty",
        f"{p['step']},{p['min_duty']},{p['max_duty']},{p['initial_duty']}",
        "v_mv,i_ma,duty_u16",
    ]
    for state in states[1:]:
        if state["mbt::actionTaken"] == "tick":
            o = state["obs"]["po"]
            lines.append(f"{o['v']},{o['i']},{o['duty']}")
    return "\n".join(lines) + "\n"


def probe_csv(states: list[dict]) -> str:
    """The decisions of a Probe&Track trace, for the firmware crate."""
    c = states[0]["cfg"]
    head = [states[0]["s"]["duty"], *c["probes"], c["track_step"], c["min_duty"], c["max_duty"]]
    lines = [
        "initial,p0,p1,p2,track_step,min_duty,max_duty,th,samples,rescan",
        ",".join(map(str, [*head, c["th"], c["samples"], c["rescan"]])),
        "v_mv,i_ma,duty_u16",
    ]
    for state in states[1:]:
        if state["mbt::actionTaken"] == "tick":
            lines.append(f"{state['obs']['v']},{state['obs']['i']},{state['s']['duty']}")
    return "\n".join(lines) + "\n"


def _quint(model: str, instance: str, *args: str) -> subprocess.CompletedProcess:
    cmd = ["quint", "run", f"{model}.qnt", f"--main={instance}", *args, "--verbosity=1"]
    return subprocess.run(cmd, cwd=MODEL_DIR, capture_output=True, text=True, check=False)


def write_traces() -> None:
    TRACE_DIR.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for name, (model, instance, seed, steps) in TRACES.items():
            raw = Path(tmp) / f"{name}.itf.json"
            run = _quint(
                model,
                instance,
                "--mbt",
                f"--seed={seed}",
                "--max-samples=1",
                f"--max-steps={steps}",
                f"--out-itf={raw}",
            )
            if run.returncode != 0:
                sys.exit(f"{name}: {run.stdout}{run.stderr}")
            text = normalise(json.loads(raw.read_text()), name)
            (TRACE_DIR / f"{name}.itf.json").write_text(text)
            print(f"{name}: {len(text) // 1024} kB")
            if name.startswith("local_"):
                csv = firmware_csv(load_trace(name))
                (FIRMWARE_DIR / f"quint_{name}.csv").write_text(csv)
            if name.startswith("probe_"):
                (PROBE_DIR / f"quint_{name}.csv").write_text(probe_csv(load_trace(name)))


def check() -> None:
    failed = 0
    for model, instance, invariants, samples, steps, holds in CHECKS:
        run = _quint(
            model,
            instance,
            "--invariants",
            *invariants.split(),
            "--seed=1",
            f"--max-samples={samples}",
            f"--max-steps={steps}",
        )
        out = run.stdout + run.stderr
        got = run.returncode == 0
        # A failed run that is not a violation is a broken model.
        ok = got == holds and (got or "Invariant violated" in out)
        failed += not ok
        result = "holds" if got else "violated"
        print(f"{'ok  ' if ok else 'FAIL'} {instance:12} {result:8} {invariants}")
        if not ok:
            print(out[-2000:])
    sys.exit(1 if failed else 0)


def verify() -> None:
    """Needs Java. Quint downloads the Apalache checker on first use."""
    failed = 0
    for model, instance, invariants, steps in BOUNDED:
        cmd = ["quint", "verify", str(MODEL_DIR / f"{model}.qnt"), f"--main={instance}"]
        cmd += ["--invariants", *invariants.split(), f"--max-steps={steps}"]
        start = time.monotonic()
        # The checker writes its `_apalache-out` folder in the working directory.
        with tempfile.TemporaryDirectory() as tmp:
            run = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True, check=False)
        ok = run.returncode == 0
        failed += not ok
        seconds = time.monotonic() - start
        print(
            f"{'ok  ' if ok else 'FAIL'} {instance:12} {steps:3} steps "
            f"{seconds:4.0f} s  {invariants}"
        )
        if not ok:
            print((run.stdout + run.stderr)[-2000:])
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("traces", "check", "verify"))
    {"traces": write_traces, "check": check, "verify": verify}[parser.parse_args().command]()
