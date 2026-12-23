"""Set the lamp dimmer through the Pico SPI link.

Usage:
    uv run python3 scripts/dimmer_set.py --alpha 120 --hold  # firing angle in degrees
    uv run python3 scripts/dimmer_set.py --power 0.3 --hold  # resistive power fraction
    uv run python3 scripts/dimmer_set.py --off
    uv run python3 scripts/dimmer_set.py --status

A command that turns the lamp on needs --hold, because the lamp goes off when
the script exits. --status sends no off command. With --hold the lamp
stays on for at most --max-on-s seconds (default 60, at most 120) or until
Ctrl-C, then it is switched off. After OFF the script waits for the dimmer to
confirm it. If it cannot, it exits with an error: unplug the lamp.
"""

import argparse
import signal
import sys
import time

from mpp_sdk.io.board import default_spi_bus
from mpp_sdk.io.dimmer import (
    ALPHA_OFF_DEG,
    DEFAULT_LAMP_WINDOW_S,
    OFF_UNCONFIRMED_ERROR,
    validate_max_on_s,
)


def _print_status(source) -> None:
    status = source.dimmer_status()
    if status is None:
        print("no valid status reply")
        return
    applied = (
        "does not fire"
        if status.applied_alpha_deg is None
        else f"{status.applied_alpha_deg:.2f} deg"
    )
    print(
        f"link_ok={status.link_ok} version_mismatch={status.version_mismatch} "
        f"mains={status.mains} locked={status.locked} "
        f"timed_out={status.timed_out} set={status.set_alpha_deg:.2f} deg "
        f"applied={applied} age={status.age_s:.1f} s "
        f"tripped={status.tripped} budget_s={status.budget_s}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--alpha", type=float, help="firing angle in degrees (0 full on, 180 off)")
    group.add_argument("--power", type=float, help="lamp power fraction 0-1")
    group.add_argument("--off", action="store_true")
    group.add_argument("--status", action="store_true")
    parser.add_argument(
        "--hold", action="store_true", help="keep the lamp on until Ctrl-C or --max-on-s"
    )
    parser.add_argument(
        "--max-on-s",
        type=float,
        default=DEFAULT_LAMP_WINDOW_S,
        help="longest time the lamp stays on, in seconds (default 60, at most 120)",
    )
    parser.add_argument("--bus", type=int, default=default_spi_bus())
    parser.add_argument("--device", type=int, default=0)
    args = parser.parse_args()
    try:
        max_on_s = validate_max_on_s(args.max_on_s)
    except ValueError as exc:
        parser.error(str(exc))
    turns_on = (args.alpha is not None and args.alpha < ALPHA_OFF_DEG) or (
        args.power is not None and args.power > 0
    )
    if turns_on and not args.hold:
        parser.error("a command that turns the lamp on needs --hold")

    try:
        from mpp_sdk.io.spi_mcu import SpiMcuSource
    except ModuleNotFoundError as exc:
        sys.exit(f"{exc}\nThis script needs the spidev module on the Pi: uv sync --extra hardware")

    def _on_sigterm(*_: object) -> None:
        raise KeyboardInterrupt

    # Same cleanup as Ctrl-C, so a killed service still sends off.
    signal.signal(signal.SIGTERM, _on_sigterm)

    source = SpiMcuSource(bus=args.bus, device=args.device)
    try:
        if args.alpha is not None:
            source.set_dimmer_alpha(args.alpha, max_on_s=max_on_s)
        elif args.power is not None:
            source.set_dimmer_power(args.power, max_on_s=max_on_s)
        elif args.off:
            source.dimmer_off()
        _print_status(source)
        if args.hold and (args.alpha is not None or args.power is not None):
            print("holding, Ctrl-C to switch off")
            end = time.monotonic() + max_on_s
            while time.monotonic() < end:
                time.sleep(min(1.0, max(0.0, end - time.monotonic())))
                _print_status(source)
            print("window ended, switching off")
            source.dimmer_off()
    except KeyboardInterrupt:
        print("\nswitching off")
    finally:
        # Every path but --status sends the off command and waits for the dimmer.
        confirmed = True
        try:
            if not args.status:
                source.dimmer_off()
                confirmed = source.confirm_dimmer_off()
        except OSError:
            confirmed = False
        finally:
            source.close(lamp_off=not args.status)
        if not confirmed:
            sys.exit(OFF_UNCONFIRMED_ERROR)


if __name__ == "__main__":
    main()
