"""Read/write `RunRecord`s to `data/runs/` (or wherever `MPP_SDK_RUN_DIR`
points), one JSON file per run."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

from .._store import RecordStore
from .record import RunRecord, RunSample

_store = RecordStore(
    RunRecord,
    env_var="MPP_SDK_RUN_DIR",
    subdir="runs",
    slug_fallback="run",
    noun="run",
)


def default_dir() -> Path:
    """`data/runs/` under the repo root, overridable via `MPP_SDK_RUN_DIR`
    (tests use this to avoid touching the real directory)."""
    return _store.default_dir()


def save(record: RunRecord, directory: Path | None = None) -> Path:
    """Write `record` as `{captured_at}-{slug(label)}.json`. Same rules as
    `mpp_sdk.curves.library.save`: atomic, `-2`/`-3`/... suffix on
    collision, never overwrites."""
    stem = _store.slug(record.label)
    if not (record.title or "").strip():
        stem = f"{record.captured_at.strftime('%Y%m%dT%H%M%SZ')}-{stem}"
    # A record named by an automatic session already starts with its date and
    # time (mpp_sdk/sessions/naming.py), so its id starts with the session prefix.
    return _store.save_stamped(record, stem, directory)


def load(path: Path) -> RunRecord:
    """Parse one run record file - same error-reporting philosophy as
    `mpp_sdk.curves.library.load` (named file + field, since these are
    hand-editable JSON, not just internal state)."""
    return _store.load(path)


def delete(path: Path, directory: Path | None = None) -> bool:
    """Delete one run record file. Same idempotent, directory-scoped
    behaviour as `mpp_sdk.curves.library.delete` - see its docstring for
    the reasoning. Returns `True` if a file was removed, `False` if it was
    already gone; raises `ValueError` if `path` resolves outside
    `directory` (default `default_dir()`)."""
    return _store.delete(path, directory)


_INDEX_NAME = ".summary-index"
# Raise when `summarize` changes, so that cached entries are rebuilt.
_INDEX_VERSION = 2


def run_duration_s(samples: tuple[RunSample, ...]) -> float:
    """Span between the first and last sample, 0.0 for a run with fewer than two."""
    return samples[-1].t - samples[0].t if len(samples) >= 2 else 0.0


def end_power_w(samples: tuple[RunSample, ...]) -> float | None:
    """Mean power of the tail of a run, the numerator of the report's steady-state
    efficiency (`mpp_sdk.metrics.final_efficiency`). None without finite samples."""
    # Imported here: `mpp_sdk.reports` imports this module.
    from ..reports.analysis import tail_length

    if not samples:
        return None
    tail = samples[-tail_length(len(samples)) :]
    power = sum(s.voltage * s.current for s in tail) / len(tail)
    return power if math.isfinite(power) else None


def summarize(record: RunRecord) -> dict:
    """The fields a run listing shows, without the sample arrays."""
    samples = record.samples
    return {
        "captured_at": record.captured_at.isoformat(),
        "label": record.label,
        "algorithm": record.algorithm,
        "n_samples": len(samples),
        "duration_s": run_duration_s(samples),
        "aborted": record.aborted,
        "curve_ref": record.curve_ref,
        "notes": record.notes,
        "source": record.source,
        "session_id": record.session_id,
        "title": record.title,
        "power_w": end_power_w(samples),
    }


def _read_index(directory: Path) -> dict:
    try:
        data = json.loads((directory / _INDEX_NAME).read_text())
    except OSError, ValueError:
        return {}
    if not isinstance(data, dict) or data.get("version") != _INDEX_VERSION:
        return {}
    runs = data.get("runs")
    return runs if isinstance(runs, dict) else {}


def _write_index(directory: Path, index: dict) -> None:
    # Only a cache: a failed write just means the next listing rebuilds it.
    tmp = directory / f"{_INDEX_NAME}.tmp"
    try:
        tmp.write_text(json.dumps({"version": _INDEX_VERSION, "runs": index}))
        os.replace(tmp, directory / _INDEX_NAME)
    except OSError:
        pass


def list_summaries(directory: Path | None = None) -> list[tuple[Path, dict | str]]:
    """One `(path, summary)` per run file, sorted by name. The summary
    comes from a sidecar index when the file's mtime and size still match;
    otherwise the full file is parsed and the index refreshed. A file that
    cannot be parsed gives its error message instead of a summary."""
    directory = directory if directory is not None else default_dir()
    if not directory.exists():
        return []
    index = _read_index(directory)
    fresh: dict = {}
    out: list[tuple[Path, dict | str]] = []
    for path in sorted(directory.glob("*.json")):
        try:
            st = path.stat()
        except OSError as exc:
            out.append((path, str(exc)))
            continue
        cached = index.get(path.name)
        if (
            isinstance(cached, dict)
            and cached.get("mtime_ns") == st.st_mtime_ns
            and cached.get("size") == st.st_size
            and isinstance(cached.get("summary"), dict)
        ):
            fresh[path.name] = cached
            out.append((path, cached["summary"]))
            continue
        try:
            summary = summarize(load(path))
        except ValueError as exc:
            out.append((path, str(exc)))
            continue
        fresh[path.name] = {"mtime_ns": st.st_mtime_ns, "size": st.st_size, "summary": summary}
        out.append((path, summary))
    if fresh != index:
        _write_index(directory, fresh)
    return out


def load_all(directory: Path | None = None) -> list[RunRecord]:
    return _store.load_all(directory)
