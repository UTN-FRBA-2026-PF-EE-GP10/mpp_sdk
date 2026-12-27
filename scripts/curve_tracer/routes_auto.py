"""Routes of the automatic session runner (`auto_session.py`).

The runner calls the same handler functions as the manual buttons, so a sweep or a
run started here goes through the same checks. While a session runs, the manual
start routes answer 409."""

from __future__ import annotations

import contextlib
import random
import re
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Annotated

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictInt

from mpp_sdk.curves import library as curve_library
from mpp_sdk.curves.record import MAX_DISTANCE_CM
from mpp_sdk.runs import library as run_library
from mpp_sdk.sessions import (
    Plan,
    PlanItem,
    get_protocol,
    list_protocols,
    plan_session,
)
from mpp_sdk.sessions import library as session_library
from mpp_sdk.sessions.naming import readable_text, record_label, session_prefix
from mpp_sdk.sessions.positions import load_positions
from mpp_sdk.sessions.protocol import (
    ANGLE_PASSES_DEFAULT,
    ANGLE_PASSES_MAX,
    SETUP_FACT_KEYS,
    session_title,
)
from scripts.curve_tracer.auto_session import AutoError, AutoIO, AutoSessionRunner
from scripts.curve_tracer.lamp import LampError, checked_power
from scripts.curve_tracer.library_paths import _curve_path, _run_path, _session_path
from scripts.curve_tracer.limits import (
    _SESSION_FIELD_VALUE_MAX_LEN,
    _SESSION_TITLE_MAX_LEN,
)
from scripts.curve_tracer.models import (
    _LampOption,
    _PanelSetupIn,
    _PicoConfigRequest,
    _SaveCurveRequest,
    _StartRunRequest,
    _StartSweepRequest,
)
from scripts.curve_tracer.setup_checks import (
    auto_checks,
    last_facts,
    light_check,
    operator_items,
    range_text,
    uses_lamp,
)

_MANUAL_PATHS = (
    "/api/start-sweep",
    "/api/start-demo-sweep",
    "/api/runs/start",
    "/api/dimmer",
    "/api/release-relay",
    "/api/pico-config",
    "/api/pico-config/reset-cutoff",
)
_RECORD_PATHS = ("/api/sessions/", "/api/curves/", "/api/runs/")
_RANGE_WAIT_S = 10.0
_RANGE_TEXT = re.compile(r"(low|mid|full)(?: \(input\), (low|mid|full) \(output\))?", re.IGNORECASE)


class _FromProtocolRequest(BaseModel):
    protocol_id: str
    seed: StrictInt | None = Field(default=None, ge=0, le=2**31 - 1)
    operator: str = ""
    fields: dict[str, str] = {}
    lamp: _LampOption | None = None
    b_angles: list[int | None] | None = None
    passes: StrictInt | None = Field(default=None, ge=1, le=ANGLE_PASSES_MAX)
    two_peak_angle: StrictInt | None = None
    title: str | None = None
    dimmed: bool = False
    distance_cm: float | None = Field(default=None, gt=0, le=MAX_DISTANCE_CM)


def _panels(
    protocol_id: str | None, item: PlanItem, dimmed: bool = False
) -> tuple[list[_PanelSetupIn], str]:
    """(panels, measurement) of a sweep. Panel A is fixed at 90 degrees."""
    a = _PanelSetupIn(id="A", tilt_deg=90)
    if protocol_id == "single-panel":
        return [a], "baseline"
    angle = item.b_angle
    if angle is None and (m := re.fullmatch(r"b(\d+)", item.block)):
        angle = int(m[1])  # plans stored without b_angle
    if angle is None:  # not known: claim nothing
        return [], "other"
    kind = "dimmed" if dimmed else "baseline" if angle == 90 else "tilted"
    return [a, _PanelSetupIn(id="B", tilt_deg=angle)], kind


def register_auto_routes(
    app: FastAPI,
    *,
    runner: AutoSessionRunner,
    cache,
    commands,
    run_cache,
    lamp,
    lamp_steps,
    patch_lock: threading.Lock,
    get_template: Callable[[str], object],
    demo: bool,
    config_cache=None,
) -> None:
    def endpoint(path: str, method: str) -> Callable:
        for r in app.router.routes:
            if getattr(r, "path", None) == path and method in getattr(r, "methods", ()):
                return r.endpoint
        raise RuntimeError(f"route {method} {path} is not registered")

    def busy() -> str | None:
        if run_cache.snapshot(0)["status"] == "running":
            return "a run is in progress"
        if cache.snapshot().active or cache.sweep_pending():
            return "a sweep is in progress"
        if not commands.empty():  # for example, the cutoff reset just before Resume
            return "the board is still busy: try again"
        if lamp_steps.active():
            return "a lamp-assisted step is in progress"
        if lamp is not None and lamp.snapshot().get("state") in ("on", "tripped"):
            return "the lamp is on: switch it off first"
        link = cache.snapshot().link
        if not demo and link.startswith("error"):
            return "the board link is down"
        return None

    def sweep_state() -> dict:
        # Read first: a lamp step records a dark sweep before it ends.
        stepping = lamp_steps.active()
        s = cache.snapshot()
        return {
            "seq": s.seq,
            "pending": cache.sweep_pending() or stepping,
            "active": s.active,
            "error": s.command_error,
            "n_points": len(s.points),
            "points": list(s.points),
            "incomplete": s.incomplete,
        }

    def start_sweep(lamp_opt: dict | None) -> None:
        cache.set_command_error(None)
        body = _StartSweepRequest(lamp=_LampOption(**lamp_opt)) if lamp_opt else None
        endpoint("/api/start-sweep", "POST")(body)

    def names(record, item: PlanItem) -> tuple[str, str]:
        """(record label, readable title) for one plan item, from the session."""
        label = record_label(session_prefix(record.protocol_id or "", record.created_at), item)
        return label, readable_text(item, Plan.from_dict(record.plan))

    def save_curve(item: PlanItem, seq: int, session_id: str) -> str:
        record = load_session(session_id)
        label, title = names(record, item)
        panels, measurement = _panels(record.protocol_id, item, record.dimmed)
        body = _SaveCurveRequest(
            label=label,
            measurement=measurement,
            panels=panels,
            session_id=session_id,
            sweep_id=cache.boot_id + seq,
            title=title,
            distance_cm=record.distance_cm,
        )
        return endpoint("/api/save-curve", "POST")(body)["id"]

    def start_run(item: PlanItem, curve_id: str | None, session_id: str, use_lamp: bool) -> None:
        label, title = names(load_session(session_id), item)
        body = _StartRunRequest(
            algorithm=item.algorithm or "",
            duration_s=item.duration_s,
            initial_duty=item.initial_duty if item.initial_duty is not None else 0.5,
            curve_ref=curve_id,
            label=label,
            title=title,
            simulated=demo,
            session_id=session_id,
            control_period_ms=item.control_period_ms,
            lamp=_LampOption(**item.lamp) if use_lamp and item.lamp else None,
            seed=item.seed,
            algorithm_params=item.algorithm_params or None,
            min_duty=item.min_duty,
        )
        endpoint("/api/runs/start", "POST")(body)

    def run_fault(run_id: str, curve_ids: list[str]) -> str | None:
        # Imported here: the report code needs numpy.
        from mpp_sdk.reports.analysis import bench_fault, curve_facts

        samples = run_library.load(_run_path(run_id)).samples
        curves = [curve_library.load(_curve_path(c)) for c in curve_ids]
        graded = [(f.p_max, c) for c in curves if (f := curve_facts(c)) is not None]
        if not samples or not graded:
            return None
        # A dynamic run has several lamp levels: the weakest curve never asks too much.
        p_ref, curve = min(graded, key=lambda g: g[0])
        t, v, i = zip(*((s.t, s.voltage, s.current) for s in samples), strict=True)
        return bench_fault(*map(np.array, (t, v, i)), curve, p_ref)

    def stop_run() -> None:
        with contextlib.suppress(HTTPException):
            endpoint("/api/runs/stop", "POST")()

    def load_session(session_id: str):
        try:
            return session_library.load(_session_path(session_id))
        except ValueError as exc:
            raise AutoError(500, "the session file cannot be read") from exc

    def save_results(session_id: str, results: dict) -> None:
        with patch_lock:
            path = _session_path(session_id)
            record = session_library.load(path)
            session_library.update(replace(record, results=results))

    def link_lost() -> bool:
        # The poll thread's text for a link that is down, not for one bad frame.
        return cache.snapshot().link.startswith("error: no valid frames")

    def restore_ranges(record) -> None:
        """A restarted server is back at Low: set the ranges the session was measured with."""
        if demo or config_cache is None or "adc_range" not in record.fields:
            return
        text = record.fields["adc_range"]
        m = _RANGE_TEXT.fullmatch(text.strip())
        if not m:
            raise AutoError(
                409,
                f"cannot resume: the ADC range of the session is {text!r}, not Low, Mid or Full",
            )
        vin, vout = m[1].lower(), (m[2] or m[1]).lower()
        failed = f"cannot resume: the ADC range {text} was not set"
        body = _PicoConfigRequest(vin_range=vin, vout_range=vout)
        try:
            request_id = endpoint("/api/pico-config", "POST")(body)["request_id"]
        except HTTPException as exc:
            raise AutoError(exc.status_code, f"{failed}: {exc.detail}") from exc
        end = time.monotonic() + _RANGE_WAIT_S
        while (result := config_cache.result(request_id)) is None:
            if time.monotonic() > end:
                raise AutoError(503, f"{failed}: the board did not answer in time")
            time.sleep(0.05)
        if not result["ok"]:
            raise AutoError(503, f"{failed}: {result['error']}")

    runner.bind(
        AutoIO(
            busy=busy,
            start_sweep=start_sweep,
            sweep_state=sweep_state,
            save_curve=save_curve,
            start_run=start_run,
            run_state=lambda: run_cache.snapshot(0),
            stop_run=stop_run,
            lamp=lamp,
            load_session=load_session,
            save_results=save_results,
            set_lamp_check=run_cache.set_lamp_check,
            note_lamp=run_cache.add_lamp_command,
            link_lost=link_lost,
            restore_ranges=restore_ranges,
            run_fault=run_fault,
        )
    )

    @app.middleware("http")
    async def refuse_manual_while_auto(request: Request, call_next):
        path = request.url.path
        deletes = (request.method == "DELETE" and path.startswith(_RECORD_PATHS)) or (
            request.method == "POST"
            and path.startswith(_RECORD_PATHS)
            and path.endswith("/delete-batch")
        )
        if deletes and runner.active():
            return JSONResponse(
                status_code=409,
                content={"detail": "an automatic session is running: nothing can be deleted"},
            )
        if request.method == "POST" and path in _MANUAL_PATHS and runner.active():
            return JSONResponse(
                status_code=409,
                content={"detail": "an automatic session is running: abort it first"},
            )
        return await call_next(request)

    def guard(fn: Callable[[], dict]) -> dict:
        try:
            return fn()
        except AutoError as exc:
            raise HTTPException(exc.status_code, exc.detail) from exc

    def setup_items(protocol) -> list[dict]:
        return [
            {
                "id": x.id,
                "title": x.title,
                "how": x.how,
                "expected": x.expected,
                "pass_criteria": x.pass_criteria,
                "check": x.check,
                "kind": x.kind,
            }
            for x in protocol.setup
        ]

    @app.get("/api/auto/current")
    def auto_current() -> dict:
        return runner.current()

    @app.get("/api/protocols")
    def get_protocols() -> list[dict]:
        out = []
        for p in list_protocols():
            plan = plan_session(p, seed=0, lamp={"alpha_deg": 90} if p.needs_lamp else None)
            with_lamp = None
            with contextlib.suppress(ValueError):
                with_lamp = plan_session(p, seed=0, lamp={"alpha_deg": 90})
            out.append(
                {
                    "estimated_s_with_lamp": with_lamp and with_lamp.total_with_cooling_seconds,
                    "id": p.id,
                    "title": p.title,
                    "run_count": p.n_runs,
                    "estimated_s": plan.total_with_cooling_seconds,
                    "needs_lamp": p.needs_lamp,
                    # Power fraction the preset uses when the request has no lamp.
                    "lamp_power": p.lamp["power"] if p.lamp else None,
                    # Panel B angle of each block; None for a single panel.
                    "block_angles": None
                    if p.blocks[0].b_angle is None
                    else [b.b_angle for b in p.blocks],
                    "by_angle": p.by_angle,
                    "passes": ANGLE_PASSES_DEFAULT if p.by_angle else None,
                }
            )
        return out

    @app.get("/api/protocols/{protocol_id}/estimate")
    def get_estimate(
        protocol_id: str,
        b_angles: Annotated[list[int] | None, Query()] = None,
        passes: int | None = None,
        use_lamp: bool = True,
        two_peak_angle: int | None = None,
    ) -> dict:
        """Size and time of a plan for the typed angles and passes."""
        try:
            protocol = get_protocol(protocol_id)
            plan = plan_session(
                protocol,
                seed=0,
                b_angles=None if b_angles is None else tuple(b_angles),
                passes=passes,
                two_peak_angle=two_peak_angle,
                lamp={"alpha_deg": 90} if use_lamp or protocol.needs_lamp else None,
            )
        except KeyError as exc:
            raise HTTPException(400, str(exc.args[0])) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {
            "run_count": plan.counts()["run"],
            "sweep_count": plan.counts()["sweep"],
            "estimated_s": plan.total_with_cooling_seconds,
        }

    @app.post("/api/sessions/from-protocol")
    def post_session_from_protocol(body: _FromProtocolRequest) -> dict:
        try:
            protocol = get_protocol(body.protocol_id)
        except KeyError as exc:
            raise HTTPException(400, str(exc.args[0])) from None
        if body.dimmed and not protocol.by_angle:
            raise HTTPException(400, "dimmed is only for an angle campaign")
        seed = body.seed if body.seed is not None else random.SystemRandom().randrange(1, 2**31)
        lamp_opt = body.lamp.model_dump(exclude_none=True) if body.lamp else None
        if lamp_opt is None and protocol.lamp is not None:
            # The preset level, or the server cap when that one is lower.
            power = protocol.lamp["power"]
            lamp_opt = {"power": power if lamp is None else min(power, lamp.max_power)}
        # Refuse here, or every lamp item of the session pauses on the cap later.
        # Scenario fractions are at most 1, so the base level bounds them all.
        if lamp is not None and body.lamp is not None:
            try:
                checked_power(body.lamp.power, body.lamp.alpha_deg, lamp.max_power)
            except LampError as exc:
                raise HTTPException(exc.status_code, exc.detail) from exc
        positions, _ = load_positions()
        try:
            plan = plan_session(
                protocol,
                seed=seed,
                b_angles=tuple(body.b_angles) if body.b_angles is not None else None,
                lamp=lamp_opt,
                passes=body.passes,
                positions=positions,
                two_peak_angle=body.two_peak_angle,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        problems = plan.lamp_problems()
        if problems:
            raise HTTPException(422, "lamp limits: " + "; ".join(problems))
        title = (body.title or session_title(protocol, body.two_peak_angle)).strip()
        if not title or len(title) > _SESSION_TITLE_MAX_LEN:
            raise HTTPException(400, "title must be 1 to 200 characters")
        template_id = (
            "single-panel-characterization"
            if len(protocol.blocks) == 1 and protocol.id == "single-panel"
            else "full-setup-characterization"
        )
        template = get_template(template_id)
        fields = dict(body.fields)
        if body.operator:
            fields.setdefault("operator", body.operator)
        fields = {**dict.fromkeys(SETUP_FACT_KEYS, ""), **fields}
        known = {fd.key for fd in template.field_defs} | set(SETUP_FACT_KEYS)
        # The form shows what is stored, so the old facts go in now and never over a later edit.
        last = last_facts(protocol)
        if last:
            for key, value in last["fields"].items():
                if key in known and key not in body.fields:
                    fields[key] = value
        for key, value in fields.items():
            if key not in known:
                raise HTTPException(400, f"unknown field {key!r}")
            if len(value) > _SESSION_FIELD_VALUE_MAX_LEN:
                raise HTTPException(400, f"field {key!r} is too long")
        record = session_library.create(template, title, fields=fields)
        record = replace(
            record,
            protocol_id=protocol.id,
            plan=plan.to_dict(),
            distance_cm=body.distance_cm,
            positions=positions if any(i.b_angle is not None for i in plan.items) else None,
            dimmed=body.dimmed,
        )
        session_library.update(record)
        return {**record.to_dict(), "setup_items": setup_items(protocol)}

    @app.get("/api/sessions/{session_id}/setup-items")
    def get_setup_items(session_id: str) -> list[dict]:
        record = load_session_http(session_id)
        if not record.protocol_id:
            raise HTTPException(404, "this session has no protocol")
        try:
            return setup_items(get_protocol(record.protocol_id))
        except KeyError as exc:
            raise HTTPException(404, str(exc.args[0])) from None

    @app.get("/api/setup-checks")
    def get_setup_checks(session_id: str | None = None, protocol_id: str | None = None) -> dict:
        """What the server read by itself, and what only the operator knows."""
        record = load_session_http(session_id) if session_id else None
        wanted = record.protocol_id if record else protocol_id
        if not wanted:
            raise HTTPException(404 if record else 400, "no protocol")
        try:
            protocol = get_protocol(wanted)
        except KeyError as exc:
            raise HTTPException(404, str(exc.args[0])) from None
        needs_lamp = uses_lamp(record) if record else protocol.needs_lamp
        return {
            "auto": auto_checks(
                protocol,
                needs_lamp=needs_lamp,
                link=cache.snapshot().link,
                lamp=lamp.snapshot() if lamp is not None else None,
                config=config_cache.snapshot() if config_cache is not None else None,
                record=record,
            ),
            "operator": operator_items(protocol, record, needs_lamp=needs_lamp),
            "last": last_facts(protocol, skip_id=session_id),
        }

    @app.get("/api/sessions/{session_id}/light-check")
    def get_light_check(session_id: str) -> dict:
        return light_check(load_session_http(session_id))

    @app.get("/api/sessions/{session_id}/auto")
    def get_auto(session_id: str) -> dict:
        snap = runner.snapshot()
        if snap.get("session_id") == session_id:
            return snap
        record = load_session_http(session_id)
        return {
            "state": "idle",
            "session_id": session_id,
            "has_plan": bool(record.plan),
            "results": {k: v.get("status") for k, v in record.results.items()},
            "message": "Press Start to begin." if record.plan else "This session has no plan.",
        }

    def load_session_http(session_id: str):
        try:
            return session_library.load(_session_path(session_id))
        except ValueError as exc:
            raise HTTPException(500, str(exc)) from exc

    def check_current(session_id: str) -> None:
        if runner.snapshot().get("session_id") != session_id:
            raise HTTPException(409, "no automatic session is running for this session")

    def record_ranges(session_id: str) -> None:
        """Store the ranges in use, not the template default. A demo has no board."""
        if demo or config_cache is None:
            return
        with patch_lock:
            record = session_library.load(_session_path(session_id))
            if "adc_range" in record.fields:
                fields = {**record.fields, "adc_range": range_text(config_cache.snapshot())}
                session_library.update(replace(record, fields=fields))

    @app.post("/api/sessions/{session_id}/auto/start")
    def post_auto_start(session_id: str) -> dict:
        _session_path(session_id)
        out = guard(lambda: runner.start(session_id))
        record_ranges(session_id)
        return out

    @app.post("/api/sessions/{session_id}/auto/continue")
    def post_auto_continue(session_id: str) -> dict:
        check_current(session_id)
        return guard(runner.continue_)

    @app.post("/api/sessions/{session_id}/auto/retry")
    def post_auto_retry(session_id: str) -> dict:
        check_current(session_id)
        return guard(lambda: runner.decide("retry"))

    @app.post("/api/sessions/{session_id}/auto/skip")
    def post_auto_skip(session_id: str) -> dict:
        check_current(session_id)
        return guard(lambda: runner.decide("skip"))

    @app.post("/api/sessions/{session_id}/auto/abort")
    def post_auto_abort(session_id: str) -> dict:
        check_current(session_id)
        return guard(runner.abort)
