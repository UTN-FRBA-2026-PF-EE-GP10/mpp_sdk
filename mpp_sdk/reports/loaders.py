"""Load the records a session report needs.

Both loaders return `(session, curves, runs)` with curves and runs keyed by
the file stem, which is the id that `RunRecord.curve_ref` and the session
steps use.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..curves import library as curve_library
from ..curves.record import CurveRecord
from ..runs import library as run_library
from ..runs.record import RunRecord
from ..sessions import library as session_library
from ..sessions.record import SessionRecord
from .tex import ReportError, scrub_paths

_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")

Loaded = tuple[SessionRecord, dict[str, CurveRecord], dict[str, RunRecord]]


def load_from_libraries(session_id: str) -> Loaded:
    """Load a session and its curves and runs from the default libraries.

    Linked items are those named in the session steps plus those stamped with
    the session id. A curve that a run names as its reference is added too.
    """
    if not _ID_RE.fullmatch(session_id):
        raise ReportError(f"invalid session id {session_id!r}")
    session_dir = session_library.default_dir()
    path = session_dir / f"{session_id}.json"
    if not path.is_file():
        raise ReportError(f"session {session_id!r} not found")
    try:
        session = session_library.load(path)
    except ValueError as exc:
        raise ReportError(
            f"session {session_id!r} cannot be read: {scrub_paths(str(exc))}"
        ) from exc

    wanted_curves = {c for s in session.steps for c in s.curve_ids}
    wanted_runs = {r for s in session.steps for r in s.run_ids}
    curves = _load_dir(curve_library.default_dir(), curve_library.load)
    runs = _load_dir(run_library.default_dir(), run_library.load)
    run_sel = {k: v for k, v in runs.items() if k in wanted_runs or v.session_id == session.id}
    wanted_curves |= {c.removesuffix(".json") for r in run_sel.values() if (c := r.curve_ref)}
    curve_sel = {
        k: v for k, v in curves.items() if k in wanted_curves or v.session_id == session.id
    }
    return session, curve_sel, run_sel


def load_from_directory(directory: Path, session: str = "session") -> Loaded:
    """Load a flat folder of `session.json`, `curve_*.json` and `run_*.json`.

    A file is a curve if it has `points`, a run if it has `samples`. The
    session file is the one named `<session>.json`. Other files are ignored.
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise ReportError("the data folder is not a directory")
    session_path = directory / f"{session}.json"
    if not session_path.is_file():
        raise ReportError(f"no session file {session_path.name} in the data folder")
    try:
        record = session_library.load(session_path)
    except ValueError as exc:
        raise ReportError(f"{session_path.name} cannot be read: {scrub_paths(str(exc))}") from exc
    curves: dict[str, CurveRecord] = {}
    runs: dict[str, RunRecord] = {}
    for path in sorted(directory.glob("*.json")):
        if path == session_path:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ReportError(f"{path.name} cannot be read: {scrub_paths(str(exc))}") from exc
        if not isinstance(data, dict):
            continue
        try:
            if "samples" in data:
                runs[path.stem] = RunRecord.from_dict(data)
            elif "points" in data:
                curves[path.stem] = CurveRecord.from_dict(data)
        except ValueError as exc:
            raise ReportError(f"{path.name} cannot be read: {scrub_paths(str(exc))}") from exc
    return record, curves, runs


def _load_dir(directory: Path, load) -> dict:
    """Every readable record of a library, by file stem. Bad files are skipped."""
    out = {}
    if not directory.is_dir():
        return out
    for path in sorted(directory.glob("*.json")):
        try:
            out[path.stem] = load(path)
        except ValueError, OSError:
            continue
    return out
