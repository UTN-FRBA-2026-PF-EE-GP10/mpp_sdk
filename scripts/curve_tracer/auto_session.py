"""Runs a planned measurement session by itself (see docs/hardware_v1/automated_session.md).

One background thread walks the plan of a session. It starts sweeps and runs
through `AutoIO`, the same code paths as the manual buttons, and it saves the
result of each item in the session file. The lamp is switched off in a
`finally` on every way out (done, failed, abort, exception, shutdown).
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from mpp_sdk.sessions import Plan, PlanItem
from mpp_sdk.sessions.heat import (
    COOL_HEADROOM_S,
    COOL_RATE,
    HEAT_LIMIT_S,
    estimate_cooling,
)
from mpp_sdk.sessions.positions import angle_text
from scripts.curve_tracer.lamp import (
    LIT_WAIT_S,
    NOT_FIRING,
    PICO_RESTARTED,
    checked_power,
)
from scripts.curve_tracer.limits import (
    _LAMP_STEP_MARGIN_S,
    _LAMP_STEP_MAX_ON_S,
    _SWEEP_PENDING_TIMEOUT_S,
)

ACTIVE_STATES = ("running", "cooling", "waiting_operator", "paused")
_POLL_S = 0.05
_RUN_GRACE_S = 30.0
_IDLE_TIMEOUT_S = 30.0
# Extra heat headroom (s) the cooling wait keeps below the 120 s trip; the same value
# as `mpp_sdk.sessions.heat.COOL_HEADROOM_S`. Scaled by the time scale in demo only.
_COOL_HEADROOM_S = COOL_HEADROOM_S
_HEAT_LIMIT_S = HEAT_LIMIT_S
_MAX_COOL_S = 300.0  # a longer wait is a fault, not a pause
_AUTO_RETRIES = 2  # per item, for transient failures only
# The dimmer drops the lamp for a moment when it loses the mains zero-cross lock.
_DARK_RETRIES = 1  # per item
_DARK_MARK = "the lamp was dark"  # in every dark-lamp message
_RETRY_DELAY_S = 3.0  # lamp off, before the next attempt
_OFF_CONFIRM_S = 10.0  # keep sending an OFF that the board did not confirm
_LAMP_WORDS = ("lamp", "dimmer", "dark", "firing", "limiter")
# Limits of `sweep_fault`, set against the real sweeps of the bench. The weakest one
# (lamp power 0.19) has Isc 19 mA. The worst one has isolated dropouts in 10 % of its points.
_MIN_ISC_A = 0.005
_DIP_DEPTH = 0.2  # of Isc, below a current seen at a higher voltage
_MAX_DIP_SHARE = 0.15  # of the points
_MIN_ISC_RATIO = 0.6  # against the previous accepted sweep
_MIN_VOC_RATIO = 0.8


def sweep_fault(points: list, previous: dict | None = None) -> str | None:
    """Why a sweep of (V, I) points is not a believable I-V curve, or None.
    `previous` holds `isc` and `voc` of a sweep made under the same conditions."""
    current = [i for _, i in sorted(points)]
    isc = max(current)
    if isc < _MIN_ISC_A:
        return "it has no current"
    # An I-V curve only falls with voltage, so a point far below a later one is a dropout.
    dips, later = 0, current[-1]
    for i in reversed(current):
        dips += later - i > _DIP_DEPTH * isc
        later = max(later, i)
    if dips > _MAX_DIP_SHARE * len(current):
        return f"the current drops and comes back at {dips} of {len(current)} points"
    if previous:
        voc = max(v for v, _ in points)
        if isc < _MIN_ISC_RATIO * previous["isc"]:
            return f"Isc is {isc:.3f} A, the sweep before had {previous['isc']:.3f} A"
        if voc < _MIN_VOC_RATIO * previous["voc"]:
            return f"Voc is {voc:.1f} V, the sweep before had {previous['voc']:.1f} V"
    return None


def _light_of(item: PlanItem) -> tuple:
    """Sweeps with the same value see the same panel angle and lamp level."""
    lamp = item.lamp or {}
    angle = item.b_angle if item.b_angle is not None else item.block
    return angle, lamp.get("power"), lamp.get("alpha_deg")


class AutoError(Exception):
    """A refusal with an HTTP status code."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class _Aborted(Exception):
    pass


class ItemFailed(Exception):
    """One item failed. A transient failure is tried again on its own; else the
    runner pauses and lets the operator decide."""

    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


def _about_lamp(text: str) -> bool:
    """Lamp and dimmer problems are never retried without the operator."""
    return any(word in text.lower() for word in _LAMP_WORDS)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def scale_plan(plan: Plan, k: float) -> Plan:
    """Shorter times, for tests and demo only. Real mode never calls this."""
    if k == 1.0:
        return plan
    items = []
    for it in plan.items:
        prof = it.lamp_profile
        if prof:
            prof = tuple(
                {**p, "start_s": p["start_s"] * k, "duration_s": p["duration_s"] * k} for p in prof
            )
        lamp = it.lamp and {**it.lamp, "warmup_s": it.lamp.get("warmup_s", 0.0) * k}
        items.append(
            replace(
                it,
                duration_s=it.duration_s and it.duration_s * k,
                est_seconds=it.est_seconds * k,
                lamp=lamp,
                lamp_profile=prof,
            )
        )
    return replace(plan, items=tuple(items))


_DARK_PROFILE = "the lamp was dark or the dimmer link was not ok during the run"


@dataclass
class AutoIO:
    """What the runner needs from the server. The routes build it from the
    existing handlers, so tests can also use fakes."""

    busy: Callable[[], str | None]  # reason a manual action is active, or None
    start_sweep: Callable[[dict | None], None]
    sweep_state: Callable[[], dict]  # {seq, pending, active, error, n_points, incomplete}
    save_curve: Callable[[PlanItem, int, str], str]  # (item, sweep seq, session id) -> id
    start_run: Callable[[PlanItem, str | None, str, bool], None]  # item, curve id, session, lamp
    run_state: Callable[[], dict]  # run_cache snapshot
    stop_run: Callable[[], None]
    lamp: Any  # _LampController or None
    load_session: Callable[[str], Any]
    save_results: Callable[[str, dict], None]
    set_lamp_check: Callable[[Callable[[], str | None]], None] = lambda _check: None
    # (time.monotonic(), alpha_deg) of a light step, for the record of the running run
    note_lamp: Callable[[float, float], None] = lambda _at, _alpha: None
    link_lost: Callable[[], bool] = lambda: False  # the Pico stopped answering
    restore_ranges: Callable[[Any], None] = lambda _record: None  # raises AutoError
    # (run id, ids of its reference curves) -> why the light spoiled the run, or None
    run_fault: Callable[[str, list[str]], str | None] = lambda _run, _curves: None


class AutoSessionRunner:
    def __init__(self, *, poll_s: float = _POLL_S, time_scale: float = 1.0) -> None:
        self._io: AutoIO | None = None
        self._poll_s = poll_s
        self._time_scale = time_scale  # tests and demo only
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._abort = threading.Event()
        self._continue = threading.Event()
        self._decided = threading.Event()
        self._decision: str | None = None
        self._state = "idle"
        self._session_id: str | None = None
        self._plan: Plan | None = None
        self._positions: list | None = None
        self._results: dict[str, dict] = {}
        self._resumed = False
        self._current: PlanItem | None = None
        self._item_started = 0.0
        self._lamp_phase: str | None = None
        self._error: str | None = None
        self._started = 0.0
        self._cooling_left = 0.0
        self._cooled: list[float] = []
        self._offs = 0  # operator OFF presses already answered
        self._gens: tuple[int, int] | None = None
        self._dark0: int | None = None
        self.lamp_calls: list[tuple] = []  # kept for tests and the status page

    def bind(self, io: AutoIO) -> None:
        self._io = io

    # -- state ------------------------------------------------------------------

    def active(self) -> bool:
        with self._lock:
            return self._state in ACTIVE_STATES and self._alive()

    def current(self) -> dict:
        """The session that runs now: `{session_id, state}`, both None when none runs."""
        with self._lock:
            if self._state in ACTIVE_STATES and self._alive():
                return {"session_id": self._session_id, "state": self._state}
        return {"session_id": None, "state": None}

    def _alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _set(self, state: str, error: str | None = None) -> None:
        with self._lock:
            self._state = state
            if error is not None:
                self._error = error

    @staticmethod
    def _message(
        state: str, it: PlanItem | None, index: int, n: int, positions: list | None = None
    ) -> str:
        # The caller runs str.format on the message, so braces of a name are doubled.
        def plain(text: str) -> str:
            return text.replace("{", "{{").replace("}", "}}")

        if state == "failed":
            return "The session stopped on an error. Nothing is being measured."
        if it is None:
            return {"done": "All measurements are done.", "aborted": "Stopped."}.get(state, "")
        if state == "waiting_operator":
            return plain(it.text or "Do the step, then press Continue.")
        if it.kind == "operator":  # just after Continue, before the next item starts
            return "Starting the next measurement."
        if state == "cooling":
            return "Lamp cooling down, about {left} s left."
        # The operator sees the angle all the time, also after a resume.
        where = ""
        if it.b_angle is not None:
            where = plain(f"Panel B {angle_text(it.b_angle, positions)}")
        if where and it.pass_no:
            where += f", pass {it.pass_no}"
        where += ": " if where else ""
        if state == "paused":
            what = "the reference curve" if it.kind == "sweep" else f"the {it.algorithm} run"
            text = f"{where}{what} did not finish."
        elif it.kind == "sweep":
            text = f"{where}measuring a reference curve"
        else:
            d0 = f" from start duty {it.initial_duty:g}" if it.initial_duty is not None else ""
            text = f"{where}measuring {it.algorithm}{d0} (step {index + 1} of {n})"
        return text[0].upper() + text[1:]

    def snapshot(self) -> dict:
        """Cheap: copies a few values under the lock, measures nothing."""
        with self._lock:
            plan, res = self._plan, dict(self._results)
            state, cur, err = self._state, self._current, self._error
            sid, started, t_item = self._session_id, self._started, self._item_started
            phase = self._lamp_phase
            cool_left = self._cooling_left
        if plan is None:
            return {"state": state, "session_id": sid, "last_error": err}
        counts = {"done": 0, "failed": 0, "skipped": 0, "pending": 0}
        remaining = 0.0
        ratio, n_ratio = 0.0, 0
        for it in plan.items:
            st = res.get(it.id, {}).get("status", "pending")
            if st == "running":
                st = "pending"
            counts[st if st in counts else "pending"] += 1
            if st in ("pending", "failed"):
                remaining += it.est_seconds
            if st == "done" and res[it.id].get("seconds"):
                ratio += res[it.id]["seconds"] / max(it.est_seconds, 1e-9)
                n_ratio += 1
        eta = remaining * (ratio / n_ratio if n_ratio else 1.0)
        margin = _LAMP_STEP_MARGIN_S * self._time_scale
        todo = [
            (it.est_seconds, None if (n := self._lamp_need(it)) is None else n - margin)
            for it in plan.items
            if it.kind != "operator" and res.get(it.id, {}).get("status") not in ("done", "skipped")
        ]
        counter = 0.0
        if self._io is not None and self._io.lamp is not None:
            budget = self._io.lamp.snapshot().get("budget_s")
            counter = 0.0 if budget is None else max(0.0, _HEAT_LIMIT_S - budget) * self._time_scale
        if todo:
            eta += estimate_cooling(
                todo,
                counter_s=counter,
                margin_s=margin + _COOL_HEADROOM_S * self._time_scale,
                limit_s=_HEAT_LIMIT_S * self._time_scale,
            )

        index = next((i for i, it in enumerate(plan.items) if cur and it.id == cur.id), 0)
        current = None
        if cur is not None:
            current = {
                "id": cur.id,
                "kind": cur.kind,
                "label": cur.name,
                "description": cur.text,
                "algorithm": cur.algorithm,
                "block": cur.block,
                "elapsed_s": (time.monotonic() - t_item) if t_item else 0.0,
                "duration_s": cur.duration_s,
                "lamp_phase": phase,
                "cooling_s_left": cool_left if state == "cooling" else None,
            }
        running = state in ACTIVE_STATES
        return {
            "state": state,
            "session_id": sid,
            "protocol_id": plan.protocol_id,
            "resumed": self._resumed,
            "item_index": index,
            "item_count": len(plan.items),
            "current": current,
            "counts": counts,
            "eta_s": eta if running else 0.0,
            "elapsed_s": (time.monotonic() - started) if started and running else 0.0,
            "message": self._message(state, cur, index, len(plan.items), self._positions).format(
                left=int(cool_left + 0.999)
            ),
            "results": {k: v.get("status") for k, v in res.items()},
            "last_error": err,
        }

    # -- control ------------------------------------------------------------------

    def start(self, session_id: str) -> dict:
        """Start a session, or resume it: items that are done or skipped stay so."""
        io = self._io
        assert io is not None
        offs = self._operator_offs()
        with self._lock:
            if self._state in ACTIVE_STATES and self._alive():
                raise AutoError(409, "an automatic session is already running")
        end = time.monotonic() + _IDLE_TIMEOUT_S / 3  # the last lamp step ends by itself
        while (reason := io.busy()) == "a lamp-assisted step is in progress":
            if time.monotonic() > end:
                break
            time.sleep(self._poll_s)
        if reason:
            raise AutoError(409, reason)
        record = io.load_session(session_id)
        if not record.plan:
            raise AutoError(400, "this session has no plan")
        try:
            plan = scale_plan(Plan.from_dict(record.plan), self._time_scale)
        except (ValueError, KeyError, TypeError) as exc:
            raise AutoError(400, f"the plan of this session is not valid: {exc}") from exc
        problems = plan.lamp_problems() if self._time_scale == 1.0 else []
        if problems:
            raise AutoError(422, "lamp limits: " + "; ".join(problems))
        if any(i.lamp or i.lamp_profile for i in plan.items):
            if io.lamp is None:
                raise AutoError(503, "this plan needs the lamp but no dimmer is configured")
            snap = io.lamp.snapshot()
            if not snap.get("available", True) or not snap.get("link_ok", True):
                raise AutoError(503, f"the dimmer is not available: {snap.get('error')}")
            if snap.get("state") in ("on", "tripped"):
                raise AutoError(409, f"the lamp is {snap['state']}: switch it off first")
        results = {
            k: v for k, v in dict(record.results).items() if v.get("status") in ("done", "skipped")
        }
        # Resume between two angle steps: ask for the last angle again, the operator
        # may have moved panel B while the session was stopped. The step can belong
        # to an earlier block (the dynamic block reuses the 90 degrees step).
        pending = next((i for i in plan.items if i.id not in results), None)
        if results and pending is not None and pending.kind != "operator":
            before = plan.items[: plan.items.index(pending)]
            last = next((i for i in reversed(before) if i.kind == "operator"), None)
            if last is not None:
                results.pop(last.id, None)
        if record.results:  # it ran before: last, after every other refusal
            io.restore_ranges(record)
        with self._lock:
            if self._state in ACTIVE_STATES and self._alive():
                raise AutoError(409, "an automatic session is already running")
            self._cooling_left, self._cooled, self._gens = 0.0, [], None
            self._offs = offs
            self._plan, self._session_id, self._results = plan, session_id, results
            self._positions = record.positions
            self._resumed = bool(results)
            self._current, self._error, self._lamp_phase = None, None, None
            self._state = "running"
            self._started = time.monotonic()
            self._abort.clear()
            self._continue.clear()
            self._decided.clear()
            self._decision = None
            self._thread = threading.Thread(target=self._main, daemon=True, name="auto-session")
            self._thread.start()
        return self.snapshot()

    def continue_(self) -> dict:
        with self._lock:
            if self._state != "waiting_operator":
                raise AutoError(409, "the session is not waiting for the operator")
        self._continue.set()
        return self.snapshot()

    def decide(self, choice: str) -> dict:
        """`retry` or `skip` for the failed item of a paused session."""
        with self._lock:
            if self._state != "paused":
                raise AutoError(409, "the session is not paused")
            self._decision = choice
        self._decided.set()
        return self.snapshot()

    def abort(self) -> dict:
        with self._lock:
            state = self._state
            if state not in ACTIVE_STATES and state != "failed":
                raise AutoError(409, "no automatic session is running")
            dead = not self._alive()
        self._abort.set()
        if dead:  # no thread to end it: close it here
            self._lamp_off()
            self._set("aborted")
        return self.snapshot()

    def shutdown(self) -> None:
        self._abort.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=15.0)
            self._lamp_off()  # only after a session ran: the server also sends OFF

    # -- the thread -----------------------------------------------------------------

    def _main(self) -> None:
        plan = self._plan
        assert plan is not None
        try:
            for item in plan.items:
                self._check_abort()
                if self._results.get(item.id, {}).get("status") in ("done", "skipped"):
                    continue
                retries = dark_retries = 0
                while True:
                    with self._lock:
                        self._current, self._state = item, "running"
                        self._item_started = time.monotonic()
                    self._mark(item, "running", started_at=_now())
                    try:
                        self._execute(item)
                        break
                    except ItemFailed as exc:
                        self._stop_run_if_any()
                        self._lamp_off()
                        error = str(exc)
                        dark = _DARK_MARK in error and self._lamp_healthy()
                        # A restart needs a person at the board: never relight.
                        restarted = self._pico_restarted()
                        retry = not restarted and (
                            (exc.transient and retries < _AUTO_RETRIES)
                            or (dark and dark_retries < _DARK_RETRIES)
                        )
                        if retry and self._operator_offs() == self._offs:
                            self._log_retry(item, error)
                            self._sleep(_RETRY_DELAY_S * self._time_scale)
                            restarted = self._pico_restarted()  # the board may be back now
                            retry = not restarted
                        # Read again: OFF can arrive during the delay.
                        if retry and self._operator_offs() == self._offs:
                            if dark:
                                dark_retries += 1
                            else:
                                retries += 1
                            continue
                        if retry:
                            error += " (not retried: the operator switched the lamp off)"
                        if restarted and PICO_RESTARTED not in error:
                            error += f" ({PICO_RESTARTED})"
                        self._mark(item, "failed", error=error, finished_at=_now())
                        choice = self._pause(error)
                        self._offs = self._operator_offs()  # the operator said go on
                        if choice == "skip":
                            self._mark(item, "skipped", error=error, finished_at=_now())
                            break
                        retries = dark_retries = 0
            with self._lock:
                self._current = None
            self._set("done")
        except _Aborted:
            self._stop_run_if_any()
            self._set("aborted")
        except Exception as exc:
            self._stop_run_if_any()
            with contextlib.suppress(Exception):  # saving may be what failed
                self._mark(self._current, "failed", error=str(exc), finished_at=_now())
            self._set("failed", str(exc))
        finally:
            self._lamp_off()
            with self._lock:  # never leave an active state behind a dead thread
                if self._state in ACTIVE_STATES:
                    self._state = "failed"
                    self._error = self._error or "the session runner stopped unexpectedly"

    def _operator_offs(self) -> int:
        return getattr(self._io.lamp, "operator_offs", 0)

    def _lamp_healthy(self) -> bool:
        """A dimmer trip or a lost link needs the operator, not a second attempt."""
        lamp = None if self._io is None else self._io.lamp
        if lamp is None:
            return False
        status = lamp.snapshot()
        return bool(status.get("link_ok")) and not status.get("tripped")

    def _pico_restarted(self) -> bool:
        """Read the lamp status now: True when the Pico says it restarted by itself."""
        lamp = None if self._io is None else self._io.lamp
        if lamp is None:
            return False
        lamp.refresh_once()
        return bool(lamp.snapshot().get("pico_restarted"))

    def _pause(self, reason: str) -> str:
        """Wait for retry or skip. No lamp is on here. Abort ends the wait."""
        self._decided.clear()
        with self._lock:
            self._decision = None
            self._state, self._error = "paused", reason
        while not self._decided.wait(self._poll_s):
            self._check_abort()
        self._check_abort()
        with self._lock:
            self._error = None
        return self._decision or "retry"

    def _execute(self, item: PlanItem) -> None:
        if item.kind == "operator":
            self._operator(item)
        else:
            try:
                self._wait_idle()
                self._cool(item)
                if item.kind == "sweep":
                    self._sweep(item)
                else:
                    self._run(item)
            finally:
                # Whatever the item did, the lamp is off before the next one. When the
                # OFF failed, the state is unknown: stop here, do not go on.
                failed = self._lamp_off()
                end = time.monotonic() + _OFF_CONFIRM_S * self._time_scale
                while failed and not self._abort.is_set() and time.monotonic() < end:
                    time.sleep(self._poll_s)
                    failed = self._lamp_off()
                if failed and not self._abort.is_set():
                    raise ItemFailed(failed)

    def _wait_idle(self) -> None:
        """The step of the item before ends in its own thread a few ticks after its
        measurement: wait for it, or the next start is refused with a 409."""
        io = self._io
        assert io is not None
        end = time.monotonic() + _IDLE_TIMEOUT_S
        while (reason := io.busy()) is not None:
            self._check_abort()
            if time.monotonic() > end:
                # A lost link leaves a sweep "in progress": report the cause.
                self._check_link()
                raise ItemFailed(
                    f"the server stays busy: {reason}", transient=not _about_lamp(reason)
                )
            time.sleep(self._poll_s)

    def _lamp_need(self, item: PlanItem) -> float | None:
        """Lamp-on time (s) the item needs, or None when it does not use the lamp."""
        if item.kind == "operator" or not (item.lamp or item.lamp_profile):
            return None
        warm = (item.lamp or {}).get("warmup_s", 3.0 if item.lamp_profile else 0.0)
        measure = item.duration_s if item.duration_s else item.est_seconds
        return warm + measure + _LAMP_STEP_MARGIN_S * self._time_scale

    def _cool(self, item: PlanItem) -> None:
        """Wait, lamp off, until the dimmer budget covers the item. Never rely on the trip."""
        io = self._io
        need = self._lamp_need(item)
        if need is None or io is None or io.lamp is None:
            return
        self._lamp_off()
        scale = self._time_scale
        need += _COOL_HEADROOM_S * scale
        tick = max(self._poll_s, 1.0 * scale)
        t0, waited = time.monotonic(), False
        try:
            while True:
                self._check_abort()
                self._check_operator_off()
                io.lamp.refresh_once()
                snap = io.lamp.snapshot()
                if not snap.get("available", True) or not snap.get("link_ok", True):
                    raise ItemFailed(f"the dimmer is not available: {snap.get('error')}")
                if snap.get("tripped"):
                    raise ItemFailed("the dimmer exposure limiter has tripped")
                # Also without a failed item: the OFF between items opens the Pico's gate.
                if snap.get("pico_restarted"):
                    raise ItemFailed(PICO_RESTARTED)
                # The dimmer counts real seconds: bring its budget to the scaled clock of a demo.
                deficit = need - (snap.get("budget_s") or 0.0) * scale
                if deficit <= 0:
                    return
                if deficit > _MAX_COOL_S * scale:
                    raise ItemFailed(f"the lamp needs about {deficit:.0f} s to cool: too long")
                waited = True
                with self._lock:
                    self._state, self._cooling_left = "cooling", deficit / COOL_RATE
                self._sleep(min(tick, deficit / COOL_RATE))
        finally:
            if waited:
                self._cooled.append(time.monotonic() - t0)
            with self._lock:
                self._cooling_left = 0.0
                if self._state == "cooling":
                    self._state = "running"

    def _check_operator_off(self) -> None:
        """OFF from the operator holds until retry, skip or continue: never relight."""
        if self._operator_offs() != self._offs:
            raise ItemFailed("the operator switched the lamp off")

    def _check_abort(self) -> None:
        if self._abort.is_set():
            raise _Aborted

    def _sleep(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._check_abort()
            time.sleep(min(self._poll_s, max(0.0, end - time.monotonic())))

    def _mark(self, item: PlanItem | None, status: str, **extra: Any) -> None:
        """Record the result of an item in the session file."""
        if item is None or self._session_id is None or self._io is None:
            return
        with self._lock:
            old = self._results.get(item.id, {})
            entry = {**{k: v for k, v in old.items() if k != "error"}, "status": status, **extra}
            if status in ("done", "failed") and self._item_started:
                entry["seconds"] = time.monotonic() - self._item_started
            self._results[item.id] = entry
            results = {k: dict(v) for k, v in self._results.items()}
        self._io.save_results(self._session_id, results)

    def _log_retry(self, item: PlanItem, error: str) -> None:
        """Keep every automatic retry in the session results."""
        with self._lock:
            log = list(self._results.get(item.id, {}).get("retries", []))
        log.append({"attempt": len(log) + 1, "error": error, "at": _now()})
        self._mark(item, "running", retries=log)

    def _check_link(self) -> None:
        if self._io is not None and self._io.link_lost():
            raise ItemFailed("the Pico link was lost: check the Pico and its cable", transient=True)

    def _lamp_off(self) -> str | None:
        """Send OFF. Returns the message when the controller says the OFF failed."""
        io = self._io
        self._lamp_phase = None
        if io is None or io.lamp is None:
            return None
        try:  # OFF must never stop the cleanup
            snap = io.lamp.off()
        except Exception:
            return None
        err = str((snap or {}).get("error") or "")
        return err if err.startswith("OFF failed") else None

    def _stop_run_if_any(self) -> None:
        io = self._io
        try:
            if io is not None and io.run_state().get("status") == "running":
                io.stop_run()
                end = time.monotonic() + 10.0
                while io.run_state().get("status") == "running" and time.monotonic() < end:
                    time.sleep(self._poll_s)
        except Exception:
            pass

    def _operator(self, item: PlanItem) -> None:
        # Never ask a person to touch the rig while the lamp state is unknown.
        if failed := self._lamp_off():
            raise ItemFailed(failed)
        self._continue.clear()
        self._set("waiting_operator")
        while not self._continue.wait(self._poll_s):
            self._check_abort()
        self._offs = self._operator_offs()
        self._check_abort()
        self._set("running")
        self._mark(item, "done", finished_at=_now())

    def _call(self, fn: Callable[[], Any]) -> Any:
        """A refusal of a route handler is a failure of the item, not a crash."""
        lamp = self._io.lamp if self._io else None
        # The lamp itself checks the OFF presses, at the moment it sends the ON.
        guard = lamp.only_without_operator_off(self._offs) if lamp else contextlib.nullcontext()
        try:
            with guard:
                return fn()
        except AutoError as exc:
            raise ItemFailed(exc.detail) from exc
        except Exception as exc:
            detail = getattr(exc, "detail", None)
            if detail is None:
                raise
            raise ItemFailed(str(detail)) from exc

    def _sweep(self, item: PlanItem) -> None:
        io = self._io
        assert io is not None
        before = io.sweep_state()["seq"]
        self._lamp_phase = "warming" if item.lamp else None
        self._call(lambda: io.start_sweep(item.lamp))
        warm = (item.lamp or {}).get("warmup_s", 0.0)
        end = time.monotonic() + _SWEEP_PENDING_TIMEOUT_S + warm + 5.0
        try:
            while True:
                self._check_abort()
                self._check_link()
                st = io.sweep_state()
                if err := st.get("error"):
                    raise ItemFailed(f"sweep failed: {err}", transient=not _about_lamp(err))
                if st["seq"] > before and not st["pending"] and not st["active"]:
                    break
                if time.monotonic() > end:
                    raise ItemFailed("sweep did not finish in time", transient=True)
                time.sleep(self._poll_s)
        finally:
            self._lamp_phase = None
        if item.lamp:
            self._check_operator_off()  # a manual OFF leaves a dark sweep: do not save it
        if st["n_points"] == 0:
            # Seen on the bench on the first sweep after a run (Voc read 0).
            raise ItemFailed(
                "the sweep has no points (dark or disconnected panel?)", transient=True
            )
        if st.get("incomplete"):
            raise ItemFailed(
                "a safety abort cut the sweep short (current, power or INA fault): not saved"
            )
        facts = {}
        if points := st.get("points"):
            if fault := sweep_fault(points, self._previous_sweep(item)):
                raise ItemFailed(f"the sweep is not valid, {_DARK_MARK} or flickered: {fault}")
            facts = {"isc": max(i for _, i in points), "voc": max(v for v, _ in points)}
        curve_id = self._call(lambda: io.save_curve(item, st["seq"], self._session_id or ""))
        self._mark(item, "done", curve_id=curve_id, finished_at=_now(), **facts)

    def _previous_sweep(self, item: PlanItem) -> dict | None:
        """The last accepted sweep of this session under the same light as `item`."""
        assert self._plan is not None
        same = [
            self._results.get(other.id, {})
            for other in self._plan.items
            if other.kind == "sweep" and _light_of(other) == _light_of(item)
        ]
        # A skip says the operator gave up on this comparison: the old value may be the wrong one.
        if any(res.get("status") == "skipped" for res in same):
            return None
        done = [res for res in same if res.get("status") == "done" and "isc" in res]
        return max(done, key=lambda r: r["finished_at"], default=None)

    def _curve_for(self, item: PlanItem) -> str | None:
        ref = item.curve_ref
        if ref is None and item.lamp_profile:
            ref = item.lamp_profile[0].get("curve_ref")
        if ref is None:
            return None
        res = self._results.get(ref, {})
        if res.get("status") != "done" or not res.get("curve_id"):
            state = res.get("status", "not run")
            raise ItemFailed(
                f"reference sweep {ref!r} has no saved curve (it is {state}). "
                "Skip this run, or stop the session."
            )
        return res["curve_id"]

    def _redo_reference(self, item: PlanItem) -> None:
        """A run needs its reference sweep. When the operator skipped that sweep,
        measure it now, else every run that uses it fails."""
        ref = item.curve_ref
        if ref is None and item.lamp_profile:
            ref = item.lamp_profile[0].get("curve_ref")
        if ref is None or self._results.get(ref, {}).get("status") != "skipped":
            return
        assert self._plan is not None
        sweep = next((i for i in self._plan.items if i.id == ref), None)
        if sweep is None:
            return
        self._cool(sweep)
        self._sweep(sweep)
        if failed := self._lamp_off():
            raise ItemFailed(failed)
        self._wait_idle()
        self._cool(item)

    def _run(self, item: PlanItem) -> None:
        io = self._io
        assert io is not None
        self._redo_reference(item)
        curve_id = self._curve_for(item)
        sid = self._session_id or ""
        if item.lamp_profile:
            self._dynamic_run(item, curve_id, sid)
        else:
            self._call(lambda: io.start_run(item, curve_id, sid, True))
            self._wait_run(item)

    def _wait_run(self, item: PlanItem, hook: Callable[[float], None] | None = None) -> None:
        io = self._io
        assert io is not None
        t0 = time.monotonic()
        limit = (item.duration_s or 0.0) + (item.lamp or {}).get("warmup_s", 0.0) + _RUN_GRACE_S
        while True:
            self._check_abort()
            self._check_link()
            snap = io.run_state()
            if snap.get("status") != "running":
                break
            if hook is not None:
                hook(time.monotonic() - t0)
            # A manual OFF leaves the rest of the run dark: stop it, do not count it.
            if item.lamp or item.lamp_profile:
                self._check_operator_off()
            if time.monotonic() - t0 > limit:
                raise ItemFailed("run did not finish in time", transient=True)
            time.sleep(self._poll_s)
        # The samples are gone and the disk will most likely fail again: never relight for this.
        reason = str(snap.get("abort_reason"))
        if not snap.get("saved_run_id") and "failed to save:" in reason:
            raise ItemFailed(f"the run was not saved: {reason}")
        if snap.get("aborted"):
            reason = str(snap.get("abort_reason"))
            # A safety limit or a Stop is never retried.
            transient = reason in ("link-down", "invalid-reading") or (
                reason.startswith("error:") and not _about_lamp(reason)
            )
            hint = (
                ". The board kept the gate off (safety cutoff or current sensor): press Stop, "
                "open Pico Config, press Reset Tripped Cutoff, then press Resume."
                if reason == "gate-off"
                else ""
            )
            raise ItemFailed(f"run aborted: {reason}{hint}", transient=transient)
        if item.lamp or item.lamp_profile:
            self._check_operator_off()
        run_id = snap.get("saved_run_id")
        if not run_id:
            raise ItemFailed("run finished without a saved record", transient=True)
        refs = self._reference_curves(item)
        if refs and (fault := io.run_fault(run_id, refs)):
            raise ItemFailed(f"the run is not valid, {_DARK_MARK} or flickered: {fault}")
        self._mark(item, "done", run_id=run_id, finished_at=_now())

    def _reference_curves(self, item: PlanItem) -> list[str]:
        """Saved curves of the sweeps that grade a run: one, or one for each lamp step."""
        refs = [item.curve_ref, *(p.get("curve_ref") for p in item.lamp_profile or ())]
        results = [self._results.get(ref, {}) for ref in dict.fromkeys(refs) if ref]
        curves = [r["curve_id"] for r in results if r.get("status") == "done" and r.get("curve_id")]
        # With a level missing, a stronger curve would call the weak light a dropout.
        return curves if len(curves) == len(results) else []

    def _lamp_on(self, alpha: float, window_s: float) -> None:
        io = self._io
        assert io is not None and io.lamp is not None
        # The window is never scaled below real time outside demo: `create_app` accepts a
        # time scale other than 1.0 only in demo mode, and `start` checks the plan limits
        # whenever the scale is 1.0.
        window_s = min(window_s, _LAMP_STEP_MAX_ON_S * self._time_scale)
        self.lamp_calls.append(("on", alpha, window_s))

        def go() -> None:
            checked_power(None, alpha, io.lamp.max_power)
            _, self._gens = io.lamp.on_tracked(
                power=None, alpha_deg=alpha, max_on_s=window_s, expect=self._gens
            )

        self._call(go)

    def _check_lamp_kept(self) -> None:
        """Fail the item when somebody switched the lamp off, or on, from outside."""
        io = self._io
        if (
            self._gens is not None
            and io is not None
            and io.lamp is not None
            and io.lamp.generations() != self._gens
        ):
            raise ItemFailed("the lamp was switched off by hand")
        dark0 = self._dark0
        lamp = None if io is None else io.lamp
        if lamp is not None and dark0 is not None and lamp.dark_reads() != dark0:
            raise ItemFailed(_DARK_PROFILE)

    def _dynamic_run(self, item: PlanItem, curve_id: str | None, sid: str) -> None:
        """The lamp follows the profile. Each plateau opens a window for the rest
        of the run plus the margin, so the dimmer limit holds on every plateau."""
        io = self._io
        assert io is not None and io.lamp is not None and item.lamp_profile
        total = item.duration_s or 0.0
        warm = (item.lamp or {}).get("warmup_s", 3.0)
        plateaus = list(item.lamp_profile)

        def window(p: dict) -> float:
            return max(1.0, total - p["start_s"]) + _LAMP_STEP_MARGIN_S

        try:
            self._lamp_phase = "warming"
            self._gens = None
            self._dark0 = None
            self._lamp_on(plateaus[0]["alpha_deg"], window(plateaus[0]) + warm)
            self._dark0 = io.lamp.dark_reads()
            end = time.monotonic() + warm
            while time.monotonic() < end:
                self._check_lamp_kept()
                self._sleep(min(self._poll_s, max(0.0, end - time.monotonic())))
            lit_by = time.monotonic() + LIT_WAIT_S
            while not io.lamp.lit():
                self._check_lamp_kept()
                if time.monotonic() > lit_by:
                    raise ItemFailed(NOT_FIRING)
                self._sleep(self._poll_s)
            self._check_lamp_kept()
            self._lamp_phase = "measuring"
            io.lamp.watch()
            self._call(lambda: io.start_run(item, curve_id, sid, False))
            dark0 = self._dark0

            def dark() -> str | None:
                # Asked before the run is saved, with the lamp still on.
                io.lamp.refresh_once()
                return _DARK_PROFILE if io.lamp.dark_reads() != dark0 else None

            io.set_lamp_check(dark)
            nxt = [1]

            def hook(elapsed: float) -> None:
                self._check_lamp_kept()
                while nxt[0] < len(plateaus) and elapsed >= plateaus[nxt[0]]["start_s"]:
                    p = plateaus[nxt[0]]
                    nxt[0] += 1
                    self._lamp_on(p["alpha_deg"], window(p))
                    io.note_lamp(time.monotonic(), p["alpha_deg"])

            self._wait_run(item, hook)
        finally:
            io.lamp.unwatch()
            self.lamp_calls.append(("off",))
