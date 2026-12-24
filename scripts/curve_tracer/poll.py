"""The poll thread: the thread that does the sweeps, runs and Pico configuration.

The lamp methods of `SpiMcuSource` are the exception: the lamp routes call them
from request threads, so OFF still works while a run holds this thread. They are
lock-protected like every SPI exchange. This thread publishes the source to them
through `_LampHolder` and withdraws it before the source closes.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import TYPE_CHECKING

from mpp_sdk.io.sweep_source import trim_impossible_tail
from scripts.curve_tracer.cache import _CONFIG_DEFAULTS, _ConfigCache, _SweepCache
from scripts.curve_tracer.lamp import _LampHolder
from scripts.curve_tracer.live_run import _LiveRunCache, _RunRequest
from scripts.curve_tracer.run_exec import _run_live

if TYPE_CHECKING:
    from mpp_sdk.io.spi_mcu import SpiMcuSource
    from mpp_sdk.io.sweep_source import SweepSource


# Consecutive failed frames before the link is reported down. At the
# default poll period this is well under a second, fast enough to notice
# a cable pulled mid-session, while still riding out the odd corrupt
# frame that a busy link produces.
_BAD_FRAMES_LINK_DOWN = 8

_log = logging.getLogger(__name__)

# The firmware puts a sweep back when its bulk frame times out (500 ms,
# BULK_FRAME_TIMEOUT), so a new read must wait longer than that.
_BULK_RETRY_DELAY_S = 0.6
_BULK_RETRIES = 2


def _fetch_with_retry(fetch, src):
    """`fetch(src)`, reading a finished sweep again after a failed bulk read.

    Raises the first error when the sweep cannot be recovered: the read keeps
    failing, or the firmware no longer holds it.
    """
    try:
        return fetch(src)
    except RuntimeError as exc:
        first = exc
    _log.warning("sweep read failed, retrying: %s", first)
    for _ in range(_BULK_RETRIES):
        time.sleep(_BULK_RETRY_DELAY_S)
        try:
            result = fetch(src)
        except RuntimeError as exc:
            _log.warning("sweep read retry failed: %s", exc)
            # The link is down, not one bad read: the caller must see it.
            if getattr(src, "consecutive_bad_frames", 0) >= _BAD_FRAMES_LINK_DOWN:
                raise
            continue
        if result is None:
            break
        _log.warning("sweep recovered after a failed read")
        return result
    raise first


# The firmware boots with both dividers at Low and every other setting at
# its default (checked against `_CONFIG_DEFAULTS`). The ranges describe the
# jumpers, so they are sent again. The rest is never pushed back: raising
# limits or enabling the PSU after a brownout needs the operator.
_RANGE_KEYS = ("vin_range", "vout_range")
_RESTART_NOTICE = "The board restarted. Cutoffs and power supply mode are back to their defaults."


class _BoardSync:
    """Keeps the Pico ranges and the config cache true after a link loss.

    The status frames carry no boot counter, so a restart shows only as a
    link that went down and came back. A restart faster than the poll
    period is not detected."""

    def __init__(self, config_cache: _ConfigCache | None) -> None:
        self._cfg = config_cache
        self._first = True
        self._pending = True
        self._failed_logged = False

    def observe(self, src: object, link_ok: bool) -> None:
        """Call once per poll with the link state. Never raises."""
        if self._cfg is None:
            return
        if not link_ok:
            if not self._pending:
                _log.warning("Pico link lost")
            self._pending = True
            return
        if not self._pending:
            return
        try:
            self._resync(src)
        except Exception as exc:  # noqa: BLE001 - the poll loop must not die
            self._fail(str(exc))

    def _fail(self, why: str) -> None:
        self._cfg.update({}, error=f"ADC range not re-sent yet: {why}")
        if not self._failed_logged:
            _log.warning("Pico range re-send failed, will retry: %s", why)
            self._failed_logged = True

    def _resync(self, src: object) -> None:
        cfg = self._cfg
        if not self._first:
            cfg.reset_to_boot_defaults(keep=_RANGE_KEYS)
        ranges = {k: cfg.get(k) for k in _RANGE_KEYS}
        at_boot_value = all(v == _CONFIG_DEFAULTS[k] for k, v in ranges.items())
        if not (self._first and at_boot_value):
            configure = getattr(src, "configure", None)
            if configure is not None:
                configure(**ranges)
        notice = None if self._first else _RESTART_NOTICE
        cfg.update({}, error=notice)
        if not self._first or not at_boot_value:
            _log.info("Pico link up: ranges %s re-sent, other settings at defaults", ranges)
        self._first = False
        self._pending = False
        self._failed_logged = False


# Keys that go to the board in one configure() call. Each group is cached on
# its own, so the cache stays true when a later one fails.
_CONFIG_GROUPS = (
    ("vin_range", "vout_range"),
    ("ron_mohm",),
    ("max31865",),
    ("i_max_ma",),
    ("v_max_mv",),
    ("psu_vout_target_mv",),
    ("psu_fixed_duty",),
    ("psu_enabled", "psu_open_loop"),
)


def _apply_pico_config(
    src: object,
    cache: _SweepCache,
    config_cache: _ConfigCache | None,
    payload: dict,
    request_id: int | None = None,
) -> None:
    """Send one queued Pico configuration to the board. The config cache
    changes only after the board took it, so GET /api/pico-config never
    shows a value the board does not have."""
    errors: list[str] = []
    confirmed = True
    turning_off = payload.get("psu_enabled") is False
    groups = sorted(_CONFIG_GROUPS, key=lambda g: not (turning_off and "psu_enabled" in g))

    psu_after_failure: bool | None = None

    def send(call, **kwargs) -> bool:
        nonlocal confirmed, psu_after_failure
        try:
            # None means a source with nothing to confirm (demo).
            confirmed = (call(**kwargs) is not False) and confirmed
        except (RuntimeError, ValueError, OSError) as exc:
            errors.append(str(exc))
            psu_after_failure = getattr(exc, "psu_enabled", psu_after_failure)
            return False
        return True

    reset_fn = getattr(src, "reset_cutoff", None)
    if payload.get("reset_cutoff") and reset_fn is not None:
        send(reset_fn)
    cfg_fn = getattr(src, "configure", None)
    for group in groups:
        values = {k: payload[k] for k in group if payload.get(k) is not None}
        if not values:
            continue
        kwargs = dict(values)
        if "psu_enabled" in group:
            # Never switch the PSU on after a failed setting: its target may
            # be the wrong one.
            if errors and payload.get("psu_enabled"):
                errors.append("PowerSupply mode not sent because a setting failed")
                continue
            kwargs["psu_confirm"] = bool(payload.get("psu_confirm"))
        applied = cfg_fn is None or send(cfg_fn, **kwargs)
        if applied and config_cache is not None:
            config_cache.update(values)
        if config_cache is None or "psu_enabled" not in group:
            continue
        if applied:
            if "psu_enabled" in values:
                config_cache.set_psu_alert(None)
            continue
        if psu_after_failure is not None:
            config_cache.update({"psu_enabled": psu_after_failure})
        if psu_after_failure or values.get("psu_enabled") is False:
            config_cache.set_psu_alert(errors[-1])
        elif psu_after_failure is False:
            config_cache.set_psu_alert(None)

    error = "; ".join(errors) or None
    if config_cache is not None:
        config_cache.record_result(request_id, confirmed, error)
    cache.set_command_error(f"config failed: {error}" if error else None)


def _poll_loop(
    cache: _SweepCache,
    commands: queue.Queue[object],
    bus: int,
    device: int,
    speed_hz: int,
    period_s: float,
    *,
    demo: bool = False,
    run_requests: queue.Queue[_RunRequest] | None = None,
    run_cache: _LiveRunCache | None = None,
    config_cache: _ConfigCache | None = None,
    stop_event: threading.Event | None = None,
    shutdown_event: threading.Event | None = None,
    lamp_holder: _LampHolder | None = None,
) -> None:
    """Poll the board until `shutdown_event` is set. That event is
    deliberately separate from `stop_event`, which ends one live run: a
    run's Stop button must never also end the polling this thread exists
    to do."""
    if demo:
        # Implements mpp_sdk.io.sweep_source.SweepSource. Imported only
        # here, never mpp_sdk.io.spi_mcu, so demo mode needs neither
        # `spidev` nor a board.
        from scripts.curve_tracer_demo_source import DemoSweepSource

        source_cm: SweepSource = DemoSweepSource()
        cache.set_simulated(True)
        # No board in demo mode: the lamp routes get a simulated dimmer that
        # follows the firmware's rules.
        if lamp_holder is not None:
            from mpp_sdk.io.dimmer_sim import SimulatedDimmer

            lamp_holder.set(SimulatedDimmer())

        # Demo mode reports one link state regardless of whether a result
        # is ready this iteration - "ok" vs "waiting for sweep" is a real
        # link's two states, not meaningful for a source that never fails
        # to link in the first place.
        def link_for(result: object, src: object) -> str:
            return "demo"

        def fetch_sweep(src: SweepSource) -> list[tuple[float, float]] | None:
            return src.request_sweep()
    else:
        from mpp_sdk.io.spi_mcu import SpiMcuSource

        source_cm: SweepSource = SpiMcuSource(bus=bus, device=device, speed_hz=speed_hz)

        def link_for(result: object, src: SpiMcuSource) -> str:
            # SPI has no presence detection, so a missing board does not
            # raise - MISO just floats and every frame fails its checksum
            # while the source keeps serving last-good telemetry. Without
            # this the page would report a healthy link with nothing
            # attached. A handful of failures in a row is the signal: one
            # bad frame is ordinary line noise, a sustained run is not.
            if src.consecutive_bad_frames >= _BAD_FRAMES_LINK_DOWN:
                return "error: no valid frames from the board - is it connected and powered?"
            return "ok" if result is not None else "waiting for sweep"

        def fetch_sweep(src: SpiMcuSource) -> list[tuple[float, float]] | None:
            return src.request_sweep()

    sync = _BoardSync(config_cache)

    def poll_once(src) -> None:
        # A live run displaces normal polling entirely for its whole
        # duration (see _run_live's docstring) - checked first and,
        # unlike `commands` below, not capped to one per iteration:
        # there is only ever one run in flight (POST /api/runs/start
        # refuses a second one via _LiveRunCache.try_start), so there
        # is nothing to desync by draining it eagerly. In --demo mode
        # this queue never receives anything: that route rejects a
        # start request before it ever reaches here (no board to run
        # against), so this is simply never true there.
        if run_requests is not None and not run_requests.empty():
            request = run_requests.get_nowait()
            _run_live(src, cache, run_cache, request, stop_event)
            return

        # At most one queued command per iteration, not a drain loop:
        # the firmware's TRACER_COMMAND signal is single-slot ("latest
        # wins"), so two commands sent back-to-back with no SPI round
        # trip in between risk the second silently overwriting the
        # first before it is consumed. This bounds each command to
        # about one `request_sweep()` cycle apart.
        if not commands.empty():
            cmd = commands.get_nowait()
            if isinstance(cmd, tuple) and cmd[0] == "config":
                _apply_pico_config(src, cache, config_cache, *cmd[1:])
                cmd = None
            try:
                if cmd is None:
                    pass
                elif cmd == "start_sweep":
                    src.start_sweep()
                    cache.set_demo_source(False)
                elif cmd.startswith("demo_sweep_"):
                    src.start_demo_sweep(bright=cmd.endswith("bright"))
                    cache.set_demo_source(True)
                elif cmd == "release_relay":
                    src.release_relay()
            except RuntimeError as exc:
                # A transient SPI fault must not kill this thread, or
                # every future command and sweep result silently stops
                # working with no visible error. Still falls through
                # to the request_sweep() poll and the sleep below,
                # rather than looping tightly on a persistent fault.
                cache.set_command_error(f"{cmd} failed: {exc}")
            else:
                cache.set_command_error(None)
        # Progress first, and it decides whether the bulk fetch below
        # runs at all. Never raises (see its docstring): a dropped or
        # corrupted progress poll is reported as None, not an error.
        cache.set_progress(src.poll_sweep_progress())
        sweeping = cache.snapshot().active
        # "No sweep has run" in the middle of one: the Pico restarted.
        if sweeping and getattr(src, "no_sweep_reported", False):
            cache.drop_sweep("the sweep was lost: the Pico restarted")
            sync.observe(src, False)  # the next good poll sends the ranges again
            sweeping = False

        # A link lost in the middle of a sweep leaves it "active" for ever,
        # so no fetch below would report it.
        if not demo and sweeping and src.consecutive_bad_frames >= _BAD_FRAMES_LINK_DOWN:
            cache.set(None, link_for(None, src))
            sync.observe(src, False)

        # Mid-sweep there is no result to collect, and asking costs the
        # live draw: request_sweep() holds the link for up to 20 x 50 ms
        # per call, which starved progress polling down to about four
        # samples across a six-second sweep - the page sat on a few
        # points and then jumped to the finished curve. Skipping it
        # while a sweep runs turns that into one sample per point.
        #
        # It cannot simply be made non-blocking instead: the bulk-dump
        # handshake has to complete inside a single request_sweep()
        # call, because the gap between calls exceeds the firmware's
        # frame timeout and an armed result is dropped when that fires
        # (see --poll-period-s on why the gap has to stay that large).
        if not sweeping:
            try:
                result = _fetch_with_retry(fetch_sweep, src)
            except RuntimeError as exc:
                cache.set(None, f"error: {exc}")
                # The link text is replaced by the next good poll. This one
                # stays until the next command, so the loss is visible.
                cache.set_command_error(f"the sweep result was lost: {exc}")
                # One corrupt frame raises here too and is not a link loss.
                if not demo and src.consecutive_bad_frames >= _BAD_FRAMES_LINK_DOWN:
                    sync.observe(src, False)
            else:
                if result:
                    trimmed = trim_impossible_tail(result)
                    if trimmed is not result:
                        _log.warning("trimmed tail points: %s", result[len(trimmed) :])
                        result = trimmed
                link = link_for(result, src)
                cache.set(result, link)
                if not demo:
                    sync.observe(src, not link.startswith("error"))

        time.sleep(period_s)

    with source_cm as src:
        if lamp_holder is not None and not demo:
            lamp_holder.set(src)
        try:
            while shutdown_event is None or not shutdown_event.is_set():
                try:
                    poll_once(src)
                except Exception as exc:
                    # Sweeps, runs and config run only on this thread. If it
                    # dies, every later sweep and run request is dropped
                    # with no visible error, so any fault (spidev raises
                    # OSError, not RuntimeError) is reported and polling goes on.
                    cache.set(None, f"error: {exc}")
                    time.sleep(period_s)
        finally:
            # Before the source closes, so no request uses a closed source.
            if lamp_holder is not None:
                lamp_holder.clear()
