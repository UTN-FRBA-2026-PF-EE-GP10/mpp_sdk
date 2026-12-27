"""SPI-connected RP2040 Pico source — Phase 5a HIL link."""

from __future__ import annotations

import logging
import math
import threading
import time
import weakref
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from .base import SignalSource
from .board import (
    CUTOFF_I_MAX_CEILING_MA,
    CUTOFF_V_MAX_CEILING_MV,
    PSU_VOUT_TARGET_CEILING_MV,
)
from .dimmer import (
    _AGE_UNIT_S,
    ALPHA_OFF_DEG,
    DEFAULT_LAMP_WINDOW_S,
    OFF_UNCONFIRMED_ERROR,
    VERSION_MISMATCH_ERROR,
    WIRE_ALPHA_OFF,
    DimmerRefused,
    DimmerStatus,
    alpha_for_power,
    alpha_to_wire,
    parse_status_frame,
    validate_max_on_s,
)
from .spi_crc import crc8
from .sweep_source import SweepPoints

_log = logging.getLogger(__name__)

# spidev is Linux-only and lives in the optional [hardware] extra.
try:
    import spidev as _spidev
except ModuleNotFoundError as exc:  # pragma: no cover
    raise ModuleNotFoundError(
        "spidev is required for SpiMcuSource. Install it with: uv add 'mpp-sdk[hardware]'"
    ) from exc

# Bit pattern for "no temperature reading available" (MAX31865 disabled on
# the firmware side, no compatible probe) - matches firmware/pipico_board's
# `TEMP_NOT_AVAILABLE_CC = i16::MIN` sentinel exactly.
_TEMP_NOT_AVAILABLE_RAW = 0x8000
_TEMP_NOT_AVAILABLE_CC = -32768

# MPPT synchronous measurement protocol commands (matching spi_slave_pio.rs)
_CMD_SET_DUTY = 0x01
_CMD_READ_MEASUREMENT = 0x02
# The on-board AEE: see firmware/pipico_board/src/mode_tracker.rs.
_CMD_START_TRACKER = 0xCA
_START_TRACKER_V2 = 0x8000  # bit of the start value
_CMD_TRACKER_STATUS = 0xE2
_TRACKER_MAGIC = 0xE2
# In the order of the firmware's TrackerStop.
_TRACKER_STOPS = (
    "never started",
    "host duty",
    "link lost",
    "cutoff",
    "sensor stale",
    "panel taken",
    "supply mode",
    "no measurement",
)

# Dynamic configuration protocol commands (matching spi_slave_pio.rs)
_CMD_SET_CONFIG_JUMPERS = 0xC1
_CMD_SET_CONFIG_MAX31865 = 0xC2
_CMD_SET_CONFIG_CUTOFF_I = 0xC3
_CMD_SET_CONFIG_CUTOFF_V = 0xC4
_CMD_SET_CONFIG_PSU = 0xC5
_CMD_SET_CONFIG_PSU_TARGET = 0xC6
_CMD_SET_CONFIG_FIXED_DUTY = 0xC7
_CMD_SET_CONFIG_RON = 0xC8
_CMD_RESET_CUTOFF = 0xC9

# MISO byte 10 (matching spi_slave_pio.rs). Old firmware sends only bit 0.
_STATUS_SETTLED = 0x01
_STATUS_CONFIG_ACK = 0x02
_STATUS_SWEEP_ABORTED = 0x04
_STATUS_STATE_VALID = 0x08
_STATUS_GATE_OFF = 0x10
_STATUS_RELAY_RELEASED = 0x20
# Longer than the firmware gate loop (about 1 ms).
_STATE_APPLY_S = 0.005
# ACK byte that answers a config command (matching spi_slave_pio.rs).
_CONFIG_ACK = 0x40
_CONFIG_ACK_REFUSED = 0x20
_CONFIG_ATTEMPTS = 3
# A lost "PSU off" leaves the converter powered, so try harder.
_PSU_OFF_ATTEMPTS = 6

# Jumper divider ranges
_DIVIDER_RANGE_MAP: dict[str | int, int] = {
    "full": 0,
    "mid": 1,
    "low": 2,
    0: 0,
    1: 1,
    2: 2,
}

# Curve-tracer bulk-read protocol - must match
# firmware/pipico_board/src/spi_slave_pio.rs's constants of the same name
# and mode_curve_tracer::TRACER_SWEEP_POINTS exactly. tests/test_spi_mcu.py
# checks the point count against the firmware source.
_CMD_REQUEST_BULK_DUMP = 0xB1
_BULK_MAGIC = 0xC5
_TRACER_SWEEP_POINTS = 40
_BULK_FRAME_LEN = 2 + _TRACER_SWEEP_POINTS * 4 + 1

# Curve-tracer sweep-trigger/relay-release commands - must match
# spi_slave_pio.rs's constants of the same name exactly.
_CMD_START_SWEEP = 0xB2
_CMD_RELEASE_RELAY = 0xB3

# Curve-tracer streaming-progress poll - must match spi_slave_pio.rs's
# CMD_STREAM_POLL and mode_curve_tracer.rs's SweepProgress/PROGRESS_FLAG_*
# exactly.
_CMD_STREAM_POLL = 0xB4
_CMD_DIMMER_SET_ALPHA = 0xD1
_CMD_DIMMER_STATUS = 0xD2
# The Pico turns the lamp off after 3 s without a valid set-alpha frame. It also
# treats about 0.5 s without any SPI frame as a lost link and turns the lamp off,
# so the keepalive must be well inside that time.
_DIMMER_HOST_TIMEOUT_S = 3.0
_MAX_DIMMER_KEEPALIVE_S = 0.3
_DIMMER_STATUS_ATTEMPTS = 4
# The Pico often loses the first SPI frame after an idle gap, and frames with no
# pause between them. One extra frame and this pause fix that on the bench.
_SPI_GAP_S = 0.005
# Least time between two frames. The Pico needs it to arm the next reply: a
# frame that starts earlier is clocked partly, and the frames after it stay
# shifted until the Pico resyncs.
_MIN_FRAME_GAP_S = 0.001
_OFF_ATTEMPTS = 3
# The Pico refreshes the dimmer status about once a second.
_LINK_CONFIRM_S = 1.5
_LINK_POLL_S = 0.25
# OFF confirmation: total time, status poll, OFF resend and the least time between two
# Pico status reads (more than the 0.1 s step of the reported age).
_OFF_CONFIRM_S = 4.0
_OFF_POLL_S = 0.1
_OFF_RESEND_S = 0.5
_OFF_READ_GAP_S = 0.15

# Replay a curve stored in the firmware instead of sweeping a real panel -
# one byte per stored curve. Must match spi_slave_pio.rs's
# CMD_DEMO_SWEEP_DIM/CMD_DEMO_SWEEP_BRIGHT.
_CMD_DEMO_SWEEP = {False: 0xB5, True: 0xB6}

_PROGRESS_NO_SWEEP_INDEX = 0xFF
_PROGRESS_FLAG_ACTIVE = 0b01
_PROGRESS_FLAG_FINAL = 0b10

# Pause between reading an armed ack and clocking the bulk transaction,
# giving the firmware time to re-arm its DMA for the larger frame - see
# _bulk_read(). Microseconds would do; this is generous and costs nothing
# on a once-per-sweep transfer.
_BULK_READ_ARM_DELAY_S = 0.002

# Upper bound on request_sweep()'s poll interval: the firmware drops a
# frame it has waited on for longer than its own FRAME_TIMEOUT (100 ms,
# spi_slave_pio.rs) and resyncs, so polling slower than that leaves it
# timing out between our frames instead of exchanging with us. Kept a
# little under 100 ms for margin.
_MAX_POLL_INTERVAL_S = 0.08

# read() after a duty change: the firmware waits 2 ms, then up to 20 ms for
# Vin to settle, then takes 25 samples. So the first poll waits a little,
# and the timeout covers the worst case with margin.
_SETTLE_FIRST_POLL_S = 0.015
_SETTLE_POLL_INTERVAL_S = 0.004
_SETTLE_TIMEOUT_S = 0.150
_SETTLE_MAX_BAD_FRAMES = 20
# A second try resends the duty first, for a duty frame lost on the wire.
_SETTLE_ATTEMPTS = 2


class ConfigNotApplied(RuntimeError):
    """The Pico did not acknowledge a configuration command, or refused it."""

    psu_enabled: bool | None = None
    """After a failed PSU mode change: False when OFF is confirmed, True when
    the PSU may be on."""


def _current_rest(byte: int) -> float:
    """Current below 1 mA from the last telemetry byte, 0 if it is not valid.

    The byte is outside the CRC, so it has its own odd parity bit. Older
    firmware sends ``0x00``, which fails it.
    """
    hundredths = byte & 0x7F
    return hundredths / 100 if byte.bit_count() % 2 and hundredths < 100 else 0.0


def _to_signed_i16(raw: int) -> int:
    return raw - 65536 if raw >= 32768 else raw


@dataclass(frozen=True)
class SweepProgress:
    """One in-progress-sweep update, from ``SpiMcuSource.poll_sweep_progress()``.

    ``voltage``/``current`` are already scaled to physical units, same
    convention as ``read()``. ``active`` goes ``False`` on the one extra
    update published when a sweep ends (see ``final_point``) - a consumer
    should stop drawing further updates and trust the next bulk-read
    result instead once it sees that.
    """

    index: int
    voltage: float
    current: float
    active: bool
    final_point: bool


@dataclass(frozen=True)
class OutputState:
    """What the Pico reports about its own outputs."""

    gate_off: bool
    relay_released: bool


@dataclass(frozen=True)
class TrackerStatus:
    """The last step of the tracker that runs on the Pico.

    ``duty`` is the command that followed ``voltage`` and ``current``.
    ``seq`` counts the steps of one run, modulo 256. ``stop_reason`` is None
    while it runs.
    """

    seq: int
    duty: float
    voltage: float
    current: float
    searching: bool
    stop_reason: str | None

    @property
    def running(self) -> bool:
        return self.stop_reason is None


class SpiMcuSource(SignalSource):
    """SignalSource backed by the RP2040 Pico over SPI (HIL mode).

    The Pico firmware acts as SPI slave on SPI1 (GPIO10-13). Every
    ``write()`` call sends a 12-byte full-duplex frame (see
    ``firmware/pipico_board/README.md``'s "Operating Modes"/"Sensing"
    sections for the full byte-level design)::

        MOSI (RPi -> Pico): [ DUTY_H | DUTY_L | CHECKSUM | CMD | 0x00 x 8 ]
        MISO (Pico -> RPi): [ V_H | V_L | I_H | I_L | VOUT_H | VOUT_L
                               | TEMP_H | TEMP_L | CHECKSUM | ACK | SETTLED | I_REST ]

    ``I_REST`` is the current below 1 mA, in hundredths, with an odd parity bit
    (``0x00`` from older firmware).

    The duty cycle is a u16 (0 = 0 %, 65535 = 100 %). V, I, and Vout are
    calibrated millivolts/milliamperes as saturating u16 (not raw ADC
    counts - the firmware does the calibration). Temp is a big-endian
    ``i16`` in centi-Celsius, or the sentinel -32768 if no probe is
    connected (see ``temperature_c``). ``CHECKSUM`` is a CRC-8 (polynomial
    0x07, init 0xFF; see ``crc8()`` in ``spi_crc.py``) over the frame's data bytes in
    each direction - ``DUTY_H``, ``DUTY_L``, ``CMD`` for MOSI, the eight
    telemetry bytes plus ``ACK`` and ``SETTLED`` for MISO. Both handshake bytes are
    covered because each is a command to the other side rather than a
    reading. A mismatched frame is corrupted-but-complete (passed the
    firmware's own frame-timeout check) and is rejected - the last-good
    V/I/Vout/temp are kept instead, while ``ack`` reports 0 rather than
    replaying a stale value (see ``_transact()``). ``CMD``/``ACK`` are the
    curve-tracer bulk-read handshake bytes (see ``request_sweep()``) -
    both 0 in normal operation, so plain ``read()``/``write()`` usage is
    unaffected. ``poll_sweep_progress()`` uses the same ``CMD``/``ACK``
    bytes for a different, one-exchange-lag handshake (see its docstring) -
    the two are mutually exclusive per exchange, never both at once.

    Its sweep-control methods (``start_sweep``, ``release_relay``,
    ``request_sweep``, ``poll_sweep_progress``) plus the context-manager
    protocol satisfy ``mpp_sdk.io.sweep_source.SweepSource``.

    Usage::

        with SpiMcuSource() as src:
            ctl = PerturbAndObserve(initial_duty=0.5, min_duty=0.1, max_duty=0.9)
            for _ in range(500):
                v, i = src.read()
                src.write(ctl.step(v, i))
    """

    def __init__(
        self,
        bus: int = 0,
        device: int = 0,
        speed_hz: int = 200_000,
        mode: int = 0,
        v_scale: float = 1e-3,
        i_scale: float = 1e-3,
        v_offset: float = 0.0,
        i_offset: float = 0.0,
        initial_duty: float = 0.0,
        settling_time_s: float = 0.03,
        oversample_count: int = 0,
        dimmer_keepalive_s: float = 0.2,
    ) -> None:
        """
        Parameters
        ----------
        bus, device:
            SPI bus and chip-select index (``/dev/spidevBUS.DEVICE``).
            On RPi5 the default SPI0 CE0 is bus=0, device=0.
        speed_hz:
            SPI clock frequency. 200 kHz is the current bench-validated
            speed (see ``scripts/spi_test.py``) - higher speeds have shown
            electrical crosstalk from the GPIO4 NeoPixel strip, re-check
            that file before raising this.
        mode:
            SPI mode (0-3). Must match firmware (default 0: CPOL=0, CPHA=0).
        v_scale, i_scale:
            Millivolt/milliamp -> physical-unit conversion factors (V/mV,
            A/mA). Default 1e-3 matches the firmware's calibrated output;
            override only if a different unit convention is wanted.
            ``v_scale`` also applies to ``vout``.
        v_offset, i_offset:
            Additive offset applied after scaling.
        initial_duty:
            Duty cycle sent on the first ``write()`` (0.0 - 1.0).
        settling_time_s:
            When > 0 (default), read() after a duty change waits for the
            firmware's settled measurement, up to ``_SETTLE_TIMEOUT_S``, and
            returns NaN if none arrives. When <= 0, read() returns the
            telemetry of the last frame without waiting.
        oversample_count:
            Deprecated parameter retained for backwards compatibility.
        dimmer_keepalive_s:
            Interval of the dimmer keepalive thread. Must be in (0, 0.3]:
            the Pico treats about 0.5 s without an SPI frame as a lost link
            and turns the lamp off, so a slower keepalive makes the lamp flicker.
        """
        if not 0.0 < dimmer_keepalive_s <= _MAX_DIMMER_KEEPALIVE_S:
            raise ValueError(f"dimmer_keepalive_s must be in (0, {_MAX_DIMMER_KEEPALIVE_S}]")
        # One SPI exchange or exchange pair at a time: the keepalive thread
        # shares the bus with the caller.
        self._lock = threading.RLock()
        self._last_frame_end = 0.0
        self._dimmer_wire = WIRE_ALPHA_OFF
        self._dimmer_deadline: float | None = None
        self._dimmer_keepalive_s = float(dimmer_keepalive_s)
        self._dimmer_stop = threading.Event()
        self._dimmer_thread: threading.Thread | None = None
        self._status = 0
        self._spi = _spidev.SpiDev()
        self._spi.open(bus, device)
        self._spi.max_speed_hz = speed_hz
        self._spi.mode = mode

        self._v_scale = v_scale
        self._i_scale = i_scale
        self._v_offset = v_offset
        self._i_offset = i_offset

        self._settling_time_s = settling_time_s

        self._duty = float(initial_duty)
        self._v: float = 0.0
        self._i: float = 0.0
        self._vout: float = 0.0
        self._temp_raw: int = _TEMP_NOT_AVAILABLE_RAW
        self._has_read = False
        self._last_good_raw = (0, 0, 0, _TEMP_NOT_AVAILABLE_RAW, 0)
        # Frames validated since the last good one. A missing board is
        # otherwise invisible from this side: SPI has no presence
        # detection, so with nothing attached MISO simply floats, every
        # frame fails its checksum, and `_transact` quietly serves the
        # last-good telemetry forever. Counting the failures is what lets
        # a caller tell "the board is talking" from "nothing is there".
        self._consecutive_bad_frames = 0
        self._bad_frames = 0
        self._settle_failures = 0
        self._settled = True
        self._duty_changed = False
        self._last_write_time: float = 0.0

        # Dynamic configuration tracking (initialized to firmware defaults)
        self._vin_range: str | int = "low"
        self._vout_range: str | int = "low"
        self._ron_mohm: int = 6
        self._max31865_enabled: bool = False
        self._cutoff_i_max_ma: int = 1000
        self._cutoff_v_max_mv: int = 45000
        self._psu_enabled: bool = False
        self._psu_open_loop: bool = False
        self._psu_vout_target_mv: int = 5000
        self._psu_fixed_duty: float = 0.5

    # ── internal ──────────────────────────────────────────────────────────────

    def _exchange(self, payload_u16: int, cmd: int) -> list[int]:
        """One 12-byte exchange with *payload_u16* and *cmd*; returns the raw MISO frame."""
        val = max(0, min(65535, int(payload_u16)))
        byte_h, byte_l = val >> 8, val & 0xFF
        tx = [byte_h, byte_l, crc8([byte_h, byte_l, cmd]), cmd] + [0] * 8
        return self._transfer(tx)

    def _transfer(self, tx: list[int]) -> list[int]:
        """One SPI transaction, at least ``_MIN_FRAME_GAP_S`` after the last one."""
        with self._lock:
            wait = self._last_frame_end + _MIN_FRAME_GAP_S - time.monotonic()
            if wait > 0:
                time.sleep(min(wait, _MIN_FRAME_GAP_S))
            try:
                return self._spi.xfer2(list(tx))
            finally:
                self._last_frame_end = time.monotonic()

    def _xfer_raw(self, payload_u16: int, cmd: int) -> tuple[list[int], int] | None:
        """Low-level full-duplex exchange sending raw 16-bit payload and command byte."""
        rx = self._exchange(payload_u16, cmd)

        # The settled byte (rx[10]) is covered too: a frame with it set is
        # taken as the one measurement for the new duty.
        if rx[8] != crc8(rx[0:8] + [rx[9], rx[10]]):
            self._consecutive_bad_frames += 1
            self._bad_frames += 1
            return None
        self._consecutive_bad_frames = 0
        self._status = rx[10]
        self._settled = bool(rx[10] & _STATUS_SETTLED)
        return rx[0:8] + [rx[11]], rx[9]

    def _xfer_checked(self, duty: float, cmd: int) -> tuple[list[int], int] | None:
        """Low-level full-duplex exchange shared by ``_transact()`` and
        ``poll_sweep_progress()``: sends *duty*/*cmd* as a normal MOSI frame
        and validates the MISO checksum, without interpreting the 8 payload
        bytes' meaning - that differs between a telemetry frame and a
        progress frame, both otherwise the same shape. Returns
        ``(payload_bytes, ack)`` on a valid frame, ``None`` on a checksum
        mismatch (a corrupted-but-complete frame).
        """
        duty_u16 = round(duty * 65535)
        return self._xfer_raw(duty_u16, cmd)

    def _send_config_cmd(
        self,
        cmd: int,
        payload_u16: int = 0,
        *,
        frames: int = 1,
        attempts: int = _CONFIG_ATTEMPTS,
    ) -> bool:
        """Send a configuration command until the Pico acknowledges it.

        The answer is in the ACK byte of the next exchange. Every config
        command only sets a value, so sending it again is safe. *frames* is
        how often the frame goes out before the answer is read.

        Returns True when the Pico applied it, and False when the frame was
        sent to an old firmware that cannot answer. Raises
        ``ConfigNotApplied`` when it was refused or never acknowledged.
        """
        expected = _CONFIG_ACK | (cmd & 0x0F)
        reason = "no valid reply from the Pico"
        for _ in range(attempts):
            with self._lock:
                for _ in range(frames):
                    self._xfer_raw(payload_u16, cmd)
                    time.sleep(_SPI_GAP_S)
                result = self._xfer_raw(round(self._duty * 65535), _CMD_READ_MEASUREMENT)
                status = self._status
            if result is None:
                continue
            payload, ack = result
            v_raw, i_raw, vout_raw, temp_raw = (
                (payload[n] << 8) | payload[n + 1] for n in (0, 2, 4, 6)
            )
            words = (v_raw, i_raw + _current_rest(payload[8]), vout_raw, temp_raw)
            self._last_good_raw = (*words, ack)
            self._apply_telemetry(*words)
            if not status & _STATUS_CONFIG_ACK:
                return False
            if ack == expected:
                return True
            if ack == expected | _CONFIG_ACK_REFUSED:
                raise ConfigNotApplied(
                    f"the Pico refused command {cmd:#04x} (sweep, relay or cutoff active)"
                )
            reason = "the Pico did not acknowledge it"
        raise ConfigNotApplied(f"command {cmd:#04x} not applied: {reason}")

    def _send_dimmer_cmd(self, cmd: int, payload_u16: int = 0) -> None:
        """Send a dimmer command and discard the reply.

        The lamp methods run on other threads than a run or sweep (the server calls
        them from request threads and polls the status about once a second). The
        reply of ``_send_config_cmd`` is applied as telemetry and sets the settled
        flag, so it could overwrite the voltage and current of a run that waits for
        a settled measurement, or count a bad frame. The keepalive already uses
        the raw exchange for the same reason.

        The frame goes twice because the first one may be lost (see ``_SPI_GAP_S``).
        A repeat of the same alpha changes nothing.
        """
        with self._lock:
            self._exchange(payload_u16, cmd)
            time.sleep(_SPI_GAP_S)
            self._exchange(payload_u16, cmd)

    def output_state(self) -> OutputState | None:
        """Ask the Pico whether the gate is at 0 duty and the relay is released.

        Use it after ``write(0)`` or ``release_relay()``. The relay needs about
        20 ms to release, so ask again while ``relay_released`` is False.
        Returns ``None`` when there is no valid answer: old firmware, or a
        corrupted frame. ``None`` confirms nothing.
        """
        # The Pico builds each reply at the end of the previous exchange. The
        # first exchange makes it build a fresh one, the second reads it.
        with self._lock:
            time.sleep(_STATE_APPLY_S)
            # A read, never SET_DUTY: a duty frame would re-command the last
            # duty after the Pico had forced it to 0.
            self._xfer_checked(0.0, _CMD_READ_MEASUREMENT)
            time.sleep(_STATE_APPLY_S)
            valid = self._xfer_checked(0.0, _CMD_READ_MEASUREMENT) is not None
            status = self._status
        if not valid or not status & _STATUS_STATE_VALID:
            return None
        return OutputState(
            gate_off=bool(status & _STATUS_GATE_OFF),
            relay_released=bool(status & _STATUS_RELAY_RELEASED),
        )

    def _transact(self, duty: float, cmd: int = 0) -> tuple[int, float, int, int, int]:
        """Send *duty* (and, if given, a curve-tracer bulk-read *cmd* byte).

        Returns ``(v_raw, i_raw, vout_raw, temp_raw, ack)`` - ``ack`` is the
        curve-tracer bulk-read handshake byte: 0 in normal operation,
        ``0x80 | point_count`` on the frame acking a
        ``_CMD_REQUEST_BULK_DUMP``. Returns the last-good V/I/Vout/temp
        instead if the MISO checksum doesn't match - a corrupted-but-complete
        frame must not be applied as if it were real telemetry.
        ``ack`` is different: it's an edge-triggered handshake signal, not a
        physical reading, so replaying a stale cached value (possibly from
        an already-consumed sweep, or from before any sweep existed) risks
        spuriously re-triggering ``_bulk_read()`` - a checksum failure
        always reports ``ack=0`` ("nothing new this frame") instead.
        """
        result = self._xfer_checked(duty, cmd)
        if result is None:
            v_raw, i_raw, vout_raw, temp_raw, _stale_ack = self._last_good_raw
            return v_raw, i_raw, vout_raw, temp_raw, 0

        payload, ack = result
        v_raw = (payload[0] << 8) | payload[1]
        i_raw = ((payload[2] << 8) | payload[3]) + _current_rest(payload[8])
        vout_raw = (payload[4] << 8) | payload[5]
        temp_raw = (payload[6] << 8) | payload[7]
        self._last_good_raw = (v_raw, i_raw, vout_raw, temp_raw, ack)
        return self._last_good_raw

    # ── SignalSource interface ────────────────────────────────────────────────

    def read(self) -> tuple[float, float]:
        """Return the (V, I) measurement, waiting for hardware settling if duty changed.

        Flow:
          1. Wait hardware settling window (~15 ms since duty was written).
          2. Send _CMD_READ_MEASUREMENT over SPI to query the settled measurement.
          3. Pico returns the settled measurement frame (is_settled=1).
        """
        if not self._has_read and not self._duty_changed:
            raise RuntimeError("SpiMcuSource.read() called before the first write()")

        if self._duty_changed and self._settling_time_s > 0:
            elapsed = time.monotonic() - self._last_write_time
            if elapsed < _SETTLE_FIRST_POLL_S:
                time.sleep(_SETTLE_FIRST_POLL_S - elapsed)

            settled = False
            for attempt in range(_SETTLE_ATTEMPTS):
                if attempt > 0:
                    # The duty frame may have been lost: the firmware drops
                    # a frame that fails its CRC and keeps the old duty.
                    # Send it again and wait once more.
                    self._transact(self._duty, cmd=_CMD_SET_DUTY)
                    time.sleep(_SETTLE_FIRST_POLL_S)
                settled = self._poll_settled()
                if settled or self._consecutive_bad_frames >= _SETTLE_MAX_BAD_FRAMES:
                    break
            if settled:
                self._duty_changed = False
            else:
                # NaN, not the last value: the caller must see that this
                # step has no measurement (run_control_loop aborts on a
                # sustained invalid reading). _duty_changed stays set, so
                # the next read() asks again.
                self._v = math.nan
                self._i = math.nan
                self._settle_failures += 1

        return self._v, self._i

    def _poll_settled(self) -> bool:
        """Ask for the settled measurement until it arrives or
        ``_SETTLE_TIMEOUT_S`` passes. Applies it and returns True on success."""
        deadline = time.monotonic() + _SETTLE_TIMEOUT_S
        while True:
            # Only a frame with the settled flag carries the new
            # measurement. The firmware zeroes its telemetry on a duty
            # change, so an unsettled frame reads as 0 V / 0 A.
            self._settled = False
            v_raw, i_raw, vout_raw, temp_raw, _ack = self._transact(
                self._duty, cmd=_CMD_READ_MEASUREMENT
            )
            if self._settled:
                self._apply_telemetry(v_raw, i_raw, vout_raw, temp_raw)
                return True
            if self._consecutive_bad_frames >= _SETTLE_MAX_BAD_FRAMES:
                return False
            if time.monotonic() > deadline:
                return False
            time.sleep(_SETTLE_POLL_INTERVAL_S)

    def write(self, duty_cycle: float) -> None:
        """Send *duty_cycle* to the Pico.

        The duty cycle is clamped to [0.0, 1.0]. A value that is not a
        finite number is sent as 0.0: ``min(1.0, nan)`` is 1.0, so a plain
        clamp would turn a NaN into full duty.

        With settling on, every write is a ``CMD_SET_DUTY`` frame, also when
        the duty did not change. The firmware then clears its old
        measurement, waits for the converter to settle and takes one
        filtered measurement, and the next ``read()`` waits for it. The
        frame this exchange returns is not applied: it can carry the
        zeroed telemetry of a measurement in progress. Before, a held duty
        (P&O at a duty limit, InCond at dI = dV = 0) skipped the wait and
        read() returned those zeros as 0 V / 0 A.
        """
        if not math.isfinite(duty_cycle):
            duty_cycle = 0.0
        self._duty = max(0.0, min(1.0, duty_cycle))
        if self._settling_time_s <= 0:
            self._send_cmd()
            return
        self._transact(self._duty, cmd=_CMD_SET_DUTY)
        self._duty_changed = True
        self._settled = False
        self._last_write_time = time.monotonic()

    # ── extras ───────────────────────────────────────────────────────────────

    def soft_stop(self) -> None:
        """Drive duty cycle to zero (safe shutdown)."""
        self.write(0.0)

    def request_sweep(
        self, poll_attempts: int = 20, poll_interval_s: float = 0.05
    ) -> SweepPoints | None:
        """Fetch the firmware's curve-tracer sweep result, if any.

        Three-step protocol: sends a bulk-dump request riding on a normal
        12-byte frame (current ``duty`` unchanged - a sweep already reroutes
        the panel off the SEPIC path firmware-side, so this doesn't disturb
        anything), reads the ack from the next normal frame (both are real
        telemetry exchanges - ``read()``/``vout``/``temperature_c`` reflect
        them same as any ``write()``), then issues the distinct
        ``_BULK_FRAME_LEN``-byte transaction. Returns a list of ``(V, I)``
        tuples in the same physical units as ``read()``/``vout`` (scaled by
        ``v_scale``/``i_scale``), or ``None`` if no sweep result was ready
        to fetch within ``poll_attempts``.

        The request is re-sent on *every* poll, not just the first, so
        this also covers "a sweep is still running, wait for it" - the
        firmware answers "nothing ready" (ack 0) until its result lands,
        and only an ask that arrives after that gets armed. Asking once and
        then polling with a bare frame would silently never retry.

        ``poll_interval_s`` must stay below the firmware's own frame
        timeout (``FRAME_TIMEOUT``, 100 ms in ``spi_slave_pio.rs``):
        polling slower than that lets the firmware time out *between* the
        Pi's frames, which resets its handshake state machine mid-exchange
        and (before the matching firmware fix) dropped the very result
        being fetched. ``_MAX_POLL_INTERVAL_S`` enforces the ceiling.

        ``partial`` on the result is True when a safety abort cut the sweep
        short.

        Raises ``RuntimeError`` if the bulk-read frame's magic byte or
        checksum doesn't match, or its point count disagrees with the ack's
        - a real link fault, not a "nothing ready yet" case.
        """
        if poll_interval_s > _MAX_POLL_INTERVAL_S:
            raise ValueError(
                f"poll_interval_s={poll_interval_s} exceeds the firmware's frame timeout "
                f"({_MAX_POLL_INTERVAL_S}s) - the firmware would time out between polls and "
                f"reset the bulk-read handshake, so the fetch could never complete"
            )

        # The request, its ack and the bulk read are one critical section.
        # The ack comes in the frame after the request, and the firmware then
        # expects a _BULK_FRAME_LEN-byte frame. A frame from another thread in
        # between (lamp keepalive or OFF) takes the ack, and the result is
        # lost. The sleep between polls stays outside the lock.
        for attempt in range(poll_attempts + 1):
            with self._lock:
                ack = self._send_cmd(cmd=_CMD_REQUEST_BULK_DUMP)
                # Already armed: an earlier ack read was lost on the way out.
                if not ack & 0x80:
                    time.sleep(_SPI_GAP_S)
                    # Not a second request: it would arm a result that landed
                    # in between, and its ack would come outside the lock.
                    ack = self._send_cmd()
                if ack & 0x80:
                    aborted = bool(self._status & _STATUS_SWEEP_ABORTED)
                    points = self._bulk_read(ack & 0x7F)
                    # Old firmware has no flag, but only an abort returns
                    # less than the full step count.
                    return SweepPoints(
                        points, partial=aborted or len(points) < _TRACER_SWEEP_POINTS
                    )
            if attempt < poll_attempts:
                time.sleep(poll_interval_s)
        return None

    def poll_sweep_progress(self) -> SweepProgress | None:
        """Poll the firmware's in-progress sweep state, for point-by-point
        drawing instead of waiting for a sweep to finish.

        Two-exchange protocol, mirroring the one-iteration lag in
        ``spi_slave_pio.rs``'s ``BulkState`` machine: the first exchange's
        MOSI carries ``_CMD_STREAM_POLL`` (its MISO is still whatever the
        firmware's previous state held - ordinary telemetry, applied via
        ``_apply_telemetry`` same as any other command byte); the *second*
        exchange's MISO carries the progress frame the firmware built in
        response, which is **not** telemetry-shaped and must not be passed
        to ``_apply_telemetry``.

        Returns ``None`` if no sweep has ever run yet, if either exchange's
        checksum fails, or if the payload doesn't look like a progress frame
        at all (see below) - this is a lossy, best-effort read (the bulk
        read remains authoritative once a sweep completes), so a dropped
        update is not reported as an error. Otherwise returns a
        ``SweepProgress`` - once a sweep has run, this keeps returning its
        final state (``active=False``) until the next sweep starts, since
        the firmware peeks rather than consumes.
        """
        # True when the firmware says no sweep has run since boot.
        self.no_sweep_reported = False
        with self._lock:
            self._send_cmd(cmd=_CMD_STREAM_POLL)
            # Not a duty frame: that would stop the on-board tracker.
            result = self._xfer_checked(self._duty, cmd=_CMD_READ_MEASUREMENT)
            status = self._status  # another thread can change it after the lock
        if result is None:
            return None

        if status != 0:
            # A progress frame has a status byte of 0 and telemetry never
            # does. So our stream-poll frame was lost, and these bytes are
            # V and I: they can look like a valid point.
            return None

        payload, _ack = result
        index = payload[0]
        flags = payload[5]
        final_point = bool(flags & _PROGRESS_FLAG_FINAL)

        if index == _PROGRESS_NO_SWEEP_INDEX:
            # 0xFF is also what a sweep that captured zero points (e.g.
            # auto_range() aborted immediately) reports as its one real
            # "sweep is over" update - there's no last point to give it a
            # real index, but it's not the same as "no sweep has ever run"
            # and must not be swallowed as one, or a consumer's `active`
            # state never gets the memo that the sweep ended. `final_point`
            # is what tells the two apart on the wire.
            if not final_point:
                self.no_sweep_reported = True
                return None
        elif index >= _TRACER_SWEEP_POINTS:
            # Not a valid point index, and not the no-sweep-yet sentinel
            # either. Most likely our CMD_STREAM_POLL request itself was
            # dropped (e.g. a MOSI checksum failure on that first exchange)
            # so the firmware never left Idle, and this second exchange's
            # MISO is just ordinary telemetry rather than a progress reply -
            # unlike the bulk-read handshake, there is no ack bit here to
            # confirm the reply is really what was asked for, so treat an
            # out-of-range index as "not trustworthy" rather than risk
            # rendering a bogus point built from misread V/I bytes.
            return None

        v_raw = (payload[1] << 8) | payload[2]
        i_raw = (payload[3] << 8) | payload[4]
        return SweepProgress(
            index=index,
            voltage=v_raw * self._v_scale + self._v_offset,
            current=i_raw * self._i_scale + self._i_offset,
            active=bool(flags & _PROGRESS_FLAG_ACTIVE),
            final_point=final_point,
        )

    def start_tracker(self, initial_duty: float = 0.5, *, v2: bool = False) -> None:
        """Start the AEE on the Pico, with the harness bench settings.

        ``v2`` selects the ``AEE v2`` settings.

        The Pico then sets the duty by itself. ``write()`` stops it, and so
        does half a second without SPI traffic, so keep calling
        ``tracker_status()``. Raises ``ConfigNotApplied`` if the Pico refuses
        or the firmware is too old.
        """
        if not 0.0 <= initial_duty <= 1.0:
            raise ValueError("initial_duty must be in [0, 1]")
        value = round(initial_duty * 1000) | (_START_TRACKER_V2 if v2 else 0)
        if not self._send_config_cmd(_CMD_START_TRACKER, value):
            raise ConfigNotApplied("this firmware cannot run the tracker, flash it again")

    def tracker_status(self) -> TrackerStatus | None:
        """Last step of the on-board tracker, or None if the reply was lost."""
        with self._lock:
            self._exchange(round(self._duty * 65535), _CMD_TRACKER_STATUS)
            time.sleep(_SPI_GAP_S)
            result = self._xfer_checked(self._duty, _CMD_READ_MEASUREMENT)
            status = self._status
        # Telemetry always has a status byte, this frame never does.
        if result is None or status != 0 or result[0][0] != _TRACKER_MAGIC:
            return None
        payload, flags = result
        duty, v_raw, i_raw = ((payload[n] << 8) | payload[n + 1] for n in (2, 4, 6))
        return TrackerStatus(
            seq=payload[1],
            duty=duty / 65535,
            voltage=v_raw * self._v_scale + self._v_offset,
            current=i_raw * self._i_scale + self._i_offset,
            searching=bool(flags & 0b10),
            stop_reason=None if flags & 0b01 else _TRACKER_STOPS[(flags >> 2) & 0b111],
        )

    def start_sweep(self) -> None:
        """Ask the firmware to start a curve-tracer sweep.

        Fire-and-forget - no ack, unlike ``request_sweep()``'s bulk-dump
        handshake. The relay may already be engaged from a previous sweep
        (multiple sweeps can run without releasing between them, see
        ``release_relay()``). Poll ``request_sweep()`` afterward to fetch
        the result once the sweep completes.
        """
        self._send_cmd(cmd=_CMD_START_SWEEP)

    def start_demo_sweep(self, bright: bool = False) -> None:
        """Ask the firmware to replay one of its two stored curves instead
        of sweeping a real panel.

        Same progress and bulk-read path as ``start_sweep()``, so the Pi,
        the server and the web UI are exercised over real SPI - but with
        no panel, no lamp and nothing dissipating in the bleed path. Use
        it to work on the loop away from a lit bench. Unlike the server's
        ``--demo`` flag, which fakes the source Pi-side, this still needs
        a board and does test the link.
        """
        self._send_cmd(cmd=_CMD_DEMO_SWEEP[bright])

    def release_relay(self) -> None:
        """Ask the firmware to disconnect the panel from the tracer's
        bleed path and hand it back to the SEPIC.

        The relay otherwise stays engaged across any number of sweeps
        started via ``start_sweep()`` or the physical ``But1`` press - it
        is no longer released automatically when a sweep ends.
        """
        self._send_cmd(cmd=_CMD_RELEASE_RELAY)

    # ── dynamic configuration ────────────────────────────────────────────────

    def set_divider_ranges(
        self,
        vin_range: str | int = "low",
        vout_range: str | int = "low",
    ) -> bool:
        """Configure the ADC voltage divider jumper settings for Vin and Vout dynamically.

        Parameters
        ----------
        vin_range, vout_range:
            Divider range setting: 'low' (~27.3V), 'mid' (~51.5V), 'full' (~75.6V),
            or raw integer 2, 1, 0. Defaults to 'low'.
        """
        vin_key = vin_range.lower() if isinstance(vin_range, str) else vin_range
        vout_key = vout_range.lower() if isinstance(vout_range, str) else vout_range
        if vin_key not in _DIVIDER_RANGE_MAP:
            raise ValueError(
                f"Invalid vin_range '{vin_range}'. Expected 'full', 'mid', 'low', or 0, 1, 2"
            )
        if vout_key not in _DIVIDER_RANGE_MAP:
            raise ValueError(
                f"Invalid vout_range '{vout_range}'. Expected 'full', 'mid', 'low', or 0, 1, 2"
            )

        vin_val = _DIVIDER_RANGE_MAP[vin_key]
        vout_val = _DIVIDER_RANGE_MAP[vout_key]
        payload = (vin_val << 8) | vout_val
        confirmed = self._send_config_cmd(_CMD_SET_CONFIG_JUMPERS, payload)
        self._vin_range = vin_range
        self._vout_range = vout_range
        return confirmed

    def set_ron(self, ron_mohm: int = 6) -> bool:
        """Configure switch on-resistance in mOhm dynamically.

        Parameters
        ----------
        ron_mohm:
            Switch on-resistance in mOhm (0..65535). Default: 6 mOhm, the
            IPP060N06N value. The fitted part is IPP200N25N3.
        """
        if not (0 <= ron_mohm <= 65535):
            raise ValueError(f"ron_mohm={ron_mohm} out of range 0..65535")
        confirmed = self._send_config_cmd(_CMD_SET_CONFIG_RON, ron_mohm)
        self._ron_mohm = ron_mohm
        return confirmed

    def set_max31865(self, enabled: bool = False) -> bool:
        """Enable or disable the MAX31865 RTD temperature sensor on the fly.

        Parameters
        ----------
        enabled:
            True to enable PT100 sensor polling; False to disable. Default: False.
        """
        payload = 1 if enabled else 0
        confirmed = self._send_config_cmd(_CMD_SET_CONFIG_MAX31865, payload)
        self._max31865_enabled = bool(enabled)
        return confirmed

    def set_cutoffs(
        self,
        i_max_ma: int | None = 1000,
        v_max_mv: int | None = 45000,
    ) -> bool:
        """Configure hardware safety cutoff limits dynamically.

        Parameters
        ----------
        i_max_ma:
            Maximum panel current in mA, 1..``CUTOFF_I_MAX_CEILING_MA``.
            Default: 1000 mA (1.0 A). If None, it is left unchanged.
        v_max_mv:
            Maximum input voltage in mV, 1..``CUTOFF_V_MAX_CEILING_MV``. The
            firmware also uses it for the output, but never above 40 V there.
            Default: 45000 mV (45 V), above the 40 V board design limit.
            If None, it is left unchanged.

        The firmware applies the same ceilings, so a host can only make the
        cutoffs tighter, never turn them off.
        """
        confirmed = True
        if i_max_ma is not None:
            if not (1 <= i_max_ma <= CUTOFF_I_MAX_CEILING_MA):
                raise ValueError(f"i_max_ma={i_max_ma} out of range 1..{CUTOFF_I_MAX_CEILING_MA}")
            confirmed = self._send_config_cmd(_CMD_SET_CONFIG_CUTOFF_I, i_max_ma)
            self._cutoff_i_max_ma = i_max_ma

        if v_max_mv is not None:
            if not (1 <= v_max_mv <= CUTOFF_V_MAX_CEILING_MV):
                raise ValueError(f"v_max_mv={v_max_mv} out of range 1..{CUTOFF_V_MAX_CEILING_MV}")
            confirmed = self._send_config_cmd(_CMD_SET_CONFIG_CUTOFF_V, v_max_mv) and confirmed
            self._cutoff_v_max_mv = v_max_mv
        return confirmed

    def reset_cutoff(self) -> bool:
        """Reset a tripped hardware safety cutoff, restoring normal gate drive operation."""
        return self._send_config_cmd(_CMD_RESET_CUTOFF, 0)

    def set_psu_target(self, vout_target_mv: int = 5000) -> bool:
        """Set target output voltage in mV for power supply mode.

        Parameters
        ----------
        vout_target_mv:
            Target voltage in mV, 0..``PSU_VOUT_TARGET_CEILING_MV``.
            Default: 5000 mV (5.0 V).
        """
        if not (0 <= vout_target_mv <= PSU_VOUT_TARGET_CEILING_MV):
            raise ValueError(
                f"vout_target_mv={vout_target_mv} out of range 0..{PSU_VOUT_TARGET_CEILING_MV}"
            )
        confirmed = self._send_config_cmd(_CMD_SET_CONFIG_PSU_TARGET, vout_target_mv)
        self._psu_vout_target_mv = vout_target_mv
        return confirmed

    def set_psu_fixed_duty(self, fixed_duty: float = 0.5) -> bool:
        """Set fixed duty cycle for power supply open-loop mode.

        Parameters
        ----------
        fixed_duty:
            Duty cycle (0.0..1.0). Default: 0.5 (50%).
        """
        fixed_duty = float(fixed_duty)
        if not math.isfinite(fixed_duty):
            fixed_duty = 0.0
        clamped = max(0.0, min(1.0, fixed_duty))
        duty_u16 = round(clamped * 65535)
        confirmed = self._send_config_cmd(_CMD_SET_CONFIG_FIXED_DUTY, duty_u16)
        self._psu_fixed_duty = clamped
        return confirmed

    def set_power_supply_mode(
        self,
        enabled: bool = False,
        open_loop: bool = False,
        vout_target_mv: int | None = 5000,
        fixed_duty: float | None = 0.5,
        *,
        confirm: bool = False,
    ) -> bool:
        """Activate or deactivate bench power supply mode and configure its parameters.

        PowerSupply mode drives the converter with no Pi watchdog, so turning
        it on needs two checks: the caller passes ``confirm=True`` after it
        made sure the input is a bench supply and not the panel, and the
        firmware only switches after it gets the same frame twice.

        Parameters
        ----------
        enabled:
            True to activate power supply mode; False for MPPT tracker mode. Default: False.
        open_loop:
            True for open-loop (fixed duty); False for closed-loop PI regulation. Default: False.
        vout_target_mv:
            Target output voltage in mV when in closed-loop mode. Default: 5000 mV (5.0 V).
            If None, existing target is retained.
        fixed_duty:
            Duty cycle (0.0..1.0) when in open-loop mode. Default: 0.5 (50%).
            If None, existing fixed duty is retained.
        confirm:
            Must be True when ``enabled`` is True.
        """
        if enabled and not confirm:
            raise ValueError(
                "set_power_supply_mode(enabled=True) needs confirm=True: check that "
                "the input is a bench supply, not the panel"
            )
        confirmed = True
        if vout_target_mv is not None and enabled:
            confirmed = self.set_psu_target(vout_target_mv)
        if fixed_duty is not None and enabled:
            confirmed = self.set_psu_fixed_duty(fixed_duty) and confirmed

        mode = 1 if enabled else 0
        loop_mode = 1 if open_loop else 0
        payload = (mode << 8) | loop_mode
        if enabled:
            try:
                # The firmware arms on the first frame and switches on the second.
                confirmed = (
                    self._send_config_cmd(_CMD_SET_CONFIG_PSU, payload, frames=2) and confirmed
                )
            except (ConfigNotApplied, OSError) as exc:
                # A lost reply does not show that the PSU stayed off.
                self._send_psu_off(loop_mode)
                self._psu_enabled = False
                failed = ConfigNotApplied(f"PSU not switched on, sent OFF ({exc})")
                failed.psu_enabled = False
                raise failed from exc
        else:
            confirmed = self._send_psu_off(payload)
        self._psu_enabled = bool(enabled)
        self._psu_open_loop = bool(open_loop)

        # Turning off goes first: a lost target must not keep the PSU on.
        if vout_target_mv is not None and not enabled:
            confirmed = self.set_psu_target(vout_target_mv) and confirmed
        if fixed_duty is not None and not enabled:
            confirmed = self.set_psu_fixed_duty(fixed_duty) and confirmed
        return confirmed

    def _send_psu_off(self, payload: int) -> bool:
        """Send "PSU off". Raises with ``psu_enabled`` True when it is not confirmed."""
        try:
            return self._send_config_cmd(_CMD_SET_CONFIG_PSU, payload, attempts=_PSU_OFF_ATTEMPTS)
        except (ConfigNotApplied, OSError) as exc:
            message = (
                "PSU OFF NOT CONFIRMED: the converter may still be powered, "
                f"cut the input supply ({exc})"
            )
            _log.error(message)
            self._psu_enabled = True
            failed = ConfigNotApplied(message)
            failed.psu_enabled = True
            raise failed from exc

    def configure(
        self,
        *,
        vin_range: str | int | None = None,
        vout_range: str | int | None = None,
        ron_mohm: int | None = None,
        max31865: bool | None = None,
        i_max_ma: int | None = None,
        v_max_mv: int | None = None,
        psu_enabled: bool | None = None,
        psu_open_loop: bool | None = None,
        psu_vout_target_mv: int | None = None,
        psu_fixed_duty: float | None = None,
        psu_confirm: bool = False,
    ) -> bool:
        """Batch configure dynamic hardware and firmware parameters.
        ``psu_confirm`` is passed on as ``set_power_supply_mode(confirm=...)``.

        Returns False when an old firmware could not acknowledge a command,
        and raises ``ConfigNotApplied`` at the first one that was not applied."""
        results: list[bool] = []

        def set_mode() -> None:
            if psu_enabled is not None or psu_open_loop is not None:
                results.append(
                    self.set_power_supply_mode(
                        enabled=self._psu_enabled if psu_enabled is None else psu_enabled,
                        open_loop=self._psu_open_loop if psu_open_loop is None else psu_open_loop,
                        vout_target_mv=None,
                        fixed_duty=None,
                        confirm=psu_confirm,
                    )
                )

        # Turning off goes first: a lost setting must not keep the PSU on.
        turning_off = psu_enabled is False
        if turning_off:
            set_mode()
        if vin_range is not None or vout_range is not None:
            results.append(
                self.set_divider_ranges(
                    vin_range=self._vin_range if vin_range is None else vin_range,
                    vout_range=self._vout_range if vout_range is None else vout_range,
                )
            )
        if ron_mohm is not None:
            results.append(self.set_ron(ron_mohm))
        if max31865 is not None:
            results.append(self.set_max31865(max31865))
        if i_max_ma is not None or v_max_mv is not None:
            results.append(self.set_cutoffs(i_max_ma=i_max_ma, v_max_mv=v_max_mv))

        if psu_vout_target_mv is not None:
            results.append(self.set_psu_target(psu_vout_target_mv))
        if psu_fixed_duty is not None:
            results.append(self.set_psu_fixed_duty(psu_fixed_duty))
        # The mode frame goes out only when the mode is asked for, so a new
        # target or duty alone never needs the PowerSupply confirmation.
        if not turning_off:
            set_mode()
        return all(results)

    def _send_cmd(self, cmd: int = 0) -> int:
        """Transact once at the current duty with *cmd*, apply the
        returned telemetry, and return the ack byte - the shared shape
        behind ``write()``/``start_sweep()``/``release_relay()``/
        ``request_sweep()``'s polling."""
        v_raw, i_raw, vout_raw, temp_raw, ack = self._transact(self._duty, cmd=cmd)
        self._apply_telemetry(v_raw, i_raw, vout_raw, temp_raw)
        return ack

    def _apply_telemetry(self, v_raw: int, i_raw: float, vout_raw: int, temp_raw: int) -> None:
        """Update ``read()``/``vout``/``temperature_c`` state from one frame."""
        self._v = v_raw * self._v_scale + self._v_offset
        self._i = i_raw * self._i_scale + self._i_offset
        self._vout = vout_raw * self._v_scale
        self._temp_raw = temp_raw
        self._has_read = True

    def _bulk_read(self, ack_count: int) -> list[tuple[float, float]]:
        """Issue the bulk-read transaction and parse its response.

        Called only once ``request_sweep()`` has seen an armed ack -
        *ack_count* is that ack's point count, cross-checked against the
        bulk frame's own count field (a cheap corruption signal).
        """
        # The firmware only re-arms its DMA for the larger bulk frame
        # *after* the ack exchange completes, but its PIO shifts as soon
        # as we assert CS - it does not wait for the CPU. Firing the bulk
        # transaction back-to-back with the ack read (the one exchange
        # with no natural gap in front of it) can therefore start
        # clocking a transmitter that has not been armed yet, which reads
        # back as a corrupted leading byte. Found on-target: bad magic
        # bytes with the low bits shifted out.
        time.sleep(_BULK_READ_ARM_DELAY_S)
        rx = self._transfer([0] * _BULK_FRAME_LEN)

        if rx[0] != _BULK_MAGIC:
            raise RuntimeError(
                f"SpiMcuSource.request_sweep(): bad bulk-frame magic "
                f"(got {rx[0]:#04x}, expected {_BULK_MAGIC:#04x})"
            )

        data = rx[:-1]
        expected_checksum = 0
        for byte in data:
            expected_checksum ^= byte
        if rx[-1] != expected_checksum:
            raise RuntimeError("SpiMcuSource.request_sweep(): bulk-frame checksum mismatch")

        count = rx[1]
        if count != ack_count:
            raise RuntimeError(
                f"SpiMcuSource.request_sweep(): point-count mismatch "
                f"(ack said {ack_count}, bulk frame said {count})"
            )
        if count > _TRACER_SWEEP_POINTS:
            # A weak XOR checksum can pass even with multi-bit corruption -
            # a count this large would index past the frame's point data
            # (rx is only _BULK_FRAME_LEN bytes) rather than just being
            # wrong, so this is checked explicitly instead of trusting the
            # count/checksum checks above to always catch it.
            raise RuntimeError(
                f"SpiMcuSource.request_sweep(): implausible point count {count} "
                f"(max {_TRACER_SWEEP_POINTS})"
            )

        points = []
        for idx in range(count):
            base = 2 + idx * 4
            v_raw = (rx[base] << 8) | rx[base + 1]
            i_raw = (rx[base + 2] << 8) | rx[base + 3]
            points.append(
                (v_raw * self._v_scale + self._v_offset, i_raw * self._i_scale + self._i_offset)
            )
        return points

    @property
    def consecutive_bad_frames(self) -> int:
        """Frames that failed validation since the last good one.

        Zero whenever the link is healthy. A sustained non-zero count
        means no valid frame is arriving at all, which is what a
        disconnected or unpowered board looks like - see the note where
        this is reset.
        """
        return self._consecutive_bad_frames

    @property
    def bad_frames(self) -> int:
        """Total frames rejected for a bad checksum (CRC) since this source
        was opened. A corrupted frame that passes its CRC is not counted.
        A caller takes the difference between two reads to count one run."""
        return self._bad_frames

    @property
    def gate_off(self) -> bool:
        """True when the last valid frame said that the Pico holds the gate at
        0 duty. Always False with firmware that does not report it."""
        valid = self._status & _STATUS_STATE_VALID
        return bool(valid and self._status & _STATUS_GATE_OFF)

    @property
    def settle_failures(self) -> int:
        """Total ``read()`` calls that got no settled measurement (timeout or
        exhausted polls) and returned NaN since this source was opened."""
        return self._settle_failures

    @property
    def duty(self) -> float:
        """Last duty cycle sent to the Pico."""
        return self._duty

    @property
    def vout(self) -> float:
        """Converter output voltage from the last ``write()`` transaction."""
        return self._vout

    @property
    def temperature_c(self) -> float | None:
        """Panel temperature in Celsius, or ``None`` if unavailable.

        The MAX31865 probe driver is disabled on the firmware side (no
        compatible probe on the bench) - this reads ``None`` until it's
        re-enabled.
        """
        signed = _to_signed_i16(self._temp_raw)
        if signed == _TEMP_NOT_AVAILABLE_CC:
            return None
        return signed / 100.0

    @property
    def vin_range(self) -> str | int:
        """Currently configured Vin ADC divider range ('low', 'mid', 'full')."""
        return self._vin_range

    @property
    def vout_range(self) -> str | int:
        """Currently configured Vout ADC divider range ('low', 'mid', 'full')."""
        return self._vout_range

    @property
    def ron_mohm(self) -> int:
        """Currently configured switch on-resistance in mOhm."""
        return self._ron_mohm

    @property
    def max31865_enabled(self) -> bool:
        """Whether MAX31865 RTD temperature sensor polling is enabled."""
        return self._max31865_enabled

    @property
    def cutoff_i_max_ma(self) -> int:
        """Current hardware cutoff limit for current in mA."""
        return self._cutoff_i_max_ma

    @property
    def cutoff_v_max_mv(self) -> int:
        """Current hardware cutoff limit for voltage in mV."""
        return self._cutoff_v_max_mv

    @property
    def psu_enabled(self) -> bool:
        """Whether power supply mode is enabled."""
        return self._psu_enabled

    @property
    def psu_open_loop(self) -> bool:
        """Whether power supply mode is in open-loop (fixed duty) mode."""
        return self._psu_open_loop

    @property
    def psu_vout_target_mv(self) -> int:
        """Target output voltage in mV for power supply closed-loop mode."""
        return self._psu_vout_target_mv

    @property
    def psu_fixed_duty(self) -> float:
        """Fixed duty cycle (0.0..1.0) for power supply open-loop mode."""
        return self._psu_fixed_duty

    # ── lamp dimmer ───────────────────────────────────────────────────────────

    def set_dimmer_alpha(
        self, alpha_deg: float, *, max_on_s: float = DEFAULT_LAMP_WINDOW_S
    ) -> None:
        """Set the lamp firing angle (0 = full on, 180 = off) and keep it alive.

        The lamp is on for at most *max_on_s* seconds: the keepalive thread sends
        OFF at the deadline and stops. A new call starts a new deadline.
        """
        window = validate_max_on_s(max_on_s)
        wire = alpha_to_wire(alpha_deg)
        if wire == WIRE_ALPHA_OFF:
            self.dimmer_off()
            return
        with self._lock:
            try:
                self._send_dimmer_cmd(_CMD_DIMMER_SET_ALPHA, wire)
            except BaseException:
                # The lamp state is unknown: report off and let the keepalive end.
                self._dimmer_wire = WIRE_ALPHA_OFF
                self._dimmer_deadline = None
                raise
            self._dimmer_wire = wire
            self._dimmer_deadline = time.monotonic() + window
        self._start_dimmer_keepalive()

    def set_dimmer_power(self, fraction: float, *, max_on_s: float = DEFAULT_LAMP_WINDOW_S) -> None:
        """Set the lamp power as a fraction of full power (resistive lamp)."""
        self.set_dimmer_alpha(alpha_for_power(fraction), max_on_s=max_on_s)

    def dimmer_off(self) -> None:
        """Switch the lamp off and stop the keepalive. Never call it from the keepalive thread."""
        try:
            # State and OFF frame first: a stale resend then sees OFF, and a
            # signal during the join below cannot skip the OFF frame.
            with self._lock:
                self._dimmer_wire = WIRE_ALPHA_OFF
                self._dimmer_deadline = None
                self._send_dimmer_cmd(_CMD_DIMMER_SET_ALPHA, WIRE_ALPHA_OFF)
        finally:
            self._stop_dimmer_keepalive()

    def confirm_dimmer_off(self) -> bool:
        """After dimmer_off: True when the dimmer status shows that the lamp does not fire.

        Needs two status reads of the Pico, both taken after this call started, because
        the dimmer can answer with an old frame. Resends OFF while unconfirmed, as the
        SPI frame can be lost. Also True when a new on-command replaced the OFF.
        Returns False after _OFF_CONFIRM_S; never raises on a link error.
        """
        start = sent = time.monotonic()
        first_read: float | None = None
        while True:
            with self._lock:
                if self._dimmer_wire != WIRE_ALPHA_OFF:
                    return True
            try:
                status = self.dimmer_status()
            except Exception:
                _log.exception("dimmer status read failed")
                status = None
            now = time.monotonic()
            if (
                status is not None
                and status.link_ok
                and status.set_alpha_deg >= ALPHA_OFF_DEG
                and status.applied_alpha_deg is None
            ):
                read = now - status.age_s
                # The age is rounded down, so the read can be one step older.
                if read - _AGE_UNIT_S >= start:
                    if first_read is None:
                        first_read = read
                    elif read - first_read > _OFF_READ_GAP_S:
                        return True
            else:
                first_read = None
            if now - start >= _OFF_CONFIRM_S:
                return False
            if now - sent >= _OFF_RESEND_S:
                sent = now
                try:
                    with self._lock:
                        if self._dimmer_wire == WIRE_ALPHA_OFF:
                            self._send_dimmer_cmd(_CMD_DIMMER_SET_ALPHA, WIRE_ALPHA_OFF)
                except Exception:
                    _log.exception("dimmer OFF failed")
            time.sleep(_OFF_POLL_S)

    def _dimmer_off_retry(self) -> Exception | None:
        """Try dimmer_off up to _OFF_ATTEMPTS times. Returns the last error, or None on success."""
        error: Exception | None = None
        for _ in range(_OFF_ATTEMPTS):
            try:
                self.dimmer_off()
                return None
            except Exception as exc:
                error = exc
                _log.exception("dimmer OFF failed")
        return error

    def dimmer_window_left_s(self) -> float | None:
        """Seconds until the host switches the lamp off, or None when the lamp is off."""
        with self._lock:
            deadline = self._dimmer_deadline
            if self._dimmer_wire == WIRE_ALPHA_OFF or deadline is None:
                return None
            return max(0.0, deadline - time.monotonic())

    @contextmanager
    def lamp_window(
        self,
        *,
        power: float | None = None,
        alpha_deg: float | None = None,
        max_on_s: float = DEFAULT_LAMP_WINDOW_S,
    ) -> Iterator[None]:
        """Lamp on inside the block, always off after it (also on an exception or Ctrl-C).

        Raises DimmerRefused, after sending OFF, if the dimmer reports a trip.
        """
        if (power is None) == (alpha_deg is None):
            raise ValueError("give exactly one of power and alpha_deg")
        validate_max_on_s(max_on_s)
        body_failed = False
        try:
            if power is not None:
                self.set_dimmer_power(power, max_on_s=max_on_s)
            else:
                self.set_dimmer_alpha(alpha_deg, max_on_s=max_on_s)
            status = self._confirm_dimmer_link()
            if status.tripped:
                raise DimmerRefused(
                    f"dimmer exposure limiter tripped, wait {status.budget_s} s and retry"
                )
            yield
        except BaseException:
            body_failed = True
            raise
        finally:
            error = self._dimmer_off_retry()
            if error is None and not self.confirm_dimmer_off():
                error = RuntimeError(OFF_UNCONFIRMED_ERROR)
                _log.error(OFF_UNCONFIRMED_ERROR)
            # Never replace the original exception. After a normal body the
            # caller must hear that the lamp state is unknown.
            if error is not None and not body_failed:
                raise error

    def _confirm_dimmer_link(self) -> DimmerStatus:
        """Poll for a valid status with link_ok, or raise DimmerRefused (fail closed)."""
        end = time.monotonic() + _LINK_CONFIRM_S
        while True:
            status = self.dimmer_status()
            if status is not None and status.link_ok:
                return status
            if status is not None and status.version_mismatch:
                raise DimmerRefused(VERSION_MISMATCH_ERROR)
            if time.monotonic() >= end:
                raise DimmerRefused("dimmer link not confirmed")
            time.sleep(_LINK_POLL_S)

    def dimmer_status(self) -> DimmerStatus | None:
        """Read the dimmer status through the Pico, or None if no valid reply.

        The reply is in the MISO of the exchange after the request, like the
        sweep progress poll. The request goes twice (see ``_send_dimmer_cmd``).
        If the Pico took the first one, the second exchange already carries the
        reply, else the one after it does.
        """
        for _ in range(_DIMMER_STATUS_ATTEMPTS):
            with self._lock:
                self._exchange(0, _CMD_DIMMER_STATUS)
                time.sleep(_SPI_GAP_S)
                early = self._exchange(0, _CMD_DIMMER_STATUS)
                time.sleep(_SPI_GAP_S)
                # Not a duty frame: that would stop the on-board tracker.
                rx = self._exchange(round(self._duty * 65535), _CMD_READ_MEASUREMENT)
            status = parse_status_frame(early) or parse_status_frame(rx)
            if status is not None:
                if status.tripped:
                    with self._lock:
                        lamp_on = self._dimmer_wire != WIRE_ALPHA_OFF
                    # The lock is released here: dimmer_off joins the keepalive
                    # thread, which needs the lock. This OFF is the acknowledgment
                    # the dimmer waits for before it accepts "on" again.
                    if lamp_on:
                        self.dimmer_off()
                return status
        return None

    def _start_dimmer_keepalive(self) -> None:
        with self._lock:
            if (
                self._dimmer_thread is not None
                and self._dimmer_thread.is_alive()
                and not self._dimmer_stop.is_set()
            ):
                return
            self._dimmer_stop = threading.Event()
            thread = threading.Thread(
                target=_dimmer_keepalive_loop,
                args=(weakref.ref(self), self._dimmer_stop, self._dimmer_keepalive_s),
                name="dimmer-keepalive",
                daemon=True,
            )
            self._dimmer_thread = thread
            thread.start()

    def _stop_dimmer_keepalive(self) -> None:
        self._dimmer_stop.set()
        thread = self._dimmer_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=_DIMMER_HOST_TIMEOUT_S)
        self._dimmer_thread = None

    def _dimmer_resend(self) -> bool:
        """Resend the alpha, or send OFF at the deadline. False means the thread must end."""
        with self._lock:
            if self._dimmer_wire == WIRE_ALPHA_OFF:
                return False
            deadline = self._dimmer_deadline
            if deadline is not None and time.monotonic() >= deadline:
                # Set the state first so it is right even if the send fails.
                self._dimmer_wire = WIRE_ALPHA_OFF
                self._dimmer_deadline = None
                self._dimmer_stop.set()
                self._send_dimmer_cmd(_CMD_DIMMER_SET_ALPHA, WIRE_ALPHA_OFF)
                return False
            self._send_dimmer_cmd(_CMD_DIMMER_SET_ALPHA, self._dimmer_wire)
            return True

    @property
    def is_dimmer_active(self) -> bool:
        """True while the lamp is on and the keepalive thread runs."""
        thread = self._dimmer_thread
        return self._dimmer_wire != WIRE_ALPHA_OFF and thread is not None and thread.is_alive()

    def __del__(self) -> None:
        stop = getattr(self, "_dimmer_stop", None)
        if stop is not None:
            stop.set()

    # ── resource management ──────────────────────────────────────────────────

    def close(self, *, lamp_off: bool = True) -> None:
        """Switch the lamp off, then release the SPI device.

        Pass ``lamp_off=False`` only if this process never turned the lamp on, so
        that it does not cut a lamp that another process holds.
        """
        try:
            if lamp_off:
                self.dimmer_off()
            else:
                self._stop_dimmer_keepalive()
        except OSError:
            pass
        finally:
            self._spi.close()

    def __enter__(self) -> SpiMcuSource:
        return self

    def __exit__(self, *_: object) -> None:
        try:
            self.soft_stop()
        finally:
            self.close()


def _dimmer_keepalive_loop(
    source_ref: weakref.ref, stop: threading.Event, interval_s: float
) -> None:
    # Holds only a weak reference so a dropped source can be collected.
    wait_s = interval_s
    while not stop.wait(wait_s):
        source = source_ref()
        if source is None:
            return
        try:
            if not source._dimmer_resend():
                return
            deadline = source._dimmer_deadline
            # Wake up at the deadline, not up to one interval after it.
            wait_s = interval_s
            if deadline is not None:
                wait_s = min(interval_s, max(0.001, deadline - time.monotonic()))
        except Exception:
            # The Pico turns the lamp off after its timeout; report that state.
            _log.exception("dimmer keepalive failed, sending OFF")
            with source._lock:
                source._dimmer_wire = WIRE_ALPHA_OFF
                source._dimmer_deadline = None
                # Not dimmer_off: it would join this very thread.
                for _ in range(_OFF_ATTEMPTS):
                    try:
                        source._send_dimmer_cmd(_CMD_DIMMER_SET_ALPHA, WIRE_ALPHA_OFF)
                        break
                    except Exception:
                        _log.exception("dimmer OFF failed, lamp will time out")
            return
        del source
