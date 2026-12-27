"""One closed-loop MPPT run: a time series of (V, I, D) captured while an
algorithm drove real hardware or a simulated source, plus the metadata
needed to know what it is (see `RUN_SOURCES` below for which) and,
optionally, which captured I-V curve it should be graded against.

Plain stdlib only (no numpy) - mirrors mpp_sdk/curves/record.py's own
reasoning: this module must stay importable anywhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ..curves.record import (  # now_utc re-exported below
    _optional_session_id,
    _optional_title,
    now_utc,
)

_SCHEMA = 1

RUN_SOURCES = (
    "hardware",  # driven through SpiMcuSource - a real SEPIC, a real panel
    "simulated",  # driven through SimulatedSource - no board involved at all
    "unknown",  # provenance not recorded (a file written before this field existed)
)
"""Vocabulary for `RunRecord.source`. Mirrors `CURVE_SOURCES` in
mpp_sdk/curves/record.py, and for the same reason: a simulated run and one
that drove the real converter are indistinguishable on disk without this -
grading an algorithm's bench performance against a run that never touched
hardware would be a silent, uncorrectable error in the results.
"""


@dataclass(frozen=True)
class RunSample:
    """One control-loop step. `t` is seconds since the run started
    (wall-clock, from whatever `clock` the loop was given - not assumed to
    be evenly spaced, since real SPI round-trip time varies)."""

    t: float
    voltage: float
    current: float
    duty: float
    #: Converter output voltage, when the source measures it. Not seen by
    #: the algorithm.
    vout: float | None = None

    def to_dict(self) -> dict:
        d = {"t": self.t, "v": self.voltage, "i": self.current, "d": self.duty}
        if self.vout is not None:
            d["vo"] = self.vout
        return d

    @classmethod
    def from_dict(cls, d: dict) -> RunSample:
        return cls(t=d["t"], voltage=d["v"], current=d["i"], duty=d["d"], vout=d.get("vo"))


@dataclass(frozen=True)
class RunRecord:
    """One captured closed-loop run plus the metadata needed to grade it."""

    captured_at: datetime
    label: str
    algorithm: str  # free text, e.g. "P&O" - matches harness/common.py's AlgorithmSpec.label
    samples: tuple[RunSample, ...]
    # Filename under mpp_sdk.curves.library.default_dir(), or None. A
    # simulated run started with inline curve_points (the curve tracker's
    # demo mode - no file in this server's library to name) may carry a
    # caller-supplied label here instead, for that same caller's own curve
    # list to look up by id (scripts/curve_tracer/routes_runs.py's
    # reference_label) - never resolved to a path.
    curve_ref: str | None = None
    aborted: bool = False  # True if the safety abort fired before completion
    notes: str = field(default="")
    # Defaults to "unknown" rather than "hardware": a caller that forgets
    # to say what drove this run must not thereby claim it was the real
    # converter. See RUN_SOURCES. Stamped server-side only - never taken
    # from a request body.
    source: str = field(default="unknown")
    # The bench session this run was captured in, if any - same stamping
    # and "not ownership" reasoning as CurveRecord.session_id in
    # mpp_sdk/curves/record.py. Left dangling, not cleaned up, if that
    # session is later deleted.
    session_id: str | None = field(default=None)
    # Plain-words name for people, written by the automatic session. Optional
    # and additive, so no schema bump: older files simply have none.
    title: str | None = field(default=None)
    # How the run was taken, so runs can be compared later. Keys:
    # algorithm_params (step sizes, seed, restart thresholds), initial_duty,
    # averaging, adc_divider_range, load, firmware_commit, control_period_ms.
    # An unknown value is None. The
    # whole block is None in a file written before it existed.
    settings: dict | None = field(default=None)
    # Measured time between control steps, in ms. None if unknown or
    # fewer than two steps.
    step_period_mean_ms: float | None = field(default=None)
    step_period_max_ms: float | None = field(default=None)
    # SPI frames rejected during the run (bad CRC). None for a source
    # that has no frames to reject, or in an old file.
    bad_frames: int | None = field(default=None)
    # Reads with no settled measurement (SpiMcuSource.settle_failures) and
    # readings the loop dropped as suspect. None if unknown or old file.
    settle_failures: int | None = field(default=None)
    suspect_readings: int | None = field(default=None)

    def to_dict(self) -> dict:
        return {
            "schema": _SCHEMA,
            "captured_at": self.captured_at.isoformat(),
            "label": self.label,
            "algorithm": self.algorithm,
            "curve_ref": self.curve_ref,
            "aborted": self.aborted,
            "notes": self.notes,
            "source": self.source,
            "session_id": self.session_id,
            "title": self.title,
            "settings": self.settings,
            "step_period_mean_ms": self.step_period_mean_ms,
            "step_period_max_ms": self.step_period_max_ms,
            "bad_frames": self.bad_frames,
            "settle_failures": self.settle_failures,
            "suspect_readings": self.suspect_readings,
            "samples": [s.to_dict() for s in self.samples],
        }

    @classmethod
    def from_dict(cls, d: dict) -> RunRecord:
        schema = d.get("schema")
        if schema != _SCHEMA:
            raise ValueError(f"unsupported run record schema {schema!r}, expected {_SCHEMA}")
        try:
            return cls(
                captured_at=datetime.fromisoformat(d["captured_at"]),
                label=d["label"],
                algorithm=d["algorithm"],
                samples=tuple(RunSample.from_dict(s) for s in d["samples"]),
                curve_ref=d.get("curve_ref"),
                aborted=d.get("aborted", False),
                notes=d.get("notes", ""),
                # Absent in files written before this field existed - those
                # genuinely have no recorded provenance, so say so.
                source=d.get("source", "unknown"),
                # Absent in files written before this field existed.
                session_id=_optional_session_id(d.get("session_id")),
                title=_optional_title(d.get("title")),
                settings=d.get("settings"),
                step_period_mean_ms=d.get("step_period_mean_ms"),
                step_period_max_ms=d.get("step_period_max_ms"),
                bad_frames=d.get("bad_frames"),
                settle_failures=d.get("settle_failures"),
                suspect_readings=d.get("suspect_readings"),
            )
        except KeyError as exc:
            raise ValueError(f"run record missing field {exc.args[0]!r}") from exc
        except (TypeError, ValueError) as exc:
            raise ValueError(f"run record has an invalid field: {exc}") from exc


__all__ = ["RunRecord", "RunSample", "RUN_SOURCES", "now_utc"]
