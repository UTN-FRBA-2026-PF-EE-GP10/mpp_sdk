"""Lamp dimmer control for the server: a source holder, a status cache and commands.

Why the lamp does not go through the poll thread: a live run holds that thread
for up to 10 minutes, and OFF must act within about a second. The lamp methods
of ``SpiMcuSource`` are lock-protected (one RLock around every SPI exchange, and
the dimmer keepalive thread already uses them from its own thread), so request
threads call them directly on the source the poll thread published here.

Worst case for a lamp command: the lock is held for one SPI exchange at a time
(a few milliseconds; the longest is the bulk read of a sweep result, with a 2 ms
pause), so a command waits for that. An ON then also confirms the link and can
take up to about 1.5 s more. OFF sends at once, then waits for the dimmer status
to confirm it: usually under 1 s, at most about 4 s. No lock is held while it waits.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

from mpp_sdk.io.dimmer import (
    LAMP_MAX_POWER,
    MAX_LAMP_WINDOW_S,
    OFF_UNCONFIRMED_ERROR,
    VERSION_MISMATCH_ERROR,
    DimmerRefused,
    DimmerStatus,
    lamp_power_fraction,
)

_log = logging.getLogger(__name__)

REFRESH_S = 1.0
# A status older than this is not shown: the page must never see the last "on".
STALE_S = 3.0
_OFF_ATTEMPTS = 3
_CONFIRM_S = 1.5
_CONFIRM_POLL_S = 0.25
# The Pico's cached status can be this old.
_ON_SETTLE_S = 1.5
# How long a measurement waits for the dimmer to fire. It refuses ON for a moment
# while its update radio stops.
LIT_WAIT_S = 5.0
NOT_FIRING = "the dimmer did not fire the lamp: check the lamp and the dimmer, then try again"
PICO_RESTARTED = "the Pico restarted by itself: check the board, then press Off"


class LampError(Exception):
    """A lamp command that failed. ``status_code`` is the HTTP code to return."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


# The cap is rounded from the angle limit: 30 degrees gives 0.971166.
_CAP_TOLERANCE = 5e-5


def checked_power(power: float | None, alpha_deg: float | None, max_power: float) -> float:
    """The power a request asks for, or LampError 422 above the server cap.

    An angle is capped through the power it gives, so --lamp-max-power binds both.
    """
    value = power if power is not None else lamp_power_fraction(alpha_deg)
    if value > max_power + _CAP_TOLERANCE:
        raise LampError(422, f"lamp power {value:.3f} is above the server cap {max_power:g}")
    return value


class _LampHolder:
    """Thread-safe slot for the source the lamp methods are called on.

    The poll thread sets it once the source exists and clears it before the
    source closes.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._source: Any = None

    def set(self, source: Any) -> None:
        with self._lock:
            self._source = source

    def clear(self) -> None:
        with self._lock:
            self._source = None

    def get(self) -> Any:
        with self._lock:
            return self._source


class _LampController:
    def __init__(
        self,
        holder: _LampHolder | None = None,
        *,
        max_power: float = LAMP_MAX_POWER,
        refresh_s: float = REFRESH_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.holder = holder if holder is not None else _LampHolder()
        self.max_power = max_power
        self._refresh_s = refresh_s
        self._clock = clock
        self._lock = threading.Lock()
        self._snapshot: dict | None = None
        self._captured_at = 0.0
        # Sequence numbers: a status read takes one before it reads, and a result
        # older than the stored one is dropped (a refresh that started before an
        # OFF must not overwrite the OFF's status).
        self._seq = 0
        self._dark_reads = 0
        self._stored_seq = 0
        # Ordering of commands. `_gen_lock` guards the counters and is never held
        # across I/O. `_cmd_lock` serialises sends to the source, separate from the
        # source's own SPI lock. OFF bumps `_off_gen`, so an ON that arrived before
        # it cannot light the lamp after it.
        self._gen_lock = threading.Lock()
        self.operator_offs = 0  # OFF presses, not the server's own OFFs
        self._guard = threading.local()
        self._cmd_lock = threading.Lock()
        self._off_gen = 0
        # Bumped only when the dimmer accepted an ON. A refused or failed ON never takes
        # over the lamp, so a failing ON cannot switch off a newer one that took over.
        self._took_gen = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # Dark-lamp detection, see `watch`.
        self._watching = False
        self._want_off = False
        self._on_at = 0.0
        self._mains_seen = False
        # An OFF that failed or was not confirmed. Shown until a status shows the lamp
        # dark, or a new ON.
        self._off_unknown = False

    # -- status ----------------------------------------------------------------

    def _unavailable(self, error: str, *, available: bool, restarted: bool = False) -> dict:
        return {
            "available": available,
            "state": "unavailable",
            "power": None,
            "alpha_deg": None,
            "applied_alpha_deg": None,
            "window_left_s": None,
            "max_on_s": MAX_LAMP_WINDOW_S,
            "budget_s": None,
            "tripped": None,
            "mains": None,
            "locked": None,
            "timed_out": None,
            "link_ok": False,
            "pico_restarted": restarted,
            "max_power": self.max_power,
            "error": error,
        }

    def _note(self, status: DimmerStatus) -> None:
        """Count a decoded read that shows the lamp dark when it should be on."""
        with self._lock:
            dark = not status.link_ok
            if not dark:
                powered = status.mains and status.locked
                # Right after an ON the Pico still reports the status from before it.
                settled = self._clock() - self._on_at >= _ON_SETTLE_S
                if self._watching and settled and not self._want_off:
                    dark = (
                        status.tripped
                        or status.set_alpha_deg >= 180.0
                        or status.timed_out
                        # The dimmer can refuse an ON and keep the output off.
                        or status.applied_alpha_deg is None
                        or (self._mains_seen and not powered)
                    )
                self._mains_seen = self._mains_seen or powered
            if dark:
                self._dark_reads += 1
                if self._watching:
                    # The session only says "dark or link failed": keep which one it was.
                    _log.warning("lamp counted dark during a measurement: %s", status)

    def lit(self) -> bool:
        """Read the status now: True when the dimmer is really firing."""
        self.refresh_once()
        return self.snapshot()["applied_alpha_deg"] is not None

    def watch(self) -> None:
        """A measurement starts: from now on a dimmer that does not fire counts as dark.
        Until then only a lost link counts. `off` ends the watch."""
        with self._lock:
            self._watching = True

    def unwatch(self) -> None:
        with self._lock:
            self._watching = False

    def _set_off_unknown(self, value: bool) -> None:
        with self._lock:
            self._off_unknown = value

    def _build(self, source: Any, status: DimmerStatus | None) -> dict:
        if (
            status is not None
            and status.link_ok
            and status.set_alpha_deg >= 180.0
            and status.applied_alpha_deg is None
        ):
            self._set_off_unknown(False)
        if status is None:
            return self._unavailable("dimmer status unreadable", available=True)
        self._note(status)
        if status.version_mismatch:
            return self._unavailable(
                VERSION_MISMATCH_ERROR, available=True, restarted=status.restarted
            )
        if not status.link_ok:
            error = PICO_RESTARTED if status.restarted else "dimmer link not confirmed"
            return self._unavailable(error, available=True, restarted=status.restarted)
        window_left = source.dimmer_window_left_s()
        if status.tripped:
            state = "tripped"
        elif window_left is not None:
            state = "on"
        else:
            state = "off"
        on = state == "on"
        return {
            "available": True,
            "state": state,
            "power": lamp_power_fraction(status.set_alpha_deg) if on else None,
            "alpha_deg": status.set_alpha_deg if on else None,
            "applied_alpha_deg": status.applied_alpha_deg,
            "window_left_s": window_left,
            "max_on_s": MAX_LAMP_WINDOW_S,
            "budget_s": status.budget_s,
            "tripped": status.tripped,
            "mains": status.mains,
            "locked": status.locked,
            "timed_out": status.timed_out,
            "link_ok": True,
            "pico_restarted": status.restarted,
            "max_power": self.max_power,
            "error": None,
        }

    def _next_seq(self) -> int:
        with self._lock:
            self._seq += 1
            return self._seq

    def _store(self, snapshot: dict, seq: int | None = None) -> None:
        if seq is None:
            seq = self._next_seq()
        with self._lock:
            if seq < self._stored_seq:
                return
            self._stored_seq = seq
            self._snapshot = snapshot
            self._captured_at = self._clock()

    def snapshot(self) -> dict:
        """The cached status. Never touches SPI."""
        with self._lock:
            snap = self._snapshot
            age = self._clock() - self._captured_at
            off_unknown = self._off_unknown
        # Kept when another error replaces the status: a runner must not miss it.
        restarted = snap is not None and snap["pico_restarted"]
        if off_unknown:
            return self._unavailable(OFF_UNCONFIRMED_ERROR, available=True, restarted=restarted)
        if snap is None:
            if self.holder.get() is None:
                return self._unavailable("no board configured", available=False)
            return self._unavailable("no dimmer status yet", available=True)
        if age > STALE_S:
            return self._unavailable(
                f"dimmer status is stale ({age:.1f} s old)",
                available=snap["available"],
                restarted=restarted,
            )
        out = dict(snap)
        if out["window_left_s"] is not None:
            out["window_left_s"] = max(0.0, out["window_left_s"] - age)
        return out

    def refresh_once(self) -> None:
        """Read the status from the source and cache it. Runs in the refresh thread."""
        source = self.holder.get()
        if source is None:
            self._store(self._unavailable("no board configured", available=False))
            return
        seq = self._next_seq()
        try:
            snapshot = self._build(source, source.dimmer_status())
        except Exception as exc:
            _log.warning("dimmer status read failed: %s", exc)
            snapshot = self._unavailable(f"dimmer status read failed: {exc}", available=True)
        self._store(snapshot, seq)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="lamp-status", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=5.0)

    def _loop(self) -> None:
        while True:
            try:
                self.refresh_once()
            except Exception:
                _log.exception("lamp status refresh failed")
            if self._stop.wait(self._refresh_s):
                return

    # -- commands (called from request threads) -----------------------------------

    def _off_with_retry(self, source: Any) -> Exception | None:
        error: Exception | None = None
        for _ in range(_OFF_ATTEMPTS):
            try:
                source.dimmer_off()
                return None
            except Exception as exc:
                error = exc
                _log.exception("dimmer OFF failed")
        return error

    def _confirm_off(self, source: Any) -> bool:
        try:
            return source.confirm_dimmer_off()
        except Exception:
            _log.exception("dimmer OFF confirmation failed")
            return False

    def dark_reads(self) -> int:
        """How many decoded status reads showed the lamp dark, or no link to it.
        A failed read is not counted."""
        with self._lock:
            return self._dark_reads

    def generations(self) -> tuple[int, int]:
        """`(off_gen, took_gen)`. A lamp-assisted step compares it with the value it
        saw after its own ON: any change means an operator OFF, or an operator ON the
        dimmer accepted, came since. A refused or failed ON changes nothing."""
        with self._gen_lock:
            return self._off_gen, self._took_gen

    @contextlib.contextmanager
    def only_without_operator_off(self, seen: int) -> Iterator[None]:
        """Refuse ONs from this thread once OFF was pressed more than `seen` times."""
        self._guard.offs = seen
        try:
            yield
        finally:
            del self._guard.offs

    def operator_off(self) -> dict:
        """OFF asked for by the operator, so an automated retry must not relight."""
        with self._gen_lock:
            self.operator_offs += 1
        return self.off()

    def off(self, *, only_if_on_gen: int | None = None) -> dict | None:
        """Switch the lamp off and return the status. Never raises: OFF is the safe command.

        With `only_if_on_gen`, the OFF is skipped (and None returned) when an ON newer
        than that one came in, so a lamp-assisted step never ends an operator's newer
        window. The check and the generation bump share one lock section.
        """
        source = self.holder.get()
        if source is None:
            snap = self._unavailable("no board configured", available=False)
            self._store(snap)
            return snap
        with self._gen_lock:
            if only_if_on_gen is not None and self._took_gen != only_if_on_gen:
                return None
            self._off_gen += 1
        self.unwatch()
        with self._cmd_lock:
            error = self._off_with_retry(source)
            seq = self._next_seq()
            with self._gen_lock:
                took_gen = self._took_gen
        if error is not None:
            self._set_off_unknown(True)
            snap = self._unavailable(
                f"OFF failed, lamp state unknown - unplug the lamp: {error}", available=True
            )
            self._store(snap, seq)
            return snap
        # Outside the command lock: a new ON or OFF must not wait for this.
        confirmed = self._confirm_off(source)
        superseded = self._lit_since(took_gen)
        if not confirmed and not superseded:
            return self._report_off_unknown(seq)
        if not superseded:
            self._set_off_unknown(False)
        # A newer sequence number than the refreshes that ran during the wait.
        seq = self._next_seq()
        try:
            snap = self._build(source, source.dimmer_status())
        except Exception as exc:
            snap = self._unavailable(f"dimmer status read failed: {exc}", available=True)
        self._store(snap, seq)
        return snap

    def _lit_since(self, took_gen: int) -> bool:
        """True if an ON for a lit lamp took over after `took_gen`.

        A refused or failed ON does not count: it must not hide an unconfirmed OFF.
        """
        with self._gen_lock:
            took = self._took_gen != took_gen
        with self._lock:
            return took and not self._want_off

    def _report_off_unknown(self, seq: int) -> dict:
        _log.error(OFF_UNCONFIRMED_ERROR)
        self._set_off_unknown(True)
        snap = self._unavailable(OFF_UNCONFIRMED_ERROR, available=True)
        self._store(snap, seq)
        return snap

    def _off_if_current(self, source: Any, off_gen: int, took_gen: int) -> str:
        """Failure path of an ON: switch off, unless an OFF or a newer ON took over.

        Returns what to tell the operator about the lamp.
        """
        switched_off = "lamp switched off"
        with self._cmd_lock:
            with self._gen_lock:
                current = self._off_gen == off_gen and self._took_gen == took_gen
            if not current:
                return switched_off
            error = self._off_with_retry(source)
            seq = self._next_seq()
        if (error is None and self._confirm_off(source)) or self._lit_since(took_gen):
            return switched_off
        self._report_off_unknown(seq)
        return OFF_UNCONFIRMED_ERROR

    def on(self, *, power: float | None, alpha_deg: float | None, max_on_s: float) -> dict:
        """Open a lamp window and return the confirmed status, or raise LampError."""
        return self.on_tracked(power=power, alpha_deg=alpha_deg, max_on_s=max_on_s)[0]

    def on_tracked(
        self,
        *,
        power: float | None,
        alpha_deg: float | None,
        max_on_s: float,
        expect: tuple[int, int] | None = None,
    ) -> tuple[dict, tuple[int, int]]:
        """Like `on`, also returning the `generations()` pair right after this ON.

        With `expect` (the pair of the runner's last ON), the ON is refused with a 409
        when the pair changed. The check runs under the command lock, so an OFF cannot
        land between the check and the send."""
        with self._gen_lock:
            off_gen, prior_took = self._off_gen, self._took_gen
        source = self.holder.get()
        if source is None:
            raise LampError(503, "no board configured: the lamp is not available")
        cancelled = LampError(409, "cancelled by Off")
        try:
            with self._cmd_lock:
                # Re-checked under the command lock: an OFF that arrived while this
                # request was on its way has already sent its OFF frame, and this
                # ON must not follow it.
                with self._gen_lock:
                    if self._off_gen != off_gen:
                        raise cancelled
                    if expect is not None and (self._off_gen, self._took_gen) != expect:
                        raise LampError(409, "the lamp was switched off by hand")
                    if getattr(self._guard, "offs", self.operator_offs) != self.operator_offs:
                        raise LampError(409, "the operator switched the lamp off")
                    prior_took = self._took_gen
                want_off = power == 0 if power is not None else alpha_deg >= 180.0
                with self._lock:
                    self._want_off = want_off
                    self._on_at = self._clock()
                    if not self._watching:
                        self._mains_seen = False
                if power is not None:
                    source.set_dimmer_power(power, max_on_s=max_on_s)
                else:
                    source.set_dimmer_alpha(alpha_deg, max_on_s=max_on_s)
                with self._gen_lock:
                    self._took_gen += 1
                    took_gen = self._took_gen
                # Only now: a failed or refused ON leaves the "unplug" alarm up.
                if not want_off:
                    self._set_off_unknown(False)
        except LampError:
            raise
        except DimmerRefused as exc:
            raise LampError(409, str(exc)) from exc
        except Exception as exc:
            _log.exception("lamp command failed")
            outcome = self._off_if_current(source, off_gen, prior_took)
            raise LampError(503, f"lamp command failed: {exc}, {outcome}") from exc
        # Fail closed: the lamp stays on only if the dimmer link is confirmed.
        # The poll runs outside the command lock, so an OFF is never held up by it.
        seq = self._next_seq()
        status = self._confirm(source)
        if status is None:
            outcome = self._off_if_current(source, off_gen, took_gen)
            raise LampError(503, f"dimmer link not confirmed, {outcome}")
        if status.version_mismatch:
            outcome = self._off_if_current(source, off_gen, took_gen)
            raise LampError(503, f"{VERSION_MISMATCH_ERROR}, {outcome}")
        with self._gen_lock:
            if self._off_gen != off_gen:
                raise cancelled
        # This ON's own generations, not the current ones: a newer ON must show as a change.
        generations = (off_gen, took_gen)
        snap = self._build(source, status)
        self._store(snap, seq)
        if status.tripped:
            # The status read already sent the acknowledgment OFF.
            raise LampError(
                409,
                f"dimmer exposure limiter tripped: wait {status.budget_s} s, "
                "then press Off to re-arm",
            )
        return snap, generations

    def _confirm(self, source: Any) -> DimmerStatus | None:
        end = time.monotonic() + _CONFIRM_S
        while True:
            try:
                status = source.dimmer_status()
            except RuntimeError, OSError:
                status = None
            if status is not None and (status.link_ok or status.version_mismatch):
                return status
            if time.monotonic() >= end:
                return None
            time.sleep(_CONFIRM_POLL_S)

    def shutdown_off(self) -> None:
        """Stop the refresh thread and switch the lamp off (server shutdown)."""
        self.stop()
        source = self.holder.get()
        if source is not None:
            with self._gen_lock:
                self._off_gen += 1
            with self._cmd_lock:
                error = self._off_with_retry(source)
            if error is not None:
                _log.error("lamp OFF at shutdown failed: %s", error)
            # Only if this server lit the lamp: without a dimmer the wait tells nothing.
            elif self._took_gen and not self._confirm_off(source):
                _log.error(OFF_UNCONFIRMED_ERROR)
