"""Read/write `CurveRecord`s to `data/curves/` (or wherever
`MPP_SDK_CURVE_DIR` points), one JSON file per sweep.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .._store import RecordStore
from .record import CurveRecord

_store = RecordStore(
    CurveRecord,
    env_var="MPP_SDK_CURVE_DIR",
    subdir="curves",
    slug_fallback="curve",
    noun="curve",
)


def default_dir() -> Path:
    """`data/curves/` under the repo root, overridable via
    `MPP_SDK_CURVE_DIR` (tests use this to avoid touching the real
    directory)."""
    return _store.default_dir()


def save(record: CurveRecord, directory: Path | None = None) -> Path:
    """Write `record` as `{captured_at}-{slug(label)}.json`. On a filename
    collision (two saves in the same second), append `-2`, `-3`, ... rather
    than overwriting - a captured measurement is never silently lost.

    The write is atomic and never overwrites (see `mpp_sdk._files.write_new`):
    the server handles each request on its own thread, so two saves in the
    same second must not race into one file, and a power cut must not leave
    a truncated record."""
    stem = _store.slug(record.label)
    if not (record.title or "").strip():
        stem = f"{record.captured_at.strftime('%Y%m%dT%H%M%SZ')}-{stem}"
    # A record named by an automatic session already starts with its date and
    # time (mpp_sdk/sessions/naming.py), so its id starts with the session prefix.
    return _store.save_stamped(record, stem, directory)


def load(path: Path) -> CurveRecord:
    """Parse one curve record file. Raises `ValueError` naming the file and
    the offending field on a missing key, a bad type, or an unknown
    `schema` - these files are hand-edited by operators, not just written
    by this code."""
    return _store.load(path)


def delete(path: Path, directory: Path | None = None) -> bool:
    """Delete one curve record file. Returns `True` if a file was removed,
    `False` if it was already gone - a delete is idempotent, since a UI
    button firing twice (or acting on a listing that's gone stale) must not
    surface as a hard error.

    Refuses to delete anything outside `directory` (default `default_dir()`)
    and raises `ValueError` if `path` resolves outside it. The API layer
    maps an untrusted URL id to a path through this same directory, and a
    bug there must not turn into an arbitrary-file delete."""
    return _store.delete(path, directory)


def load_all(directory: Path | None = None) -> list[CurveRecord]:
    """Load every `*.json` record in `directory` (default `default_dir()`).
    A file that fails to parse raises rather than being skipped - a
    silently-dropped curve is worse than a loud error."""
    return _store.load_all(directory)


def group_by_measurement(records: list[CurveRecord]) -> dict[str, list[CurveRecord]]:
    """Bucket `records` by `.measurement`, preserving input order within
    each bucket."""
    groups: dict[str, list[CurveRecord]] = defaultdict(list)
    for record in records:
        groups[record.measurement].append(record)
    return dict(groups)
