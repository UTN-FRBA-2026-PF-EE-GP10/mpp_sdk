"""One generic on-disk store shared by the record libraries (curves, runs,
sessions, panels): a directory of one JSON file per record."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from ._files import read_json_object, sync_directory, write_new

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SLUG_MAX_LEN = 40


def _dump(record: Any) -> str:
    return json.dumps(record.to_dict(), indent=2, allow_nan=False) + "\n"


class RecordStore[R]:
    """File-backed store for one record class.

    `id_from_stem` makes the file name the record's identity on load, for
    libraries whose `update` writes to `{id}.json`. `validate_on_update`
    calls `record.validate()` before an overwrite.
    """

    def __init__(
        self,
        record_cls: type[R],
        *,
        env_var: str,
        subdir: str,
        slug_fallback: str,
        noun: str,
        id_from_stem: bool = False,
        validate_on_update: bool = False,
    ) -> None:
        self.record_cls = record_cls
        self.env_var = env_var
        self.subdir = subdir
        self.slug_fallback = slug_fallback
        self.noun = noun
        self.id_from_stem = id_from_stem
        self.validate_on_update = validate_on_update

    def default_dir(self) -> Path:
        override = os.environ.get(self.env_var)
        if override:
            return Path(override)
        return _REPO_ROOT / "data" / self.subdir

    def _dir(self, directory: Path | None) -> Path:
        return directory if directory is not None else self.default_dir()

    def slug(self, label: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
        return slug[:_SLUG_MAX_LEN].rstrip("-") or self.slug_fallback

    def save_stamped(self, record: Any, stem: str, directory: Path | None = None) -> Path:
        """Atomic write that never overwrites; `-2`, `-3`, ... on collision."""
        return write_new(self._dir(directory), stem, _dump(record))

    def save_by_id(self, record: Any, directory: Path | None = None) -> tuple[R, Path]:
        """Write `{record.id}.json`, suffixing the id on collision. The id is
        part of the body, so the returned record carries the adjusted id.
        As `write_new`: the file appears complete or not at all, and two racing
        saves cannot overwrite each other."""
        directory = self._dir(directory)
        directory.mkdir(parents=True, exist_ok=True)
        base_id = record.id
        suffix = 0
        while True:
            new_id = base_id if suffix == 0 else f"{base_id}-{suffix + 1}"
            candidate = record if new_id == record.id else dataclasses.replace(record, id=new_id)
            path = directory / f"{new_id}.json"
            fd, tmp_name = tempfile.mkstemp(dir=directory, prefix=f".{new_id}-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(_dump(candidate))
                    f.flush()
                    os.fsync(f.fileno())
                os.link(tmp_name, path)
            except FileExistsError:
                suffix += 1
                continue
            finally:
                Path(tmp_name).unlink(missing_ok=True)
            sync_directory(directory)
            return candidate, path

    def load(self, path: Path) -> R:
        data = read_json_object(path)
        try:
            record = self.record_cls.from_dict(data)  # type: ignore[attr-defined]
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        # A copied or renamed file keeps the old id in its body, and an
        # update would then overwrite the original file.
        if self.id_from_stem and record.id != path.stem:  # type: ignore[attr-defined]
            record = dataclasses.replace(record, id=path.stem)  # type: ignore[type-var]
        return record

    def load_all(self, directory: Path | None = None) -> list[R]:
        directory = self._dir(directory)
        if not directory.exists():
            return []
        return [self.load(path) for path in sorted(directory.glob("*.json"))]

    def update(self, record: Any, directory: Path | None = None) -> Path:
        """Overwrite an existing record's file atomically. A missing file
        means the caller resolved the wrong id, so it raises."""
        directory = self._dir(directory)
        path = directory / f"{record.id}.json"
        if not path.exists():
            raise FileNotFoundError(f"{path}: no such {self.noun} to update")
        if self.validate_on_update:
            record.validate()
        body = _dump(record)
        fd, tmp_name = tempfile.mkstemp(dir=directory, prefix=f".{record.id}-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(body)
                # Without this a power cut can leave an empty file under the real name.
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, path)
            sync_directory(directory)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp_name)
            raise
        return path

    def delete(self, path: Path, directory: Path | None = None) -> bool:
        """Idempotent delete, refused outside `directory`."""
        directory = self._dir(directory)
        resolved_path = path.resolve()
        if directory.resolve() not in resolved_path.parents:
            raise ValueError(f"{path}: refusing to delete outside {directory}")
        try:
            resolved_path.unlink()
        except FileNotFoundError:
            return False
        return True
