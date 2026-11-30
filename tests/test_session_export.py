"""Session bundle export: scanner patterns, scrub rules and the round trip."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from mpp_sdk.reports import build_session_report, load_from_directory
from mpp_sdk.sessions.export import (
    NOTE_MARKER,
    BundleError,
    export_session_bundle,
    find_private,
    select_session_records,
)

BENCH = Path(__file__).resolve().parent.parent / "data" / "bench" / "two_panels_50R_20261017"

HOSTILE = {
    "operator": "Jane Doe",
    "ip": "note from 192.168.1.23 today",
    "host": "measured on labpc.local",
    "path": "saved in /home/jane/x/run1",
    "mail": "ask jane@example.org",
    "url": "see https://claude.ai/code/session_01abc",
    "serial": "board serial: SN12345",
    "gps": "site at -34.603722, -58.381592",
}


def _library():
    """The committed example as whole libraries, keyed by file stem."""
    session, curves, runs = load_from_directory(BENCH)
    return session, curves, runs


def _hostile():
    session, curves, runs = _library()
    steps = list(session.steps)
    steps[0] = replace(steps[0], notes=HOSTILE["ip"])
    steps[1] = replace(steps[1], notes=HOSTILE["host"])
    steps[2] = replace(steps[2], notes=HOSTILE["path"])
    fields = {**session.fields, "operator": HOSTILE["operator"], "distance": HOSTILE["serial"]}
    questions = (
        replace(session.open_questions[0], answer=HOSTILE["mail"]),
        *session.open_questions[1:],
    )
    session = replace(
        session,
        fields=fields,
        steps=tuple(steps),
        open_questions=questions,
        title="Bench of jane@example.org",
        results={
            "x": {
                "error": HOSTILE["url"],
                "host": "pi.local",
                "started_at": "2026-10-17T10:11:12+00:00",
            }
        },
    )
    curves = {
        k: replace(c, notes=HOSTILE["gps"], source="hardware@pi5.local") for k, c in curves.items()
    }
    runs = {
        k: replace(
            r,
            notes=HOSTILE["url"],
            source="hardware",
            settings={"firmware_commit": "3129c01", "hostname": "pi5", "tag": "/Users/jane/d"},
        )
        for k, r in runs.items()
    }
    return session, curves, runs


def _all_text(folder: Path) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(folder.iterdir()))


# ---- scanner ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "pattern"),
    [
        ("mail jane@example.org now", "email"),
        ("https://claude.ai/code/x", "url"),
        ("see http://example.com/a", "url"),
        ("at 10.0.0.12 port", "ipv4"),
        ("addr fe80:0:0:0:1:2:3:4 ok", "ipv6"),
        ("mac aa:bb:cc:dd:ee:ff ok", "mac"),
        ("on raspberrypi.local ok", "local-hostname"),
        ("in /home/jane/x", "abs-path"),
        ("in /Users/jane/x", "abs-path"),
        ("in C:\\Users\\jane", "abs-path"),
        ("serial: AB123", "serial"),
        ("S/N 99887", "serial"),
        ("at -34.603722, -58.381592", "gps"),
        ("lat: -34.6", "gps"),
        ("hostname: pi5", "hostname"),
    ],
)
def test_find_private_detects_each_pattern(text, pattern):
    assert pattern in {f.pattern for f in find_private(text)}


@pytest.mark.parametrize(
    "text",
    [
        "Hissuma PSF10MONO, 10 W",
        "firmware 3129c01 (Python side 1fa6bfc)",
        '{"v": 34.617, "i": 0.008, "t": 0.04618461}',
        "1.2.3 is a version",
        "docs/hardware_v1/dimmer_link.md and and/or",
        "Serial port speed is fixed",
        "2026-10-17T00:00:00+00:00",
    ],
)
def test_find_private_ignores_plain_text(text):
    assert find_private(text) == []


def test_finding_holds_no_matched_text():
    f = find_private("mail jane@example.org")[0]
    assert "jane" not in repr(f)
    assert (f.line, f.start, f.end) == (1, 5, 21)


# ---- scrub -----------------------------------------------------------------


def test_hostile_session_comes_out_clean(tmp_path):
    session, curves, runs = _hostile()
    notes: list[str] = []
    out = export_session_bundle(session, curves, runs, tmp_path / "b", report=notes)
    text = _all_text(out)
    assert find_private(text) == []
    for secret in ("Jane", "192.168", "labpc", "/home/jane", "jane@", "claude.ai", "SN12345"):
        assert secret not in text
    assert "58.38" not in text and "pi5" not in text and "pi.local" not in text
    assert any("step" in n for n in notes)
    for f in out.iterdir():
        assert find_private(f.read_text()) == []
    data = json.loads((out / "session.json").read_text())
    assert data["fields"]["operator"] == ""
    assert data["steps"][0]["notes"] == NOTE_MARKER
    assert data["id"] == "session"
    assert data["created_at"].endswith("T00:00:00+00:00")
    curve = json.loads(next(out.glob("curve_*.json")).read_text())
    assert curve["source"] == "hardware" and curve["session_id"] is None
    run = json.loads(next(out.glob("run_*.json")).read_text())
    assert run["settings"] == {
        "firmware_commit": "3129c01",
        "tag": "[removed: private data pattern]",
    }


def test_keep_operator_keeps_only_the_operator(tmp_path):
    session, curves, runs = _hostile()
    out = export_session_bundle(session, curves, runs, tmp_path / "b", keep_operator=True)
    assert json.loads((out / "session.json").read_text())["fields"]["operator"] == "Jane Doe"


def test_session_stamped_ids_are_cleared(tmp_path):
    session, curves, runs = _library()
    session = replace(session, id="real-session-id")
    curves = {k: replace(c, session_id="real-session-id") for k, c in curves.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    assert "real-session-id" not in _all_text(out)


def test_export_does_not_mutate_inputs(tmp_path):
    session, curves, runs = _hostile()
    snap = (
        copy.deepcopy(session.to_dict()),
        {k: v.to_dict() for k, v in curves.items()},
        {k: v.to_dict() for k, v in runs.items()},
    )
    export_session_bundle(session, curves, runs, tmp_path / "b")
    assert session.to_dict() == snap[0]
    assert {k: v.to_dict() for k, v in curves.items()} == snap[1]
    assert {k: v.to_dict() for k, v in runs.items()} == snap[2]


def test_scanner_runs_on_the_readme(tmp_path, monkeypatch):
    """A private value that only reaches the README must still stop the export."""
    import mpp_sdk.sessions.export as ex

    monkeypatch.setattr(ex, "_readme", lambda *a, **k: "# x\n\nwrote /home/jane/data\n")
    session, curves, runs = _library()
    with pytest.raises(BundleError) as err:
        export_session_bundle(session, curves, runs, tmp_path / "b")
    assert "README.md: abs-path" in str(err.value)
    assert "jane" not in str(err.value)
    assert not (tmp_path / "b").exists()


def test_scanner_error_names_file_and_pattern_only(tmp_path, monkeypatch):
    import mpp_sdk.sessions.export as ex

    monkeypatch.setattr(ex._Scrubber, "text", lambda self, t, w: t)
    session, curves, runs = _hostile()
    with pytest.raises(BundleError) as err:
        export_session_bundle(session, curves, runs, tmp_path / "b")
    msg = str(err.value)
    assert "session.json:" in msg and "jane" not in msg.lower()


# ---- folder safety ---------------------------------------------------------


def test_overwrite_is_refused_unless_asked(tmp_path):
    session, curves, runs = _library()
    target = tmp_path / "b"
    target.mkdir()
    (target / "keep.txt").write_text("mine")
    with pytest.raises(BundleError, match="not empty"):
        export_session_bundle(session, curves, runs, target)
    assert (target / "keep.txt").read_text() == "mine"
    export_session_bundle(session, curves, runs, target, overwrite=True)
    assert not (target / "keep.txt").exists()
    assert (target / "session.json").is_file()
    again = export_session_bundle(session, curves, runs, target, overwrite=True)
    assert again == target


def test_an_empty_existing_folder_is_fine(tmp_path):
    session, curves, runs = _library()
    (tmp_path / "b").mkdir()
    export_session_bundle(session, curves, runs, tmp_path / "b")
    assert (tmp_path / "b" / "README.md").is_file()


@pytest.mark.parametrize("name", ["../evil", "a/b", "..", "", ".hidden", "x" * 80, "a b"])
def test_unsafe_names_are_rejected(tmp_path, name):
    session, curves, runs = _library()
    with pytest.raises(BundleError):
        export_session_bundle(session, curves, runs, tmp_path / "b", name=name)
    assert list(tmp_path.iterdir()) == []


def test_hostile_labels_stay_inside_the_folder(tmp_path):
    session, curves, runs = _library()
    curves = {k: replace(c, label="../../etc/passwd") for k, c in curves.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    assert {p.parent for p in out.rglob("*")} <= {out}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["b"]


def test_colliding_labels_get_unique_names(tmp_path):
    session, curves, runs = _library()
    curves = {k: replace(c, label="same label") for k, c in curves.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    names = sorted(p.name for p in out.glob("curve_*.json"))
    assert names == ["curve_same_label.json", "curve_same_label_2.json"]
    data = json.loads((out / "session.json").read_text())
    linked = {c for s in data["steps"] for c in s["curve_ids"]}
    assert linked <= {"curve_same_label", "curve_same_label_2"}


def test_selection_uses_steps_results_and_stamp():
    session, curves, runs = _library()
    extra = replace(next(iter(runs.values())), session_id=None)
    runs = {**runs, "other": extra}
    sel_c, sel_r = select_session_records(session, curves, runs)
    assert "other" not in sel_r and len(sel_r) == 15 and len(sel_c) == 2
    stamped = {**runs, "other": replace(extra, session_id=session.id)}
    assert "other" in select_session_records(session, curves, stamped)[1]
    via_results = replace(
        session,
        steps=(),
        results={"a": {"run_id": "other", "curve_id": "curve_B45"}},
    )
    c, r = select_session_records(via_results, curves, runs)
    assert set(r) == {"other"} | set()
    assert "curve_B45" in c


# ---- round trip ------------------------------------------------------------


def test_round_trip_loads_back(tmp_path):
    session, curves, runs = _library()
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    s2, c2, r2 = load_from_directory(out)
    assert len(c2) == len(curves) and len(r2) == len(runs)
    assert all(r.curve_ref in c2 for r in r2.values())
    ids = {i for st in s2.steps for i in st.curve_ids}
    assert ids <= set(c2)
    assert {i for st in s2.steps for i in st.run_ids} <= set(r2)
    assert sorted(p.name for p in out.glob("*.json")) == sorted(
        [*(f"{k}.json" for k in c2), *(f"{k}.json" for k in r2), "session.json"]
    )
    mpp = sorted(c.mpp() for c in curves.values())
    assert sorted(c.mpp() for c in c2.values()) == mpp


def test_round_trip_report_matches_the_original(tmp_path):
    if shutil.which("pdflatex") is None or shutil.which("pdftotext") is None:
        pytest.skip("pdflatex or pdftotext not installed")
    session, curves, runs = _library()
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    a = build_session_report(*load_from_directory(BENCH), tmp_path / "a.pdf")
    b = build_session_report(*load_from_directory(out), tmp_path / "b.pdf")

    def table(pdf):
        txt = subprocess.run(
            ["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True
        ).stdout
        return sorted(line.split()[-3:] for line in txt.splitlines() if "W" in line and "%" in line)

    assert table(a) == table(b)
    assert table(a)


def test_cli_export_from_dir_prints_no_private_values(tmp_path, capsys, monkeypatch):
    from harness import session_export

    out = tmp_path / "b"
    monkeypatch.setattr(sys, "argv", ["x", "--from-dir", str(BENCH), "--out", str(out)])
    session_export.main()
    shown = capsys.readouterr().out
    assert "session.json" in shown and "scanner: clean" in shown
    monkeypatch.setattr(sys, "argv", ["x", "--from-dir", str(BENCH), "--out", str(out)])
    with pytest.raises(SystemExit) as exc:
        session_export.main()
    assert exc.value.code == 1
    assert "not empty" in capsys.readouterr().err
