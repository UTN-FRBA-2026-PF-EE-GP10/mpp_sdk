"""Routes for session templates and bench session checklists."""

from __future__ import annotations

import io
import math
import tempfile
import threading
import zipfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response

from mpp_sdk.reports import ReportError, TexNotFoundError, build_session_report, load_from_libraries
from mpp_sdk.sessions import STEP_STATUSES
from mpp_sdk.sessions import library as session_library
from mpp_sdk.sessions import list_templates as list_session_templates
from mpp_sdk.sessions.export import BundleError, export_session_bundle
from mpp_sdk.sessions.record import now_utc as sessions_now_utc
from scripts.curve_tracer.library_paths import _list_library, _session_path
from scripts.curve_tracer.limits import (
    _SESSION_FIELD_VALUE_MAX_LEN,
    _SESSION_NOTES_MAX_LEN,
    _SESSION_TITLE_MAX_LEN,
)
from scripts.curve_tracer.models import _CreateSessionRequest, _PatchSessionRequest
from scripts.curve_tracer.results_summary import results_summary

_REPORT_LOCK = threading.Lock()  # one TeX build at a time


def _session_summary(path: Path) -> dict:
    r = session_library.load(path)
    summary = {
        "id": r.id,
        "title": r.title,
        "template_id": r.template_id,
        "setup": r.setup,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
        "n_steps": r.n_steps,
        "n_done": r.n_done,
        "n_failed": r.n_failed,
    }
    # Progress of an automatic session, so the UI can offer to resume it.
    items = (r.plan or {}).get("items") or []
    states = [r.results.get(i["id"], {}).get("status") for i in items]
    if any(s in ("done", "skipped", "failed") for s in states):
        summary["auto"] = {
            "done": states.count("done"),
            "total": len(states),
            # The count of the Measure page: measurements only.
            "runs_done": sum(
                s in ("done", "skipped")
                for i, s in zip(items, states, strict=True)
                if i.get("kind") == "run"
            ),
            "runs_total": sum(i.get("kind") == "run" for i in items),
            "complete": all(s in ("done", "skipped") for s in states),
        }
    return summary


def register_session_routes(
    app: FastAPI, patch_lock: threading.Lock, get_session_template: Callable
) -> None:
    @app.get("/api/session-templates")
    def get_session_templates() -> list[dict]:
        return [
            {
                "template_id": t.template_id,
                "version": t.version,
                "title": t.title,
                "setup": t.setup,
                "n_steps": t.n_steps,
            }
            for t in list_session_templates()
        ]

    @app.get("/api/session-templates/{template_id}")
    def get_session_template_route(template_id: str) -> dict:
        try:
            template = get_session_template(template_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="template not found") from None
        return template.to_dict()

    @app.get("/api/sessions")
    def get_sessions() -> list[dict]:
        """List saved sessions, summary only, newest first - a session's
        filename is timestamp-prefixed (see mpp_sdk.sessions.library.save),
        so a reverse filename sort is a reverse chronological sort."""
        return _list_library(session_library.default_dir(), _session_summary, reverse=True)

    def _check_field_lengths(fields: dict[str, str]) -> None:
        for key, value in fields.items():
            if len(value) > _SESSION_FIELD_VALUE_MAX_LEN:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"field {key!r} must be at most {_SESSION_FIELD_VALUE_MAX_LEN} characters"
                    ),
                )

    def _check_field_keys(fields: dict[str, str], known: set[str]) -> None:
        # The template decides which setup fields exist, so the session
        # view can show them all as one fixed table.
        unknown = sorted(set(fields) - known)
        if unknown:
            raise HTTPException(status_code=400, detail=f"unknown field {unknown[0]!r}")

    def _readonly_field_keys(template_id: str) -> set[str]:
        # Data-driven, not a regex on the key name: a template's own
        # FieldDef.readonly says which fields it snapshots (panel model
        # Voc/Isc/Vmp/Imp today), so a future snapshot field is protected
        # by declaring it there, not by a pattern match here that could
        # miss it. Falls back to "nothing is read-only" for a session
        # whose template was since removed - the field-existence check
        # above already covers that session, this one is only extra
        # protection on top for a template that still exists.
        try:
            template = get_session_template(template_id)
        except KeyError:
            return set()
        return {fd.key for fd in template.field_defs if fd.readonly}

    def _check_no_readonly_fields(fields: dict[str, str], readonly_keys: set[str]) -> None:
        # This is what actually enforces "a session snapshots a panel
        # model's values, it does not track them live" - the frontend
        # only disables the input; without this check here, any other
        # client could still PATCH a snapshotted field back to life (see
        # patch_panel's docstring for the guarantee this backs).
        locked = sorted(set(fields) & readonly_keys)
        if locked:
            raise HTTPException(status_code=400, detail=f"field {locked[0]!r} is read-only")

    @app.post("/api/sessions")
    def post_create_session(body: _CreateSessionRequest) -> dict:
        if not body.title.strip():
            raise HTTPException(status_code=400, detail="title must not be empty")
        if len(body.title) > _SESSION_TITLE_MAX_LEN:
            raise HTTPException(
                status_code=400,
                detail=f"title must be at most {_SESSION_TITLE_MAX_LEN} characters",
            )
        try:
            template = get_session_template(body.template_id)
        except KeyError:
            raise HTTPException(
                status_code=400, detail=f"unknown template {body.template_id!r}"
            ) from None
        fields = body.fields or {}
        _check_field_lengths(fields)
        _check_field_keys(fields, {fd.key for fd in template.field_defs})
        record = session_library.create(template, body.title, fields=fields)
        return record.to_dict()

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str) -> dict:
        path = _session_path(session_id)
        try:
            r = session_library.load(path)
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return r.to_dict()

    @app.get("/api/sessions/{session_id}/summary")
    def get_session_results(session_id: str) -> dict:
        _session_path(session_id)
        try:
            return results_summary(*load_from_libraries(session_id))
        except ReportError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get("/api/sessions/{session_id}/report.pdf")
    def get_session_report(session_id: str) -> Response:
        # Plain def: the TeX build blocks for seconds, so FastAPI runs it in the threadpool.
        _session_path(session_id)
        with _REPORT_LOCK, tempfile.TemporaryDirectory() as tmp:
            try:
                session, curves, runs = load_from_libraries(session_id)
                out = build_session_report(session, curves, runs, Path(tmp) / "report.pdf")
            except TexNotFoundError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            except ReportError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            data = out.read_bytes()
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{session_id}_report.pdf"'},
        )

    @app.get("/api/sessions/{session_id}/bundle.zip")
    def get_session_bundle(session_id: str) -> Response:
        # Plain def: it reads the whole library and scans every file.
        _session_path(session_id)
        with tempfile.TemporaryDirectory() as tmp:
            try:
                session, curves, runs = load_from_libraries(session_id)
                out = export_session_bundle(
                    session, curves, runs, Path(tmp) / "session_bundle", name="session"
                )
            except BundleError as exc:
                # The message names files and patterns, never the private text.
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except ReportError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                for path in sorted(out.iterdir()):
                    zf.write(path, f"session_bundle/{path.name}")
        return Response(
            content=buf.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="session_bundle.zip"'},
        )

    @app.patch("/api/sessions/{session_id}")
    def patch_session(session_id: str, body: _PatchSessionRequest) -> dict:
        with patch_lock:
            return _patch_session(session_id, body)

    def _patch_session(session_id: str, body: _PatchSessionRequest) -> dict:
        """Partial update: only the fields given in the body change.
        `updated_at` is always stamped here, server-side - never taken
        from the request, so a client can't backdate or freeze it.
        Written through `session_library.update`, which replaces the file
        atomically (temp file + `os.replace`)."""
        path = _session_path(session_id)
        try:
            r = session_library.load(path)
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        title = r.title
        if body.title is not None:
            if not body.title.strip():
                raise HTTPException(status_code=400, detail="title must not be empty")
            if len(body.title) > _SESSION_TITLE_MAX_LEN:
                raise HTTPException(
                    status_code=400,
                    detail=f"title must be at most {_SESSION_TITLE_MAX_LEN} characters",
                )
            title = body.title

        fields = dict(r.fields)
        if body.fields is not None:
            _check_field_lengths(body.fields)
            _check_field_keys(body.fields, set(r.fields))
            _check_no_readonly_fields(body.fields, _readonly_field_keys(r.template_id))
            fields.update(body.fields)

        steps = list(r.steps)
        if body.steps is not None:
            seen_step_ids: set[str] = set()
            for step_patch in body.steps:
                if step_patch.id in seen_step_ids:
                    raise HTTPException(
                        status_code=400, detail=f"duplicate step id {step_patch.id!r} in patch"
                    )
                seen_step_ids.add(step_patch.id)
                idx = next((i for i, s in enumerate(steps) if s.id == step_patch.id), None)
                if idx is None:
                    raise HTTPException(
                        status_code=400, detail=f"unknown step id {step_patch.id!r}"
                    )
                changes: dict = {}
                if step_patch.status is not None:
                    if step_patch.status not in STEP_STATUSES:
                        raise HTTPException(
                            status_code=400,
                            detail=f"status must be one of {STEP_STATUSES}",
                        )
                    changes["status"] = step_patch.status
                if step_patch.value is not None:
                    # NaN and infinity would be written as bare tokens that
                    # strict JSON readers (a browser, a session file) reject.
                    if isinstance(step_patch.value, float) and not math.isfinite(step_patch.value):
                        raise HTTPException(status_code=400, detail="value must be finite")
                    if (
                        isinstance(step_patch.value, str)
                        and len(step_patch.value) > _SESSION_NOTES_MAX_LEN
                    ):
                        raise HTTPException(
                            status_code=400,
                            detail=f"value must be at most {_SESSION_NOTES_MAX_LEN} characters",
                        )
                    changes["value"] = step_patch.value
                if step_patch.notes is not None:
                    if len(step_patch.notes) > _SESSION_NOTES_MAX_LEN:
                        raise HTTPException(
                            status_code=400,
                            detail=f"notes must be at most {_SESSION_NOTES_MAX_LEN} characters",
                        )
                    changes["notes"] = step_patch.notes
                steps[idx] = replace(steps[idx], **changes)

        open_questions = list(r.open_questions)
        if body.open_questions is not None:
            seen_question_ids: set[str] = set()
            for q_patch in body.open_questions:
                if q_patch.id in seen_question_ids:
                    raise HTTPException(
                        status_code=400,
                        detail=f"duplicate open question id {q_patch.id!r} in patch",
                    )
                seen_question_ids.add(q_patch.id)
                idx = next((i for i, q in enumerate(open_questions) if q.id == q_patch.id), None)
                if idx is None:
                    raise HTTPException(
                        status_code=400, detail=f"unknown open question id {q_patch.id!r}"
                    )
                if len(q_patch.answer) > _SESSION_NOTES_MAX_LEN:
                    raise HTTPException(
                        status_code=400,
                        detail=f"answer must be at most {_SESSION_NOTES_MAX_LEN} characters",
                    )
                open_questions[idx] = replace(open_questions[idx], answer=q_patch.answer)

        updated = replace(
            r,
            title=title,
            fields=fields,
            steps=tuple(steps),
            open_questions=tuple(open_questions),
            updated_at=sessions_now_utc(),
        )
        session_library.update(updated)
        return updated.to_dict()

    @app.delete("/api/sessions/{session_id}", status_code=204, response_class=Response)
    def delete_session(session_id: str) -> Response:
        session_library.delete(_session_path(session_id))
        return Response(status_code=204)
