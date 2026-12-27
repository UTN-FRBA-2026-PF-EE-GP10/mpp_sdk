"""The four record libraries share one `RecordStore`. These tests run the
same behaviour checks through each library's public wrappers, so the
wrappers cannot drift apart. Pure stdlib, `tmp_path` only.
"""

import json
import os
import stat
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from mpp_sdk.curves import CurveRecord, PanelSetup
from mpp_sdk.curves import library as curve_lib
from mpp_sdk.panels import PanelModelRecord
from mpp_sdk.panels import library as panel_lib
from mpp_sdk.runs import RunRecord, RunSample
from mpp_sdk.runs import library as run_lib
from mpp_sdk.sessions import SessionRecord, list_templates
from mpp_sdk.sessions import library as session_lib

_AT = datetime(2026, 9, 8, 21, 14, 3, tzinfo=UTC)


def _curve(label="bench check"):
    return CurveRecord(
        captured_at=_AT,
        label=label,
        measurement="baseline",
        panels=(PanelSetup(id="A", tilt_deg=0),),
        points=((21.0, 0.01), (18.0, 0.2)),
    )


def _run(label="bench check"):
    samples = (RunSample(t=0.0, voltage=20.0, current=0.05, duty=0.5),)
    return RunRecord(
        captured_at=_AT,
        label=label,
        algorithm="P&O",
        samples=samples,
        curve_ref="x.json",
        aborted=False,
        notes="",
    )


def _session(label="bench check"):
    return SessionRecord(
        id=f"20260908T211403Z-{label.replace(' ', '-')}",
        title=label,
        template_id="t",
        template_version=1,
        setup="single",
        created_at=_AT,
        updated_at=_AT,
        fields={},
        steps=(),
        open_questions=(),
    )


def _panel(label="bench check"):
    return PanelModelRecord(id=label.replace(" ", "-"), name=label)


def _wrap(lib, make, kind, env, tuple_save, updatable):
    def save(record, directory):
        out = lib.save(record, directory)
        return out[1] if tuple_save else out

    return SimpleNamespace(lib=lib, make=make, kind=kind, env=env, save=save, updatable=updatable)


_CASES = {
    "curves": _wrap(curve_lib, _curve, "curves", "MPP_SDK_CURVE_DIR", False, False),
    "runs": _wrap(run_lib, _run, "runs", "MPP_SDK_RUN_DIR", False, False),
    "sessions": _wrap(session_lib, _session, "sessions", "MPP_SDK_SESSION_DIR", True, True),
    "panels": _wrap(panel_lib, _panel, "panels", "MPP_SDK_PANEL_DIR", True, True),
}


@pytest.fixture(params=list(_CASES))
def case(request):
    return _CASES[request.param]


def test_default_dir_env_override_and_repo_default(case, monkeypatch, tmp_path):
    monkeypatch.setenv(case.env, str(tmp_path))
    assert case.lib.default_dir() == tmp_path
    monkeypatch.delenv(case.env)
    default = case.lib.default_dir()
    assert default.name == case.kind and default.parent.name == "data"


def test_save_load_round_trip(case, tmp_path):
    record = case.make()
    path = case.save(record, tmp_path)
    assert path.parent == tmp_path and path.suffix == ".json"
    assert case.lib.load(path) == record
    assert list(tmp_path.iterdir()) == [path]


def test_save_creates_missing_directory(case, tmp_path):
    path = case.save(case.make(), tmp_path / "nested" / "dir")
    assert path.exists()


def test_save_collision_suffixes_and_never_overwrites(case, tmp_path):
    first = case.save(case.make(), tmp_path)
    original = first.read_bytes()
    second = case.save(case.make(), tmp_path)
    third = case.save(case.make(), tmp_path)
    assert first.stem != second.stem
    assert second.stem == f"{first.stem}-2"
    assert third.stem == f"{first.stem}-3"
    assert len(list(tmp_path.glob("*.json"))) == 3
    assert first.read_bytes() == original


def test_slug_is_clean_bounded_and_has_fallback(case):
    store = case.lib._store
    assert store.slug("Both Panels, flat!") == "both-panels-flat"
    assert len(store.slug("x" * 100)) == 40
    assert store.slug("???") == store.slug_fallback
    assert store.slug("!!x") == "x"
    assert store.slug("x!!") == "x"
    assert store.slug("--") == store.slug_fallback


def test_load_all_sorted_and_empty_when_directory_missing(case, tmp_path):
    assert case.lib.load_all(tmp_path / "absent") == []
    # Created in reverse name order, so an unsorted glob would not match.
    for stem, label in (("zz", "z label"), ("mm", "m label"), ("aa", "a label")):
        case.save(case.make(label), tmp_path).rename(tmp_path / f"{stem}.json")
    files = sorted(tmp_path.glob("*.json"))
    assert [p.stem for p in files] == ["aa", "mm", "zz"]
    assert case.lib.load_all(tmp_path) == [case.lib.load(p) for p in files]


def test_load_missing_file_raises(case, tmp_path):
    with pytest.raises(FileNotFoundError):
        case.lib.load(tmp_path / "nope.json")


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("{not json", "not valid JSON"),
        ("[]", "expected a JSON object"),
        ("null", "expected a JSON object"),
    ],
)
def test_load_rejects_corrupt_or_non_object_file(case, tmp_path, text, reason):
    bad = tmp_path / "bad.json"
    bad.write_text(text)
    with pytest.raises(ValueError, match=f"bad.json.*{reason}"):
        case.lib.load(bad)


def test_load_bad_schema_names_file(case, tmp_path):
    path = case.save(case.make(), tmp_path)
    data = json.loads(path.read_text())
    data["schema"] = 999
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=f"{path.name}.*schema"):
        case.lib.load(path)


def test_load_all_raises_on_a_bad_file(case, tmp_path):
    case.save(case.make(), tmp_path)
    (tmp_path / "zzz.json").write_text("{")
    with pytest.raises(ValueError, match="zzz.json"):
        case.lib.load_all(tmp_path)


def test_delete_is_idempotent(case, tmp_path):
    path = case.save(case.make(), tmp_path)
    assert case.lib.delete(path, tmp_path) is True
    assert not path.exists()
    assert case.lib.delete(path, tmp_path) is False


def test_delete_refuses_outside_directory(case, tmp_path):
    inside = tmp_path / "lib"
    inside.mkdir()
    outside = tmp_path / "other.json"
    outside.write_text("{}")
    with pytest.raises(ValueError, match="refusing to delete outside"):
        case.lib.delete(outside, inside)
    with pytest.raises(ValueError, match="refusing to delete outside"):
        case.lib.delete(inside / ".." / "other.json", inside)
    assert outside.exists()


def test_update_overwrites_in_place_and_leaves_no_temp_file(case, tmp_path):
    if not case.updatable:
        assert not hasattr(case.lib, "update")
        pytest.skip("immutable library")
    record = case.make()
    path = case.save(record, tmp_path)
    changed = (
        record.__class__(**{**record.__dict__, "notes": "n"}) if case.kind == "panels" else None
    )
    if changed is None:
        changed = record.__class__(**{**record.__dict__, "title": "renamed"})
    assert case.lib.update(changed, tmp_path) == path
    assert case.lib.load(path) == changed
    assert [p.name for p in tmp_path.iterdir()] == [path.name]


def test_update_missing_record_raises(case, tmp_path):
    if not case.updatable:
        pytest.skip("immutable library")
    with pytest.raises(FileNotFoundError, match="no such .* to update"):
        case.lib.update(case.make(), tmp_path)


def test_load_takes_identity_from_file_name(case, tmp_path):
    if not case.updatable:
        pytest.skip("only libraries with update key records by file name")
    path = case.save(case.make(), tmp_path)
    renamed = path.with_name("renamed.json")
    path.rename(renamed)
    assert case.lib.load(renamed).id == "renamed"


def test_id_collision_returns_adjusted_id(case, tmp_path):
    if not case.updatable:
        pytest.skip("stamped-name libraries return only a path")
    record = case.make()
    case.lib.save(record, tmp_path)
    saved, path = case.lib.save(record, tmp_path)
    assert saved.id == f"{record.id}-2" and path.stem == saved.id


def test_session_update_syncs_the_file_and_the_directory(tmp_path, monkeypatch):
    session_lib.save(_session(), tmp_path)
    events = []
    real_fsync, real_replace = os.fsync, os.replace

    def fsync(fd):
        events.append("dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file")
        real_fsync(fd)

    def replace(src, dst):
        events.append("replace")
        real_replace(src, dst)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", replace)
    session_lib.update(_session(), tmp_path)

    assert events == ["file", "replace", "dir"]


def test_a_failed_session_create_leaves_no_file(tmp_path, monkeypatch):
    def full(fd):
        raise OSError("No space left on device")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError):
        session_lib.create(list_templates()[0], "x", directory=tmp_path)
    assert list(tmp_path.iterdir()) == []
