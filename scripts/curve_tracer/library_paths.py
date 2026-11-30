"""Resolve URL-supplied ids to library files, and the helpers every
library route shares."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from fastapi import HTTPException

from mpp_sdk.curves import library as curve_library
from mpp_sdk.panels import library as panel_library
from mpp_sdk.runs import library as run_library
from mpp_sdk.sessions import library as session_library
from scripts.curve_tracer.limits import (
    _CURVE_ID_RE,
    _PANEL_ID_RE,
    _RUN_ID_RE,
    _SESSION_ID_RE,
)


def _library_file(kind: str, item_id: str, id_re: re.Pattern[str], directory: Path) -> Path:
    """Resolve a URL-supplied id to a file inside a library directory, or
    raise the appropriate HTTPException. Checks the directory containment
    as well as the id's shape - belt and braces, and never a filesystem
    path taken directly from the URL."""
    if not id_re.fullmatch(item_id):
        raise HTTPException(status_code=400, detail=f"invalid {kind} id")
    path = (directory / f"{item_id}.json").resolve()
    if directory.resolve() not in path.parents:
        raise HTTPException(status_code=400, detail=f"invalid {kind} id")
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"{kind} not found")
    return path


def _run_path(run_id: str) -> Path:
    return _library_file("run", run_id, _RUN_ID_RE, run_library.default_dir())


def _curve_path(curve_id: str) -> Path:
    return _library_file("curve", curve_id, _CURVE_ID_RE, curve_library.default_dir())


def _session_path(session_id: str) -> Path:
    return _library_file("session", session_id, _SESSION_ID_RE, session_library.default_dir())


def _panel_path(panel_id: str) -> Path:
    return _library_file("panel", panel_id, _PANEL_ID_RE, panel_library.default_dir())


def _list_library(
    directory: Path, to_entry: Callable[[Path], dict], *, reverse: bool = False
) -> list[dict]:
    """List every `*.json` in a library directory. A hand-edited file that
    fails to load becomes an error entry instead of taking the whole
    listing down."""
    paths = sorted(directory.glob("*.json"), reverse=reverse) if directory.exists() else []
    entries = []
    for path in paths:
        try:
            entries.append(to_entry(path))
        except ValueError as exc:
            entries.append({"id": path.stem, "path": str(path), "error": str(exc)})
    return entries


def _validate_active_session_id(session_id: str | None) -> None:
    """Validates a client-supplied "active session" id (POST /api/save-curve,
    POST /api/runs/start) the same way `_session_path` validates a URL id -
    same regex, same directory-containment check, same existence check -
    and raises the same HTTPException on failure. `None` (no active session
    on the client) is always fine. Never returns a path: the id is only
    ever stamped verbatim onto the saved record, never used to build one."""
    if session_id is not None:
        _session_path(session_id)


def _delete_batch(
    ids: list[str], path_for: Callable[[str], Path], delete: Callable[[Path], None]
) -> dict:
    """Shared by the curves and runs batch-delete routes below: resolve
    and delete each id independently, so one bad id (mistyped, already
    removed, a stale selection) does not abort the rest of the batch -
    the workbench's batch-delete button needs to say which ones failed
    and keep the rest of the request going, not fail atomically.

    `path_for` is `_curve_path` or `_run_path`, reused unchanged so a
    batch delete is held to exactly the same id-validation and
    directory-containment rules as the single-item DELETE route above -
    never a filesystem path taken directly from the request body."""
    deleted: list[str] = []
    failed: list[dict] = []
    # dict.fromkeys drops repeats in order: a repeated id would otherwise
    # report "not found" for a file this same request just removed.
    for item_id in dict.fromkeys(ids):
        try:
            path = path_for(item_id)
            delete(path)
        except HTTPException as exc:
            failed.append({"id": item_id, "error": str(exc.detail)})
        except OSError as exc:
            # A permission or disk error on one file must not end the batch
            # with a 500 that also skips every id after it.
            failed.append({"id": item_id, "error": f"could not delete: {exc.strerror or exc}"})
        else:
            deleted.append(item_id)
    return {"deleted": deleted, "failed": failed}
