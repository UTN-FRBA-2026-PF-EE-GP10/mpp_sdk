"""Run the AEE on the Pico and check its duties against the Python AEE.

Run it on the Pi with the workbench server stopped, because both use SPI:

    sudo systemctl stop mpp-workbench
    uv run python scripts/pico_tracker.py --duration 25 --lamp-power 0.59

It saves the run like the harness does and replays the recorded V and I
through the Python class. The exit code is 1 if the two do not agree.
"""

from __future__ import annotations

import argparse
import signal
import time
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path

from harness.common import AEE_V2_CHANGES, BENCH_TUNING
from mpp_sdk.algorithms import AntExploreExploit
from mpp_sdk.io import SpiMcuSource, TrackerStatus
from mpp_sdk.runs import RunRecord, RunSample, default_dir, save

_POLL_S = 0.02
_TRACKER_PERIOD_S = 0.1
_RELAY_RELEASE_S = 0.1  # the firmware takes about 20 ms
# The settings of Config::BENCH in firmware/mppt-aee. The harness adds the limits.
# With AEE_V2_CHANGES they are Config::BENCH_V2.
_SETTINGS = BENCH_TUNING["params"]["AEE"] | {"min_duty": 0.1, "max_duty": 0.9}
# Duties travel as a u16.
_DUTY_TOLERANCE = 2 / 65535


def record(source: SpiMcuSource, duration_s: float) -> tuple[list, int, str | None]:
    """Collect the steps for ``duration_s``. Returns samples, missed steps and
    the reason if the tracker stopped before the end."""
    samples: list[RunSample] = []
    missed = 0
    seq = 0
    started = time.monotonic()
    while (t := time.monotonic() - started) < duration_s:
        status: TrackerStatus | None = source.tracker_status()
        if status is not None:
            if not status.running:
                return samples, missed, status.stop_reason
            new = (status.seq - seq) % 256
            if new:
                missed += new - 1
                seq = status.seq
                samples.append(RunSample(t, status.voltage, status.current, status.duty))
        time.sleep(_POLL_S)
    return samples, missed, None


def disagreements(samples: list, initial_duty: float, settings: dict = _SETTINGS) -> int:
    """Steps where the Python AEE commands another duty than the Pico did."""
    python = AntExploreExploit(**settings, initial_duty=initial_duty)
    return sum(abs(python.step(s.voltage, s.current) - s.duty) > _DUTY_TOLERANCE for s in samples)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--duration", type=float, default=25.0, help="seconds")
    parser.add_argument("--initial-duty", type=float, default=0.5)
    parser.add_argument("--v2", action="store_true", help="run AEE v2")
    parser.add_argument("--lamp-power", type=float, help="turn the lamp on at this power (0 to 1)")
    parser.add_argument("--warmup", type=float, default=3.0, help="lamp warm-up, s")
    parser.add_argument("--bus", type=int, default=0)
    parser.add_argument("--device", type=int, default=0)
    parser.add_argument("--out", type=Path, help="directory for the run record")
    args = parser.parse_args()
    settings = _SETTINGS | AEE_V2_CHANGES if args.v2 else _SETTINGS
    name = "AEE v2" if args.v2 else "AEE"
    # `timeout` and systemd send SIGTERM: run the same cleanup as Ctrl-C.
    signal.signal(signal.SIGTERM, signal.default_int_handler)

    with SpiMcuSource(bus=args.bus, device=args.device) as source:
        source.configure(vin_range="mid", vout_range="mid")
        # A sweep leaves the panel on the tracer, and the Pico then refuses to start.
        source.release_relay()
        time.sleep(_RELAY_RELEASE_S)
        lamp = nullcontext()
        if args.lamp_power is not None:
            lamp = source.lamp_window(
                power=args.lamp_power, max_on_s=args.warmup + args.duration + 5.0
            )
        with lamp:
            if args.lamp_power is not None:
                time.sleep(args.warmup)
            source.start_tracker(args.initial_duty, v2=args.v2)
            try:
                samples, missed, stopped = record(source, args.duration)
            finally:
                source.soft_stop()

    if not samples:
        print(f"no steps received, stop reason: {stopped}")
        return 1
    path = save(
        RunRecord(
            captured_at=datetime.now(UTC),
            label="aee-v2-on-pico" if args.v2 else "aee-on-pico",
            algorithm=f"{name} (Pico)",
            samples=tuple(samples),
            aborted=stopped is not None,
            notes=f"stopped: {stopped}" if stopped else "",
            source="hardware",
            settings={
                "algorithm_params": settings,
                "initial_duty": args.initial_duty,
                "control_period_ms": _TRACKER_PERIOD_S * 1000,
                "lamp_power": args.lamp_power,
            },
        ),
        args.out or default_dir(),
    )

    last = samples[-1]
    print(f"{len(samples)} steps, {missed} missed, saved to {path}")
    print(f"last: {last.voltage:.2f} V, {last.voltage * last.current:.2f} W, duty {last.duty:.3f}")
    if stopped:
        print(f"the tracker stopped early: {stopped}")
    if missed:
        print("cannot compare with Python: steps are missing")
        return 1
    wrong = disagreements(samples, args.initial_duty, settings)
    print(f"Python AEE disagrees on {wrong} of {len(samples)} duties")
    return 1 if wrong or stopped else 0


if __name__ == "__main__":
    raise SystemExit(main())
