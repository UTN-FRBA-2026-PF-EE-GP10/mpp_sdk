"""Read/write `SessionRecord`s to `data/sessions/` (or wherever
`MPP_SDK_SESSION_DIR` points), one JSON file per session.

Unlike `mpp_sdk.curves.library`/`mpp_sdk.runs.library`, a session is
mutable - it is filled in step by step over a session, not captured once
and left alone - so this module adds `update`, which overwrites a
session's file in place, atomically.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .._store import RecordStore
from .record import OpenQuestion, SessionRecord, SessionStep, now_utc
from .templates import SessionTemplate

_store = RecordStore(
    SessionRecord,
    env_var="MPP_SDK_SESSION_DIR",
    subdir="sessions",
    slug_fallback="session",
    noun="session",
    id_from_stem=True,
)


def default_dir() -> Path:
    """`data/sessions/` under the repo root, overridable via
    `MPP_SDK_SESSION_DIR` (tests use this to avoid touching the real
    directory)."""
    return _store.default_dir()


def save(record: SessionRecord, directory: Path | None = None) -> tuple[SessionRecord, Path]:
    """Write `record` as a new file, `{record.id}.json`. `record.id` is
    treated as a *proposed* id: on a collision (two sessions created in
    the same second from the same title) this appends `-2`, `-3`, ... to
    it - same idea as `mpp_sdk.curves.library.save`'s filename suffixing,
    except here the id is also part of the record's own body, so the
    returned record carries the adjusted id, not just the returned path.

    Uses exclusive file creation (`open(..., "x")`), not a
    check-then-write on `Path.exists()`, for the same reason
    `curves.library.save` does: two saves landing in the same second must
    not be able to race each other into overwriting one another's file.
    """
    return _store.save_by_id(record, directory)


def create(
    template: SessionTemplate,
    title: str,
    fields: dict[str, str] | None = None,
    directory: Path | None = None,
    created_at: datetime | None = None,
) -> SessionRecord:
    """Build a new session from `template` and persist it. Field values
    default to each `FieldDef.default` (e.g. the panel model on this
    bench doesn't change often), overridden by `fields` where given.
    Every template step becomes a fresh `todo` `SessionStep` with no
    linked curves/runs yet."""
    created_at = created_at if created_at is not None else now_utc()
    merged_fields = {fd.key: fd.default for fd in template.field_defs}
    if fields:
        merged_fields.update(fields)
    steps = tuple(
        SessionStep(
            id=s.id,
            section=s.section,
            title=s.title,
            instructions=s.instructions,
            kind=s.kind,
            unit=s.unit,
            repeats=s.repeats,
        )
        for s in template.steps
    )
    open_questions = tuple(OpenQuestion(id=q.id, text=q.text) for q in template.open_questions)
    stem = f"{created_at.strftime('%Y%m%dT%H%M%SZ')}-{_store.slug(title)}"
    record = SessionRecord(
        id=stem,
        title=title,
        template_id=template.template_id,
        template_version=template.version,
        setup=template.setup,
        created_at=created_at,
        updated_at=created_at,
        fields=merged_fields,
        steps=steps,
        open_questions=open_questions,
    )
    saved, _path = save(record, directory)
    return saved


def load(path: Path) -> SessionRecord:
    """Parse one session file. Raises `ValueError` naming the file and
    the offending field on a missing key, a bad type, or an unknown
    `schema` - same reasoning as `curves.library.load`/`runs.library.load`:
    these files are hand-editable JSON, not just internal state."""
    return _store.load(path)


def update(record: SessionRecord, directory: Path | None = None) -> Path:
    """Overwrite an existing session's file in place, atomically (a temp
    file in the same directory, then `os.replace`) - a crash mid-write
    must never leave a half-written session behind. `record.id` must
    already name a file (the API layer loads, modifies, then calls this
    with the same record it loaded); a missing file means something
    upstream resolved the wrong id, so this raises rather than silently
    creating one."""
    return _store.update(record, directory)


def delete(path: Path, directory: Path | None = None) -> bool:
    """Delete one session file. Same idempotent, directory-scoped
    behaviour as `curves.library.delete`/`runs.library.delete` - see
    `curves.library.delete`'s docstring for the reasoning. Returns `True`
    if a file was removed, `False` if it was already gone; raises
    `ValueError` if `path` resolves outside `directory` (default
    `default_dir()`)."""
    return _store.delete(path, directory)


def load_all(directory: Path | None = None) -> list[SessionRecord]:
    """Load every `*.json` record in `directory` (default `default_dir()`),
    oldest first (filenames are timestamp-prefixed, so this is
    chronological) - same order as `curves.library.load_all`/
    `runs.library.load_all`. A file that fails to parse raises rather
    than being skipped - a silently-dropped session is worse than a loud
    error."""
    return _store.load_all(directory)
