"""Shared curve-tracer sweep-control interface.

`_poll_loop` (`scripts/curve_tracer/poll.py`) drives either a real
`SpiMcuSource` (`mpp_sdk.io.spi_mcu`, needs `spidev` + a board) or a
`DemoSweepSource` (`scripts/curve_tracer_demo_source.py`, stdlib only)
completely interchangeably - it only ever calls the methods and the
context-manager protocol declared here. Neither class inherits from
`SweepSource`; `Protocol` conformance is structural, so this module exists
purely to make that already-relied-upon contract explicit and checkable,
not to add a base class either implementation must extend.

This module must stay dependency-free (stdlib `typing` only): both
`mpp_sdk.io.spi_mcu` (needs `spidev` at import time) and
`scripts/curve_tracer_demo_source.py` (deliberately stdlib-only, so `--demo`
mode needs neither a board nor `spidev`) must be able to reference this
module, or be checked against it, without pulling in the other's
dependencies.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class SweepProgressLike(Protocol):
    """Structural shape of one in-progress-sweep update - satisfied by both
    `mpp_sdk.io.spi_mcu.SweepProgress` and
    `scripts.curve_tracer_demo_source._DemoProgress` without either
    inheriting from this class."""

    index: int
    voltage: float
    current: float
    active: bool
    final_point: bool


class SweepPoints(list):
    """``(V, I)`` points of one sweep. ``partial`` is True when a safety
    abort cut it short, so it is not the whole curve. ``trimmed`` counts the
    impossible tail points that `trim_impossible_tail` removed."""

    def __init__(self, points=(), *, partial: bool = False, trimmed: int = 0) -> None:
        super().__init__(points)
        self.partial = partial
        self.trimmed = trimmed


# A tail point is impossible when it is this close to 0 V (part of the highest
# voltage) and its current is this far below the current at higher voltage.
_TAIL_MAX_V_FRACTION = 0.1
_TAIL_MIN_I_FRACTION = 0.8


def trim_impossible_tail(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Drop the last points of a sweep that no panel can produce.

    Panel current never falls when the voltage goes down, also with bypass
    diodes. So a current far below the short-circuit plateau near 0 V is a bad
    measurement. Only the end of the sweep is checked. Returns *points*
    itself when nothing is dropped.
    """
    if not points:
        return points
    v_near_zero = _TAIL_MAX_V_FRACTION * max(v for v, _ in points)
    keep = len(points)
    while keep > 1:
        v, i = points[keep - 1]
        plateau = max((pi for pv, pi in points[: keep - 1] if pv >= v), default=0.0)
        if v > v_near_zero or i >= _TAIL_MIN_I_FRACTION * plateau:
            break
        keep -= 1
    if keep == len(points):
        return points
    return SweepPoints(
        points[:keep],
        partial=bool(getattr(points, "partial", False)),
        trimmed=len(points) - keep,
    )


@runtime_checkable
class SweepSource(Protocol):
    """The exact subset of a curve-tracer source that `_poll_loop`
    (`scripts/curve_tracer/poll.py`) uses - satisfied structurally by both
    `mpp_sdk.io.spi_mcu.SpiMcuSource` and
    `scripts.curve_tracer_demo_source.DemoSweepSource`.

    Deliberately narrower than `SpiMcuSource`'s full public API (e.g. it
    omits `request_sweep`'s `poll_attempts`/`poll_interval_s` parameters,
    which `_poll_loop` never passes) - this describes what the shared
    caller actually needs, not everything either implementation happens to
    offer.
    """

    def start_sweep(self) -> None: ...
    def start_demo_sweep(self, bright: bool = False) -> None: ...
    def release_relay(self) -> None: ...
    def request_sweep(self) -> list[tuple[float, float]] | None: ...
    def poll_sweep_progress(self) -> SweepProgressLike | None: ...
    def __enter__(self) -> SweepSource: ...
    def __exit__(self, *args: object) -> None: ...
