"""Lamp dimmer helpers: alpha wire format, lamp power maths, status frame parser.

No spidev import here, so a server can use it without the hardware extra.
The wire format is described in ``docs/hardware_v1/dimmer_link.md``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

ALPHA_FULL_ON_DEG = 0.0
ALPHA_OFF_DEG = 180.0
WIRE_ALPHA_OFF = 18000
WIRE_ALPHA_UNKNOWN = 0xFFFF
STATUS_MAGIC = 0xD2
_AGE_UNIT_S = 0.1
OFF_UNCONFIRMED_ERROR = (
    "OFF failed: the dimmer did not confirm it, lamp state unknown - unplug the lamp"
)
VERSION_MISMATCH_ERROR = (
    "dimmer protocol version mismatch: flash the Pico and the dimmer from the same source"
)

DEFAULT_LAMP_WINDOW_S = 60.0
# Equal to the dimmer firmware trip level (EXPOSURE_MAX_ON_MS), so a host window
# can never be longer than what the dimmer would allow anyway.
MAX_LAMP_WINDOW_S = 120.0


class DimmerRefused(RuntimeError):
    """The dimmer refuses to turn the lamp on (its exposure limiter has tripped)."""


def validate_max_on_s(max_on_s: float) -> float:
    """Return *max_on_s* as a float, or raise ValueError if it is not in (0, MAX_LAMP_WINDOW_S]."""
    if isinstance(max_on_s, bool) or not isinstance(max_on_s, int | float):
        raise ValueError(f"max_on_s must be a number, got {max_on_s!r}")
    value = float(max_on_s)
    if not math.isfinite(value) or value <= 0.0 or value > MAX_LAMP_WINDOW_S:
        raise ValueError(f"max_on_s must be in (0, {MAX_LAMP_WINDOW_S:g}] s, got {max_on_s!r}")
    return value


def alpha_to_wire(alpha_deg: float) -> int:
    """Convert a firing angle in degrees to centi-degrees (rounded to 0.01 degree)."""
    alpha = float(alpha_deg)
    if not math.isfinite(alpha) or alpha < ALPHA_FULL_ON_DEG or alpha > ALPHA_OFF_DEG:
        raise ValueError(f"alpha must be in [0, {ALPHA_OFF_DEG:g}] degrees, got {alpha_deg!r}")
    return round(alpha * 100)


def lamp_power_fraction(alpha_deg: float) -> float:
    """Power fraction of a resistive lamp at firing angle *alpha_deg* (1 at 0, 0 at 180)."""
    a = math.radians(alpha_deg)
    return 1.0 - a / math.pi + math.sin(2.0 * a) / (2.0 * math.pi)


# The dimmer firmware never fires earlier than this angle (dimmer-link
# `ALPHA_MIN_APPLIED`). LAMP_MAX_POWER is a fraction of a resistive load. A halogen
# lamp takes more, about P ~ Vrms^1.55: the 1500 W lamp takes about 1470 W and 6.8 A
# at 220 V (estimate, not measured), ABOVE the 1000 W board and 6.3 A fuse ratings.
# The server cap sits just under the angle's power (0.971166).
LAMP_MIN_ALPHA_DEG = 30.0
LAMP_MAX_POWER = 0.97116
# Highest fraction that keeps that lamp at or below the 1000 W board rating:
# 1500 W * 0.59 ** (1.55 / 2) = 997 W at 220 V (same estimate, not measured).
BOARD_LAMP_POWER = 0.59


def alpha_for_power(fraction: float) -> float:
    """Firing angle in degrees for a power *fraction* in [0, 1] (inverse of the power law)."""
    p = float(fraction)
    if not math.isfinite(p) or p < 0.0 or p > 1.0:
        raise ValueError(f"power fraction must be in [0, 1], got {fraction!r}")
    if p == 0.0:
        return ALPHA_OFF_DEG
    if p == 1.0:
        return ALPHA_FULL_ON_DEG
    lo, hi = ALPHA_FULL_ON_DEG, ALPHA_OFF_DEG
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        # Power falls as alpha rises.
        if lamp_power_fraction(mid) > p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


@dataclass(frozen=True)
class DimmerStatus:
    """Dimmer state as reported by the Pico.

    ``tripped`` and ``budget_s`` are unknown when ``link_ok`` is false (the Pico
    then sends 0 and 0). ``budget_s == 0`` does not mean blocked: only ``tripped``
    does. Only an OFF that the host asks for acknowledges a trip: the Pico sends
    none by itself.
    """

    link_ok: bool
    mains: bool
    locked: bool
    timed_out: bool
    set_alpha_deg: float
    applied_alpha_deg: float | None
    age_s: float
    tripped: bool = False
    # On time left when not tripped, seconds to wait when tripped.
    budget_s: int = 0
    # The dimmer answers with another protocol version. ``link_ok`` is then false.
    version_mismatch: bool = False
    # The Pico restarted by itself (watchdog) less than 60 s ago.
    restarted: bool = False


def parse_status_frame(rx: Sequence[int]) -> DimmerStatus | None:
    """Parse the 12-byte reply to the status command, or None on a bad frame."""
    from .spi_crc import crc8  # noqa: PLC0415

    if len(rx) != 12 or rx[0] != STATUS_MAGIC:
        return None
    if rx[8] != crc8([*rx[0:8], rx[9], rx[10]]):
        return None
    flags = rx[1]
    applied = (rx[4] << 8) | rx[5]
    return DimmerStatus(
        link_ok=bool(flags & 0x01),
        mains=bool(flags & 0x02),
        locked=bool(flags & 0x04),
        timed_out=bool(flags & 0x08),
        set_alpha_deg=((rx[2] << 8) | rx[3]) / 100.0,
        applied_alpha_deg=None if applied == WIRE_ALPHA_UNKNOWN else applied / 100.0,
        age_s=rx[6] * _AGE_UNIT_S,
        tripped=bool(flags & 0x10),
        budget_s=rx[7],
        version_mismatch=bool(flags & 0x20),
        restarted=bool(flags & 0x40),
    )
