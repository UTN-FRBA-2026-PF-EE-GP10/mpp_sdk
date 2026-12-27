"""Unit tests for SpiMcuSource.

`spidev` is a real Linux-only C-backed module and isn't installed in the
base dev environment (it's the optional ``[hardware]`` extra) - a minimal
fake is injected into ``sys.modules`` before importing
``mpp_sdk.io.spi_mcu`` so these tests run everywhere.
"""

import math
import re
import sys
import types
from pathlib import Path

import pytest


class _FakeSpiDev:
    """Stands in for `spidev.SpiDev`. `next_rx`, if set, is returned by the
    next `xfer2()` call (and cleared); otherwise `responses` (if non-empty)
    is popped from the front; otherwise an all-zero 12-byte MISO frame is
    returned. That frame does *not* validate - CRC-8 over nine zero bytes
    is 0x0F, not 0x00 - so it stands in for "link says nothing usable",
    which is what the tests using it expect."""

    def __init__(self) -> None:
        self.max_speed_hz: int | None = None
        self.mode: int | None = None
        self.closed = False
        self.sent: list[list[int]] = []
        self.next_rx: list[int] | None = None
        self.responses: list[list[int]] = []
        self.raise_on_xfer: Exception | None = None

    def open(self, bus: int, device: int) -> None:
        self.bus, self.device = bus, device

    def xfer2(self, tx: list[int]) -> list[int]:
        if self.raise_on_xfer is not None:
            raise self.raise_on_xfer
        self.sent.append(list(tx))
        if self.next_rx is not None:
            rx, self.next_rx = self.next_rx, None
            self._last_rx = rx
            return rx
        if self.responses:
            rx = self.responses.pop(0)
            self._last_rx = rx
            return rx
        if hasattr(self, "_last_rx"):
            return self._last_rx
        return [0] * 12

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def spi_mcu_source(monkeypatch):
    """Import `SpiMcuSource` with a fake `spidev` module installed, and
    return the class - each test constructs its own instance so it gets
    its own `_FakeSpiDev`."""
    fake_module = types.ModuleType("spidev")
    fake_module.SpiDev = _FakeSpiDev
    monkeypatch.setitem(sys.modules, "spidev", fake_module)

    # `mpp_sdk.io.spi_mcu` may already be cached in sys.modules - e.g. from
    # another test file's own (differently-faked, or real) `spidev` import
    # earlier in the same pytest session. `import ... as _spidev` binds a
    # name once at that first import and a cached module isn't re-executed,
    # so without evicting it here, this fixture's fake would silently not
    # take effect and every test would fail against whichever `spidev` got
    # bound first. Force a fresh import so it binds to *this* fixture's fake.
    monkeypatch.delitem(sys.modules, "mpp_sdk.io.spi_mcu", raising=False)

    from mpp_sdk.io.spi_mcu import SpiMcuSource

    def _factory(*args, settling_time_s: float = 0.0, **kwargs):
        return SpiMcuSource(*args, settling_time_s=settling_time_s, **kwargs)

    return _factory


def _miso_frame(
    v_raw: int,
    i_raw: int,
    vout_raw: int,
    temp_raw: int,
    *,
    ack: int = 0,
    corrupt: bool = False,
    settled: int = 1,
) -> list[int]:
    # Imported here, not at module scope: `mpp_sdk.io.spi_mcu` pulls in
    # `spidev`, which only exists once the `spi_mcu_source` fixture has
    # installed its fake. Every caller of this helper takes that fixture.
    from mpp_sdk.io.spi_mcu import crc8

    data = [
        (v_raw >> 8) & 0xFF,
        v_raw & 0xFF,
        (i_raw >> 8) & 0xFF,
        i_raw & 0xFF,
        (vout_raw >> 8) & 0xFF,
        vout_raw & 0xFF,
        (temp_raw >> 8) & 0xFF,
        temp_raw & 0xFF,
    ]
    # ack participates in the checksum (see firmware's build_tx_frame) so
    # a flipped ack bit can't spoof "sweep ready" at the Pi.
    checksum = crc8([*data, ack, settled])
    if corrupt:
        checksum ^= 0x01
    return [*data, checksum, ack, settled, 0]


# Mirrors spi_mcu.py's private _TRACER_SWEEP_POINTS/_BULK_MAGIC/
# _BULK_FRAME_LEN constants - must match firmware/pipico_board/src/
# spi_slave_pio.rs's bulk-read frame shape exactly.
_TEST_TRACER_SWEEP_POINTS = 40
_TEST_BULK_MAGIC = 0xC5
_TEST_BULK_FRAME_LEN = 2 + _TEST_TRACER_SWEEP_POINTS * 4 + 1


def _bulk_frame(
    points: list[tuple[int, int]],
    *,
    magic: int = _TEST_BULK_MAGIC,
    count_override: int | None = None,
    corrupt: bool = False,
) -> list[int]:
    count = len(points) if count_override is None else count_override
    data = [magic, count]
    for v_raw, i_raw in points:
        data += [(v_raw >> 8) & 0xFF, v_raw & 0xFF, (i_raw >> 8) & 0xFF, i_raw & 0xFF]
    data += [0] * (2 + _TEST_TRACER_SWEEP_POINTS * 4 - len(data))
    checksum = 0
    for byte in data:
        checksum ^= byte
    if corrupt:
        checksum ^= 0x01
    return [*data, checksum]


_FIRMWARE_TRACER_SRC = (
    Path(__file__).parent.parent / "firmware/pipico_board/src/mode_curve_tracer.rs"
)


def test_sweep_point_count_matches_the_firmware(spi_mcu_source):
    """The SDK sizes the bulk read from its own copy of the firmware's
    point count; nothing on the wire negotiates it, so a mismatch only
    shows up on hardware as a checksum error on every fetch."""
    # The fixture installs the fake spidev that importing spi_mcu needs.
    from mpp_sdk.io.spi_mcu import _TRACER_SWEEP_POINTS

    src = _FIRMWARE_TRACER_SRC.read_text(encoding="utf-8")
    matches = re.findall(
        r"^(?:pub(?:\([^)]*\))?\s+)?const\s+TRACER_SWEEP_POINTS\s*:\s*usize\s*=\s*([\d_]+)\s*;",
        src,
        re.MULTILINE,
    )
    if len(matches) != 1:
        pytest.fail(
            f"expected exactly one top-level TRACER_SWEEP_POINTS declaration in "
            f"{_FIRMWARE_TRACER_SRC}, found {len(matches)} - update this test if its shape changed"
        )
    firmware_points = int(matches[0].replace("_", ""))
    assert firmware_points == _TRACER_SWEEP_POINTS
    assert firmware_points == _TEST_TRACER_SWEEP_POINTS


# ------------------------------------------------------------------
# Byte-order round-trip
# ------------------------------------------------------------------


def test_write_encodes_duty_and_mosi_checksum(spi_mcu_source):
    src = spi_mcu_source()
    src.write(0.5)
    # duty_u16 = round(0.5 * 65535) = 32768 = 0x8000
    from mpp_sdk.io.spi_mcu import crc8

    assert src._spi.sent[-1][:4] == [0x80, 0x00, crc8([0x80, 0x00, 0x00]), 0x00]


def test_read_decodes_calibrated_miso_frame(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(v_raw=5000, i_raw=250, vout_raw=3300, temp_raw=0)
    src.write(0.5)
    v, i = src.read()
    assert v == pytest.approx(5.0)
    assert i == pytest.approx(0.25)
    assert src.vout == pytest.approx(3.3)
    assert src.temperature_c == pytest.approx(0.0)


def test_temperature_sentinel_reads_as_none(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=-32768 & 0xFFFF)
    src.write(0.0)
    assert src.temperature_c is None


# ------------------------------------------------------------------
# Checksum rejection
# ------------------------------------------------------------------


def test_corrupted_miso_frame_keeps_last_good_values(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(v_raw=5000, i_raw=250, vout_raw=3300, temp_raw=0)
    src.write(0.5)

    src._spi.next_rx = _miso_frame(v_raw=1234, i_raw=999, vout_raw=8888, temp_raw=500, corrupt=True)
    src.write(0.5)

    v, i = src.read()
    assert v == pytest.approx(5.0)
    assert i == pytest.approx(0.25)
    assert src.vout == pytest.approx(3.3)


def test_transact_reports_ack_zero_on_checksum_failure_not_stale_cache(spi_mcu_source):
    """A corrupted frame must not replay a stale *armed* ack - unlike
    V/I/Vout/temp (legitimately held over from the last good frame), ack
    is an edge-triggered handshake signal: replaying a stale value could
    spuriously re-trigger `_bulk_read()` against an already-consumed (or
    never-existent) sweep."""
    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(v_raw=1000, i_raw=100, vout_raw=0, temp_raw=0, ack=0x85)
    _, _, _, _, ack = src._transact(0.0)
    assert ack == 0x85

    src._spi.next_rx = _miso_frame(
        v_raw=2000, i_raw=200, vout_raw=0, temp_raw=0, ack=0x85, corrupt=True
    )
    v_raw, _, _, _, ack = src._transact(0.0)
    assert ack == 0
    assert v_raw == 1000  # telemetry still replays the last-good frame


# ------------------------------------------------------------------
# Duty clamping
# ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("requested", "expected"),
    [(0.0, 0.0), (1.0, 1.0), (-0.5, 0.0), (1.5, 1.0)],
)
def test_write_clamps_duty(spi_mcu_source, requested, expected):
    src = spi_mcu_source()
    src.write(requested)
    assert src.duty == pytest.approx(expected)


@pytest.mark.parametrize("requested", [float("nan"), float("inf"), float("-inf")])
def test_write_sends_zero_duty_for_a_non_finite_request(spi_mcu_source, requested):
    """min(1.0, nan) is 1.0, so a plain clamp would send full duty."""
    src = spi_mcu_source()
    src.write(requested)
    assert src.duty == 0.0
    duty_h, duty_l = src._spi.sent[-1][0], src._spi.sent[-1][1]
    assert (duty_h, duty_l) == (0, 0)


# ------------------------------------------------------------------
# read() before write()
# ------------------------------------------------------------------


def test_read_before_write_raises(spi_mcu_source):
    src = spi_mcu_source()
    with pytest.raises(RuntimeError):
        src.read()


def test_read_after_write_succeeds(spi_mcu_source):
    src = spi_mcu_source()
    src.write(0.5)
    src.read()  # does not raise


# ------------------------------------------------------------------
# __exit__ teardown
# ------------------------------------------------------------------


def test_exit_closes_even_if_soft_stop_raises(spi_mcu_source, monkeypatch):
    src = spi_mcu_source()

    def _raise(_duty, cmd=0):
        raise RuntimeError("simulated SPI fault")

    monkeypatch.setattr(src, "_transact", _raise)

    with pytest.raises(RuntimeError):
        src.__exit__(None, None, None)
    assert src._spi.closed


# ------------------------------------------------------------------
# request_sweep() - curve-tracer bulk-read protocol
# ------------------------------------------------------------------


def test_request_sweep_sends_cmd_byte(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import crc8

    src = spi_mcu_source()
    src.request_sweep(poll_attempts=0)
    # duty defaults to 0.0 -> duty_h=duty_l=0; cmd is byte index 3 and
    # participates in the checksum (index 2), so checksum = crc8(0, 0, 0xB1).
    assert src._spi.sent[0][:4] == [0x00, 0x00, crc8([0x00, 0x00, 0xB1]), 0xB1]


def test_request_sweep_returns_none_when_never_armed(spi_mcu_source):
    src = spi_mcu_source()
    # Every response is a plain (ack=0) telemetry frame - never armed.
    result = src.request_sweep(poll_attempts=3, poll_interval_s=0)
    assert result is None


def test_request_sweep_resends_cmd_on_every_poll(spi_mcu_source):
    """Asking once and then polling with bare frames can never arm a sweep
    that is still running when the first ask goes out - the firmware only
    replies "ready" to a request that arrives *after* the result lands."""
    src = spi_mcu_source()
    src.request_sweep(poll_attempts=3, poll_interval_s=0)
    # 1 initial ask + 3 polls, each one a request and then the ack read.
    assert [frame[3] for frame in src._spi.sent] == [0xB1, 0x00] * 4


def test_flipped_ack_bit_does_not_trigger_a_bulk_read(spi_mcu_source):
    """A corrupted ack byte must fail the frame checksum rather than send
    us clocking a bulk-sized read at firmware that is still sending
    12-byte telemetry - the ack is a command to us, not a reading."""
    src = spi_mcu_source()
    frame = _miso_frame(v_raw=1000, i_raw=100, vout_raw=0, temp_raw=0, ack=0x00)
    frame[9] = 0x80  # bit flip on the wire, checksum left as-built
    src._spi.responses = [frame]
    result = src.request_sweep(poll_attempts=0)
    assert result is None
    # Only the request frame went out - no oversized bulk transaction.
    assert all(len(sent) == 12 for sent in src._spi.sent)


def test_request_sweep_rejects_poll_interval_past_firmware_timeout(spi_mcu_source):
    """Polling slower than the firmware's own frame timeout makes it time
    out between our frames and reset the handshake mid-exchange."""
    src = spi_mcu_source()
    with pytest.raises(ValueError, match="frame timeout"):
        src.request_sweep(poll_attempts=3, poll_interval_s=0.2)


def test_request_sweep_still_updates_telemetry_while_polling(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.responses = [_miso_frame(v_raw=5000, i_raw=250, vout_raw=3300, temp_raw=0)]
    src.request_sweep(poll_attempts=0)
    v, i = src.read()
    assert v == pytest.approx(5.0)
    assert i == pytest.approx(0.25)


def test_request_sweep_fetches_points_when_armed(spi_mcu_source):
    src = spi_mcu_source()
    points = [(1000 * n, 100 * n) for n in range(5)]
    # 1) response to the request-carrying frame itself: never armed yet
    #    (the firmware only acks on the *next* frame - see spi_slave_pio.rs's
    #    BulkState doc comment).
    # 2) the following normal poll: now armed, ack = 0x80 | count.
    # 3) the bulk-read transaction's response.
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, ack=0),
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, ack=0x80 | len(points)),
        _bulk_frame(points),
    ]
    result = src.request_sweep(poll_attempts=5, poll_interval_s=0)
    assert result == [pytest.approx((v / 1000, i / 1000)) for v, i in points]
    # The bulk-read transaction is a distinct, larger transfer.
    assert len(src._spi.sent[-1]) == _TEST_BULK_FRAME_LEN


def test_request_sweep_raises_on_bad_magic(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, ack=0),
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, ack=0x81),
        _bulk_frame([(1, 1)], magic=0x00),
    ]
    with pytest.raises(RuntimeError, match="magic"):
        src.request_sweep(poll_attempts=5, poll_interval_s=0)


def test_request_sweep_raises_on_bulk_checksum_mismatch(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, ack=0),
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, ack=0x81),
        _bulk_frame([(1, 1)], corrupt=True),
    ]
    with pytest.raises(RuntimeError, match="checksum"):
        src.request_sweep(poll_attempts=5, poll_interval_s=0)


def test_request_sweep_raises_on_point_count_mismatch(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, ack=0),
        # Ack says 3 points ready...
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, ack=0x83),
        # ...but the bulk frame itself says 2 - a corruption signal.
        _bulk_frame([(1, 1), (2, 2)], count_override=2),
    ]
    with pytest.raises(RuntimeError, match="point-count mismatch"):
        src.request_sweep(poll_attempts=5, poll_interval_s=0)


def test_request_sweep_raises_on_implausible_point_count(spi_mcu_source):
    src = spi_mcu_source()
    # ack and bulk-frame counts agree (so the mismatch check above doesn't
    # catch it) but both say one more than _TEST_TRACER_SWEEP_POINTS, which
    # would index past the frame if not checked explicitly.
    implausible = _TEST_TRACER_SWEEP_POINTS + 1
    # The ack carries the count in 7 bits (0x80 | count); past that this
    # case cannot be expressed on the wire at all.
    assert implausible <= 0x7F, "point count no longer fits the 7-bit ack"
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, ack=0),
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, ack=0x80 | implausible),
        _bulk_frame([(1, 1), (2, 2)], count_override=implausible),
    ]
    with pytest.raises(RuntimeError, match="implausible point count"):
        src.request_sweep(poll_attempts=5, poll_interval_s=0)


# ------------------------------------------------------------------
# start_sweep()/release_relay() - SPI-triggered sweeps
# ------------------------------------------------------------------


def test_start_sweep_sends_cmd_byte(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import crc8

    src = spi_mcu_source()
    src.start_sweep()
    # duty defaults to 0.0 -> duty_h=duty_l=0; checksum = crc8(0, 0, 0xB2).
    assert src._spi.sent[-1][:4] == [0x00, 0x00, crc8([0x00, 0x00, 0xB2]), 0xB2]


def test_release_relay_sends_cmd_byte(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import crc8

    src = spi_mcu_source()
    src.release_relay()
    # duty defaults to 0.0 -> duty_h=duty_l=0; checksum = crc8(0, 0, 0xB3).
    assert src._spi.sent[-1][:4] == [0x00, 0x00, crc8([0x00, 0x00, 0xB3]), 0xB3]


def test_start_sweep_still_updates_telemetry(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(v_raw=5000, i_raw=250, vout_raw=3300, temp_raw=0)
    src.start_sweep()
    v, i = src.read()
    assert v == pytest.approx(5.0)
    assert i == pytest.approx(0.25)


# ------------------------------------------------------------------
# poll_sweep_progress() - point-by-point streaming
# ------------------------------------------------------------------


def _progress_frame(
    index: int,
    v_mv: int,
    i_ma: int,
    *,
    active: bool,
    final_point: bool,
    corrupt: bool = False,
) -> list[int]:
    flags = (0b01 if active else 0) | (0b10 if final_point else 0)
    data = [
        index & 0xFF,
        (v_mv >> 8) & 0xFF,
        v_mv & 0xFF,
        (i_ma >> 8) & 0xFF,
        i_ma & 0xFF,
        flags,
        0,
        0,
    ]
    from mpp_sdk.io.spi_mcu import crc8

    # ack is 0 on a progress frame, but still covered - matches firmware's
    # build_progress_frame.
    checksum = crc8([*data, 0, 0])
    if corrupt:
        checksum ^= 0x01
    return [*data, checksum, 0, 0, 0]  # ack=0 (a progress reply never also acks a bulk request)


def test_poll_sweep_progress_never_sends_a_duty_frame(spi_mcu_source):
    """One-iteration-lag protocol: the poll command rides the first
    exchange, the response to it rides the second."""
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0),
        _progress_frame(3, 12000, 150, active=True, final_point=False),
    ]
    src.poll_sweep_progress()
    assert len(src._spi.sent) == 2
    assert src._spi.sent[0][3] == 0xB4  # CMD_STREAM_POLL
    assert src._spi.sent[1][3] == 0x02  # read measurement


def test_poll_sweep_progress_parses_a_mid_sweep_point(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import SweepProgress

    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0),
        _progress_frame(3, 12000, 150, active=True, final_point=False),
    ]
    progress = src.poll_sweep_progress()
    assert progress == SweepProgress(
        index=3,
        voltage=pytest.approx(12.0),
        current=pytest.approx(0.15),
        active=True,
        final_point=False,
    )


def test_poll_sweep_progress_first_exchange_updates_telemetry_not_progress_fields(spi_mcu_source):
    """The first exchange's response is the firmware's previous (ordinary
    telemetry) state, not the progress frame - read()/vout() must reflect
    it same as any other command byte."""
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=5000, i_raw=250, vout_raw=3300, temp_raw=0),
        _progress_frame(3, 12000, 150, active=True, final_point=False),
    ]
    src.poll_sweep_progress()
    v, i = src.read()
    assert v == pytest.approx(5.0)
    assert i == pytest.approx(0.25)


def test_poll_sweep_progress_no_sweep_yet_returns_none(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0),
        _progress_frame(0xFF, 0, 0, active=False, final_point=False),
    ]
    assert src.poll_sweep_progress() is None


def test_poll_sweep_progress_corrupted_frame_returns_none_not_garbage(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0),
        _progress_frame(3, 12000, 150, active=True, final_point=False, corrupt=True),
    ]
    assert src.poll_sweep_progress() is None


def test_poll_sweep_progress_reports_the_final_point_flag(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0),
        _progress_frame(19, 8000, 210, active=False, final_point=True),
    ]
    progress = src.poll_sweep_progress()
    assert progress.active is False
    assert progress.final_point is True
    assert progress.index == 19


def test_poll_sweep_progress_zero_point_sweep_reports_final_not_none(spi_mcu_source):
    """A sweep that captured zero points (e.g. auto_range() aborted
    immediately) still uses index 0xFF for its one real "sweep is over"
    update - same sentinel as "no sweep has ever run" - but sets
    final_point, which is what tells the two apart. Losing that distinction
    would leave a consumer's `active` state stuck forever."""
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0),
        _progress_frame(0xFF, 0, 0, active=False, final_point=True),
    ]
    progress = src.poll_sweep_progress()
    assert progress is not None
    assert progress.active is False
    assert progress.final_point is True


def test_poll_sweep_progress_out_of_range_index_returns_none(spi_mcu_source):
    """An index that is neither a valid point (0..TRACER_SWEEP_POINTS) nor
    the no-sweep-yet sentinel (0xFF) isn't trustworthy as a progress frame
    at all - most likely our CMD_STREAM_POLL request was dropped (a MOSI
    checksum failure on the first exchange) and this second exchange's MISO
    is just ordinary telemetry, not a progress reply."""
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0),
        # The first index past the last valid point. It cannot collide with
        # the 0xFF sentinel while the firmware keeps the count at 127 or below.
        _progress_frame(_TEST_TRACER_SWEEP_POINTS, 12000, 150, active=True, final_point=False),
    ]
    assert src.poll_sweep_progress() is None


# ------------------------------------------------------------------
# Missing-board detection
# ------------------------------------------------------------------


def test_consecutive_bad_frames_counts_invalid_frames_and_resets(spi_mcu_source):
    """SPI has no presence detection: with no board attached MISO floats,
    every frame fails its checksum, and `_transact` keeps serving
    last-good telemetry without raising. The count is the only signal
    that nothing is on the other end."""
    src = spi_mcu_source()
    assert src.consecutive_bad_frames == 0

    # A floating MISO line reads all-ones or all-zeros; neither matches
    # the CRC of its own payload.
    src._spi.responses = [[0xFF] * 12, [0x00] * 12, [0xFF] * 12]
    for _ in range(3):
        src.write(0.0)
    assert src.consecutive_bad_frames == 3

    src._spi.next_rx = _miso_frame(v_raw=5000, i_raw=250, vout_raw=3300, temp_raw=0)
    src.write(0.0)
    assert src.consecutive_bad_frames == 0


def test_a_bad_frame_does_not_raise_so_the_count_is_the_only_signal(spi_mcu_source):
    """Pins the behaviour the count exists to compensate for - if this
    ever starts raising, the server's link-down check should be revisited
    rather than left as dead code."""
    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(v_raw=5000, i_raw=250, vout_raw=3300, temp_raw=0)
    src.write(0.0)

    src._spi.next_rx = [0xFF] * 12
    src.write(0.0)  # must not raise
    assert src.read() == pytest.approx((5.0, 0.25))
    assert src.consecutive_bad_frames == 1


def test_read_waits_for_settled_flag_when_duty_changed(spi_mcu_source):
    src = spi_mcu_source(settling_time_s=0.05)
    src._spi.next_rx = _miso_frame(v_raw=10000, i_raw=500, vout_raw=0, temp_raw=0, settled=1)
    src.write(0.0)
    v, i = src.read()
    assert v == pytest.approx(10.0)

    src._spi.responses = [
        _miso_frame(v_raw=10000, i_raw=500, vout_raw=0, temp_raw=0, settled=0),
        _miso_frame(v_raw=8000, i_raw=600, vout_raw=0, temp_raw=0, settled=1),
    ]
    src.write(0.5)
    v, i = src.read()
    assert v == pytest.approx(8.0)
    assert i == pytest.approx(0.6)


def _fast_settle_timeout(monkeypatch):
    module = sys.modules["mpp_sdk.io.spi_mcu"]
    monkeypatch.setattr(module, "_SETTLE_FIRST_POLL_S", 0.0)
    monkeypatch.setattr(module, "_SETTLE_POLL_INTERVAL_S", 0.0)
    monkeypatch.setattr(module, "_SETTLE_TIMEOUT_S", 0.02)


def test_read_never_applies_an_unsettled_frame(spi_mcu_source, monkeypatch):
    """The firmware zeroes its telemetry on a duty change. Before, read()
    applied those frames and returned 0 V / 0 A as a measurement."""
    src = spi_mcu_source(settling_time_s=0.05)
    _fast_settle_timeout(monkeypatch)
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, settled=0),
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, settled=0),
        _miso_frame(v_raw=9000, i_raw=400, vout_raw=0, temp_raw=0, settled=1),
    ]
    src.write(0.4)
    v, i = src.read()
    assert v == pytest.approx(9.0)
    assert i == pytest.approx(0.4)


def test_read_returns_nan_when_no_settled_frame_arrives_and_retries(spi_mcu_source, monkeypatch):
    src = spi_mcu_source(settling_time_s=0.05)
    _fast_settle_timeout(monkeypatch)
    src._spi.next_rx = _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, settled=0)
    src.write(0.4)
    v, i = src.read()
    assert math.isnan(v)
    assert math.isnan(i)

    # The next read asks again instead of serving the NaN for good.
    src._spi.next_rx = _miso_frame(v_raw=9000, i_raw=400, vout_raw=0, temp_raw=0, settled=1)
    v, i = src.read()
    assert v == pytest.approx(9.0)


def test_a_held_duty_still_waits_for_a_fresh_settled_measurement(spi_mcu_source, monkeypatch):
    """Found on the bench: InCond and P&O hold the duty sometimes. The
    write exchange then returned the firmware's zeroed telemetry and read()
    passed it on as 0 V / 0 A, while the scope showed no drop."""
    src = spi_mcu_source(settling_time_s=0.05)
    _fast_settle_timeout(monkeypatch)
    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, settled=0),
        _miso_frame(v_raw=17000, i_raw=260, vout_raw=0, temp_raw=0, settled=1),
    ]
    src.write(0.42)
    assert src.read() == (pytest.approx(17.0), pytest.approx(0.26))

    src._spi.responses = [
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, settled=0),
        _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, settled=0),
        _miso_frame(v_raw=16900, i_raw=261, vout_raw=0, temp_raw=0, settled=1),
    ]
    src.write(0.42)  # same duty
    write_tx = src._spi.sent[-1]
    assert write_tx[3] == 0x01  # CMD_SET_DUTY: the firmware measures again
    v, i = src.read()
    assert v == pytest.approx(16.9)
    assert i == pytest.approx(0.261)


def test_write_without_settling_sends_a_plain_frame(spi_mcu_source):
    src = spi_mcu_source(settling_time_s=0.0)
    src._spi.next_rx = _miso_frame(v_raw=17000, i_raw=260, vout_raw=0, temp_raw=0)
    src.write(0.42)
    assert src._spi.sent[-1][3] == 0x00
    assert src.read() == (pytest.approx(17.0), pytest.approx(0.26))


def test_read_resends_the_duty_once_when_no_settled_measurement_arrives(
    spi_mcu_source, monkeypatch
):
    """A duty frame lost on the wire leaves the firmware on the old duty with
    no new measurement. read() sends the duty again before it gives up."""
    src = spi_mcu_source(settling_time_s=0.05)
    _fast_settle_timeout(monkeypatch)
    unsettled = _miso_frame(v_raw=0, i_raw=0, vout_raw=0, temp_raw=0, settled=0)
    src._spi.next_rx = unsettled
    src.write(0.42)
    # Unsettled until the resend, then settled.
    src._spi.responses = [unsettled] * 3
    real_xfer = src._spi.xfer2

    def xfer(tx):
        if tx[3] == 0x01 and len(src._spi.sent) > 1:
            src._spi.responses = [
                unsettled,
                _miso_frame(v_raw=17000, i_raw=260, vout_raw=0, temp_raw=0, settled=1),
            ]
        return real_xfer(tx)

    src._spi.xfer2 = xfer
    v, i = src.read()
    assert v == pytest.approx(17.0)
    assert sum(1 for tx in src._spi.sent if tx[3] == 0x01) == 2


def test_default_dynamic_config_properties(spi_mcu_source):
    src = spi_mcu_source()
    assert src.vin_range == "low"
    assert src.vout_range == "low"
    assert src.ron_mohm == 6
    assert src.max31865_enabled is False
    assert src.cutoff_i_max_ma == 1000
    assert src.cutoff_v_max_mv == 45000
    assert src.psu_enabled is False
    assert src.psu_open_loop is False
    assert src.psu_vout_target_mv == 5000
    assert src.psu_fixed_duty == 0.5


def _commands(src) -> list[list[int]]:
    """The frames sent, without the ones that only read the answer."""
    return [tx for tx in src._spi.sent if tx[3] != 0x02]


def test_set_divider_ranges(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import crc8

    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    src.set_divider_ranges("full", "mid")
    tx = _commands(src)[-1]
    assert tx[3] == 0xC1
    assert tx[0] == 0  # Full
    assert tx[1] == 1  # Mid
    assert tx[2] == crc8([0, 1, 0xC1])
    assert src.vin_range == "full"
    assert src.vout_range == "mid"

    # Numeric integers
    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    src.set_divider_ranges(2, 0)
    tx = _commands(src)[-1]
    assert tx[0] == 2
    assert tx[1] == 0

    with pytest.raises(ValueError, match="Invalid vin_range"):
        src.set_divider_ranges("unknown", "low")

    with pytest.raises(ValueError, match="Invalid vout_range"):
        src.set_divider_ranges("low", "unknown")


def test_set_ron(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import crc8

    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    src.set_ron(15)
    tx = _commands(src)[-1]
    assert tx[3] == 0xC8
    assert ((tx[0] << 8) | tx[1]) == 15
    assert tx[2] == crc8([tx[0], tx[1], 0xC8])
    assert src.ron_mohm == 15

    with pytest.raises(ValueError):
        src.set_ron(-1)
    with pytest.raises(ValueError):
        src.set_ron(70000)


def test_set_max31865(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import crc8

    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    src.set_max31865(True)
    tx = _commands(src)[-1]
    assert tx[3] == 0xC2
    assert tx[0] == 0
    assert tx[1] == 1
    assert tx[2] == crc8([0, 1, 0xC2])
    assert src.max31865_enabled is True

    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    src.set_max31865(False)
    tx = _commands(src)[-1]
    assert tx[1] == 0
    assert src.max31865_enabled is False


def test_set_cutoffs_and_reset(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import crc8

    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    src.set_cutoffs(i_max_ma=900, v_max_mv=35000)

    # Two frames sent: CMD_SET_CONFIG_CUTOFF_I and CMD_SET_CONFIG_CUTOFF_V
    tx_i = _commands(src)[-2]
    tx_v = _commands(src)[-1]

    assert tx_i[3] == 0xC3
    assert ((tx_i[0] << 8) | tx_i[1]) == 900
    assert tx_i[2] == crc8([tx_i[0], tx_i[1], 0xC3])
    assert src.cutoff_i_max_ma == 900

    assert tx_v[3] == 0xC4
    assert ((tx_v[0] << 8) | tx_v[1]) == 35000
    assert tx_v[2] == crc8([tx_v[0], tx_v[1], 0xC4])
    assert src.cutoff_v_max_mv == 35000

    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    src.reset_cutoff()
    tx_rst = _commands(src)[-1]
    assert tx_rst[3] == 0xC9
    assert tx_rst[0] == 0
    assert tx_rst[1] == 0
    assert tx_rst[2] == crc8([0, 0, 0xC9])

    with pytest.raises(ValueError):
        src.set_cutoffs(i_max_ma=-1)
    with pytest.raises(ValueError):
        src.set_cutoffs(v_max_mv=70000)
    # 0 used to turn the firmware check off; above the ceiling was unlimited.
    with pytest.raises(ValueError):
        src.set_cutoffs(i_max_ma=0)
    with pytest.raises(ValueError):
        src.set_cutoffs(i_max_ma=1001)
    with pytest.raises(ValueError):
        src.set_cutoffs(v_max_mv=45001)


def test_power_supply_mode(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import crc8

    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    src.set_power_supply_mode(
        enabled=True, open_loop=True, vout_target_mv=12000, fixed_duty=0.4, confirm=True
    )

    # 4 frames: target, fixed_duty, then the mode frame twice (the firmware
    # arms on the first and switches on the second)
    tx_mode = _commands(src)[-1]
    assert _commands(src)[-2] == tx_mode
    tx_duty = _commands(src)[-3]
    tx_target = _commands(src)[-4]

    assert tx_target[3] == 0xC6
    assert ((tx_target[0] << 8) | tx_target[1]) == 12000

    assert tx_duty[3] == 0xC7
    assert ((tx_duty[0] << 8) | tx_duty[1]) == round(0.4 * 65535)

    assert tx_mode[3] == 0xC5
    assert tx_mode[0] == 1  # enabled
    assert tx_mode[1] == 1  # open loop
    assert tx_mode[2] == crc8([1, 1, 0xC5])

    assert src.psu_enabled is True
    assert src.psu_open_loop is True
    assert src.psu_vout_target_mv == 12000
    assert src.psu_fixed_duty == 0.4


def test_power_supply_mode_needs_confirm(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    with pytest.raises(ValueError, match="confirm"):
        src.set_power_supply_mode(enabled=True)
    with pytest.raises(ValueError, match="confirm"):
        src.configure(psu_enabled=True)
    assert src._spi.sent == []
    assert src.psu_enabled is False


def test_leaving_power_supply_mode_needs_no_confirm_and_one_frame(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    src.set_power_supply_mode(enabled=False, vout_target_mv=None, fixed_duty=None)
    assert len(_commands(src)) == 1
    assert _commands(src)[0][3] == 0xC5
    assert _commands(src)[0][0] == 0


def test_configure_psu_target_alone_sends_no_mode_frame(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    src.configure(psu_vout_target_mv=12000)
    assert [tx[3] for tx in _commands(src)] == [0xC6]


def test_batch_configure(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    src.configure(
        vin_range="mid",
        ron_mohm=12,
        max31865=True,
        i_max_ma=900,
        psu_enabled=True,
        psu_confirm=True,
    )
    assert src.vin_range == "mid"
    assert src.ron_mohm == 12
    assert src.max31865_enabled is True
    assert src.cutoff_i_max_ma == 900
    assert src.psu_enabled is True


def test_bad_frames_is_a_running_total_that_never_resets(spi_mcu_source):
    src = spi_mcu_source()
    assert src.bad_frames == 0
    src._spi.responses = [[0xFF] * 12, [0xFF] * 12]
    src.write(0.0)
    src.write(0.0)
    src._spi.next_rx = _miso_frame(v_raw=5000, i_raw=250, vout_raw=3300, temp_raw=0)
    src.write(0.0)
    assert src.consecutive_bad_frames == 0
    assert src.bad_frames == 2
    with pytest.raises(AttributeError):
        src.bad_frames = 0


def test_settle_failures_is_a_read_only_counter(spi_mcu_source):
    src = spi_mcu_source()
    assert src.settle_failures == 0
    with pytest.raises(AttributeError):
        src.settle_failures = 1


class _ArmedPico(_FakeSpiDev):
    """A finished sweep is waiting. As in the firmware, the frame after a
    request carries the ack, and the frame after that is the bulk read."""

    def __init__(self, points: list[tuple[int, int]]) -> None:
        super().__init__()
        self.points = points
        self.state = "idle"

    def xfer2(self, tx: list[int]) -> list[int]:
        self.sent.append(list(tx))
        if self.state == "bulk":
            self.state = "idle"
            if len(tx) != _TEST_BULK_FRAME_LEN:  # wrong frame: result is gone
                self.points = []
                return _miso_frame(0, 0, 0, 0)
            return _bulk_frame(self.points)
        ack = 0
        if self.state == "ack":
            ack, self.state = 0x80 | len(self.points), "bulk"
        elif tx[3] == 0xB1 and self.points:
            self.state = "ack"
        return _miso_frame(0, 0, 0, 0, ack=ack)


def test_request_sweep_keeps_the_ack_from_other_threads(spi_mcu_source, monkeypatch):
    """A lamp frame from another thread, sent while the fetch sleeps, must
    not take the ack of the request."""
    src = spi_mcu_source()
    points = [(1000 * n, 100 * n) for n in range(5)]
    src._spi = _ArmedPico(points)

    def other_thread_sends(seconds: float) -> None:
        # Sleeps outside the lock are where another thread gets the bus.
        if not src._lock._is_owned():
            src._exchange(0, 0xD2)

    from mpp_sdk.io import spi_mcu

    monkeypatch.setattr(spi_mcu.time, "sleep", other_thread_sends)
    result = src.request_sweep(poll_attempts=3, poll_interval_s=0.05)
    assert result == [pytest.approx((v / 1000, i / 1000)) for v, i in points]


class _FakePico(_FakeSpiDev):
    """Answers a config command in the next exchange, as the firmware does.
    `lose` is how many config frames never arrive."""

    def __init__(self, lose: int = 0, refuse: bool = False) -> None:
        super().__init__()
        self.lose = lose
        self.refuse = refuse
        self._ack = 0

    def xfer2(self, tx: list[int]) -> list[int]:
        self.sent.append(list(tx))
        rx = _miso_frame(1000, 100, 0, 0, ack=self._ack, settled=0x03)
        cmd = tx[3]
        self._ack = 0
        if cmd >= 0xC1 and cmd <= 0xC9:
            if self.lose:
                self.lose -= 1
            else:
                # Like the firmware, never refuse "PSU off".
                refused = self.refuse and not (cmd == 0xC5 and tx[0] == 0)
                self._ack = 0x40 | (cmd & 0x0F) | (0x20 if refused else 0)
        return rx


class _PsuOnRepliesLost(_FakePico):
    """Takes "PSU on" but every reply is lost. "PSU off" is answered unless
    `off_lost` is set."""

    def __init__(self, off_lost: bool = False) -> None:
        super().__init__()
        self.off_lost = off_lost
        self.psu_on = False
        self._reply_lost = False

    def xfer2(self, tx: list[int]) -> list[int]:
        rx = super().xfer2(tx)
        lost, self._reply_lost = self._reply_lost, False
        if tx[3] == 0xC5:
            if tx[0]:
                self.psu_on = True
                self._reply_lost = True
            elif self.off_lost:
                self._reply_lost = True
            else:
                self.psu_on = False
        return _miso_frame(1000, 100, 0, 0, corrupt=True) if lost else rx


@pytest.mark.parametrize("off_lost", [False, True])
def test_unconfirmed_psu_on_sends_psu_off(spi_mcu_source, off_lost):
    from mpp_sdk.io.spi_mcu import ConfigNotApplied

    src = spi_mcu_source()
    src._spi = _PsuOnRepliesLost(off_lost)
    match = "PSU OFF NOT CONFIRMED" if off_lost else "sent OFF"
    with pytest.raises(ConfigNotApplied, match=match) as info:
        src.set_power_supply_mode(enabled=True, vout_target_mv=None, fixed_duty=None, confirm=True)
    assert info.value.psu_enabled is off_lost
    assert src.psu_enabled is off_lost
    assert any(tx[3] == 0xC5 and tx[0] == 0 for tx in src._spi.sent)


def test_psu_off_is_sent_before_a_lost_cutoff(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import ConfigNotApplied

    src = spi_mcu_source()
    src._spi = _FakePico(lose=99)
    with pytest.raises(ConfigNotApplied):
        src.configure(psu_enabled=False, i_max_ma=500)
    assert src._spi.sent[0][3] == 0xC5


def test_config_command_is_retried_until_acked(spi_mcu_source):
    src = spi_mcu_source()
    src._spi = _FakePico(lose=2)
    assert src.set_ron(15) is True
    assert [tx[3] for tx in src._spi.sent].count(0xC8) == 3
    assert src.ron_mohm == 15


def test_lost_config_command_raises_and_keeps_the_old_value(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import ConfigNotApplied

    src = spi_mcu_source()
    src._spi = _FakePico(lose=99)
    with pytest.raises(ConfigNotApplied, match="did not acknowledge"):
        src.set_ron(15)
    assert src.ron_mohm == 6


def test_config_command_on_a_dead_link_raises(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import ConfigNotApplied

    src = spi_mcu_source()
    with pytest.raises(ConfigNotApplied, match="no valid reply"):
        src.reset_cutoff()


def test_config_command_old_firmware_is_unconfirmed(spi_mcu_source):
    src = spi_mcu_source()
    src._spi.next_rx = _miso_frame(1000, 100, 0, 0)
    assert src.set_ron(15) is False


def test_refused_psu_mode_raises(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import ConfigNotApplied

    src = spi_mcu_source()
    src._spi = _FakePico(refuse=True)
    with pytest.raises(ConfigNotApplied, match="refused"):
        src.set_power_supply_mode(enabled=True, vout_target_mv=None, fixed_duty=None, confirm=True)
    assert src.psu_enabled is False


def test_lost_psu_off_is_loud(spi_mcu_source, caplog):
    from mpp_sdk.io.spi_mcu import ConfigNotApplied

    src = spi_mcu_source()
    src._spi = _FakePico(lose=99)
    with pytest.raises(ConfigNotApplied, match="PSU OFF NOT CONFIRMED"):
        src.configure(psu_enabled=False, psu_vout_target_mv=9000)
    # The off goes first, so a lost target frame cannot hold it back.
    assert {tx[3] for tx in src._spi.sent} == {0xC5, 0x02}
    assert "PSU OFF NOT CONFIRMED" in caplog.text


@pytest.mark.parametrize(
    ("settled", "count", "partial"),
    [(0x03, 40, False), (0x07, 39, True), (0x01, 39, True), (0x07, 40, True)],
)
def test_request_sweep_reports_a_partial_sweep(spi_mcu_source, settled, count, partial):
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(0, 0, 0, 0, ack=0x80 | count, settled=settled),
        _bulk_frame([(1000 * i, 100) for i in range(count)]),
    ]
    points = src.request_sweep()
    assert len(points) == count
    assert points.partial is partial


def test_status_and_ack_bits_match_the_firmware(spi_mcu_source):
    from mpp_sdk.io import spi_mcu

    rs = (Path(__file__).parents[1] / "firmware/pipico_board/src/spi_slave_pio.rs").read_text()
    for name in (
        "STATUS_SETTLED",
        "STATUS_CONFIG_ACK",
        "STATUS_SWEEP_ABORTED",
        "STATUS_STATE_VALID",
        "STATUS_GATE_OFF",
        "STATUS_RELAY_RELEASED",
        "CONFIG_ACK",
        "CONFIG_ACK_REFUSED",
    ):
        value = re.search(rf"const {name}: u8 = (0x[0-9A-Fa-f]+);", rs).group(1)
        assert int(value, 16) == getattr(spi_mcu, f"_{name}")


@pytest.mark.parametrize(
    ("status", "corrupt", "expected"),
    [
        (0x3B, False, (True, True)),
        (0x2B, False, (False, True)),
        (0x1B, False, (True, False)),
        # Old firmware sends no validity marker.
        (0x33, False, None),
        (0x3B, True, None),
    ],
)
def test_output_state_needs_the_validity_marker(spi_mcu_source, status, corrupt, expected):
    src = spi_mcu_source()
    frame = _miso_frame(0, 0, 0, 0, settled=status, corrupt=corrupt)
    sent = []
    src._spi.xfer2 = lambda tx: sent.append(list(tx)) or list(frame)

    state = src.output_state()

    # Two reads and no duty command.
    assert [tx[3] for tx in sent] == [0x02, 0x02]  # read measurement
    assert (state and (state.gate_off, state.relay_released)) == expected
    assert src.gate_off is bool(expected and expected[0])


def test_poll_sweep_progress_rejects_telemetry_when_the_request_was_lost(spi_mcu_source):
    """If the Pico drops the stream-poll frame, the second reply is telemetry.
    A voltage below 10 V gives it a plausible point index."""
    src = spi_mcu_source()
    src._spi.responses = [
        _miso_frame(v_raw=4000, i_raw=150, vout_raw=0, temp_raw=0),
        _miso_frame(v_raw=4000, i_raw=150, vout_raw=0, temp_raw=0, settled=0x03),
    ]

    assert src.poll_sweep_progress() is None


def _tracker_frame(seq: int, duty: int, v_mv: int, i_ma: int, flags: int) -> list[int]:
    from mpp_sdk.io.spi_mcu import crc8

    data = [0xE2, seq]
    for value in (duty, v_mv, i_ma):
        data += [value >> 8, value & 0xFF]
    return [*data, crc8([*data, flags, 0]), flags, 0, 0]


@pytest.mark.parametrize(
    ("flags", "searching", "stop_reason"),
    [(0b11, True, None), (0b01, False, None), (2 << 2, False, "link lost")],
)
def test_tracker_status_decodes_the_pico_reply(spi_mcu_source, flags, searching, stop_reason):
    source = spi_mcu_source()
    source._spi.responses = [[0] * 12, _tracker_frame(7, 32768, 18_600, 540, flags)]

    status = source.tracker_status()

    assert (status.seq, status.voltage, status.current) == (7, 18.6, 0.54)
    assert status.duty == pytest.approx(0.5, abs=1e-4)
    assert (status.searching, status.stop_reason) == (searching, stop_reason)
    # A duty frame (cmd 0 or 1) would stop the tracker on the Pico.
    assert [tx[3] for tx in source._spi.sent] == [0xE2, 0x02]


def test_tracker_status_rejects_a_telemetry_frame(spi_mcu_source):
    source = spi_mcu_source()
    source._spi.responses = [[0] * 12, _miso_frame(0xE207, 540, 0, 0)]

    assert source.tracker_status() is None


@pytest.mark.parametrize("ack", [0x4A, 0x6A])
def test_start_tracker_needs_the_ack(spi_mcu_source, ack):
    from mpp_sdk.io.spi_mcu import ConfigNotApplied

    source = spi_mcu_source()
    source._spi.responses = [[0] * 12, _miso_frame(0, 0, 0, 0, ack=ack, settled=3)]

    if ack & 0x20:
        with pytest.raises(ConfigNotApplied):
            source.start_tracker(0.5)
    else:
        source.start_tracker(0.5)
    assert source._spi.sent[0][:2] == [500 >> 8, 500 & 0xFF]
    assert source._spi.sent[0][3] == 0xCA


def test_start_tracker_asks_for_v2_with_the_top_bit(spi_mcu_source):
    source = spi_mcu_source()
    source._spi.responses = [[0] * 12, _miso_frame(0, 0, 0, 0, ack=0x4A, settled=3)]

    source.start_tracker(0.5, v2=True)

    value = 0x8000 | 500
    assert source._spi.sent[0][:2] == [value >> 8, value & 0xFF]


@pytest.mark.parametrize(
    ("rest", "amps"),
    [
        (12 | 0x80, 0.25012),
        (13, 0.25013),
        (0x80, 0.25),
        (0x00, 0.25),  # older firmware
        (12, 0.25),  # wrong parity
        (101 | 0x80, 0.25),  # not a fraction of 1 mA
    ],
)
def test_read_adds_the_current_below_one_milliamp(spi_mcu_source, rest, amps):
    src = spi_mcu_source()
    frame = _miso_frame(v_raw=5000, i_raw=250, vout_raw=3300, temp_raw=0)
    frame[11] = rest
    src._spi.next_rx = frame
    src.write(0.5)

    assert src.read()[1] == pytest.approx(amps, abs=1e-9)


def _hold_frame(src, *, status=1, corrupt=False, v_raw=12_000):
    """Make every next exchange answer with this one frame."""
    src._spi.next_rx = _miso_frame(v_raw, 500, 0, 0, settled=status, corrupt=corrupt)


def test_crc8_matches_the_known_vector(spi_mcu_source):
    from mpp_sdk.io.spi_crc import crc8

    # Poly 0x07, init 0xFF, as in the firmware. A fake frame built with crc8
    # itself cannot see a changed polynomial.
    assert crc8(b"123456789") == 0xFB


def test_a_flipped_status_byte_fails_the_checksum(spi_mcu_source):
    src = spi_mcu_source()
    _hold_frame(src, status=0, v_raw=1_000)
    src.write(0.5)
    frame = _miso_frame(2_000, 500, 0, 0, settled=0)
    frame[10] = 1
    src._spi.next_rx = frame
    src.write(0.5)
    assert src.read()[0] == pytest.approx(1.0)


def test_an_older_settled_frame_does_not_settle_the_new_duty(spi_mcu_source):
    src = spi_mcu_source(settling_time_s=0.03)
    _hold_frame(src)
    src.write(0.5)
    src.release_relay()  # a settled frame that belongs to no duty step
    _hold_frame(src, corrupt=True)
    voltage, current = src.read()
    assert math.isnan(voltage) and math.isnan(current)


def test_soft_stop_commands_zero_duty(spi_mcu_source):
    src = spi_mcu_source()
    src.write(0.6)
    src.soft_stop()
    assert src.duty == 0.0
    assert src._spi.sent[-1][:2] == [0, 0]


def test_output_state_confirms_nothing_on_a_corrupt_reply(spi_mcu_source):
    src = spi_mcu_source()
    off = 0x08 | 0x10 | 0x20  # state valid, gate off, relay released
    _hold_frame(src, status=off)
    assert src.output_state().gate_off
    _hold_frame(src, status=off, corrupt=True)
    assert src.output_state() is None


@pytest.mark.parametrize(
    "call",
    [
        lambda src: src.set_cutoffs(i_max_ma=None, v_max_mv=0),
        lambda src: src.set_cutoffs(i_max_ma=0, v_max_mv=None),
        lambda src: src.set_psu_target(25_001),
        lambda src: src.start_tracker(1.5),
        lambda src: src.start_tracker(float("nan")),
    ],
)
def test_out_of_range_limits_send_nothing(spi_mcu_source, call):
    src = spi_mcu_source()
    with pytest.raises(ValueError):
        call(src)
    assert src._spi.sent == []


@pytest.mark.parametrize("duty", [float("nan"), float("inf")])
def test_a_non_finite_psu_duty_is_sent_as_zero(spi_mcu_source, duty):
    src = spi_mcu_source()
    _hold_frame(src)
    src.set_psu_fixed_duty(duty)
    assert [tx[:2] for tx in src._spi.sent if tx[3] == 0xC7] == [[0, 0]]


def test_start_tracker_raises_when_the_firmware_cannot_confirm_it(spi_mcu_source):
    from mpp_sdk.io.spi_mcu import ConfigNotApplied

    src = spi_mcu_source()
    _hold_frame(src)  # old firmware: no config acknowledge bit
    with pytest.raises(ConfigNotApplied):
        src.start_tracker(0.5)
