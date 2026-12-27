"""Session bundle export: scanner patterns, scrub rules and the round trip."""

from __future__ import annotations

import copy
import json
import re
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
    _held_power,
    export_session_bundle,
    find_private,
    select_session_records,
)
from mpp_sdk.sessions.scan import _scan as REAL_SCAN


@pytest.fixture(autouse=True, scope="module")
def _cached_scan():
    """Most tests export the same bench files: scan each distinct text once."""
    from functools import lru_cache

    from mpp_sdk.sessions import scan

    cached = lru_cache(maxsize=None)(scan._scan)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(scan, "_scan", lambda text: list(cached(text)))
        yield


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
    assert run["settings"] == {"firmware_commit": "3129c01"}
    assert run["source"] == "hardware" and run["session_id"] is None
    assert curve["captured_at"].endswith("T00:00:00+00:00")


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

    monkeypatch.setattr(ex._Scrubber, "text", lambda self, t, w, **k: t)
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
    with pytest.raises(BundleError, match="written by session-export"):
        export_session_bundle(session, curves, runs, target, overwrite=True)
    assert (target / "keep.txt").read_text() == "mine"
    assert not (target / "session.json").exists()


def test_overwrite_replaces_only_bundle_files(tmp_path):
    session, curves, runs = _library()
    target = tmp_path / "b"
    export_session_bundle(session, curves, runs, target)
    (target / "mine.txt").write_text("mine")
    (target / "other_bundle").mkdir()
    (target / "other_bundle" / "x.json").write_text("{}")
    (target / "curve_orphan.json").write_text("{}")
    (target / "session.json").write_text("{}")
    again = export_session_bundle(session, curves, runs, target, overwrite=True)
    assert again == target
    assert (target / "mine.txt").read_text() == "mine"
    assert (target / "other_bundle" / "x.json").read_text() == "{}"
    assert not (target / "curve_orphan.json").exists()
    assert json.loads((target / "session.json").read_text())["steps"]


def test_overwrite_on_a_parent_folder_without_session_refuses(tmp_path):
    session, curves, runs = _library()
    (tmp_path / "bench" / "other").mkdir(parents=True)
    (tmp_path / "bench" / "other" / "x.json").write_text("{}")
    with pytest.raises(BundleError, match="written by session-export"):
        export_session_bundle(session, curves, runs, tmp_path / "bench", overwrite=True)
    assert (tmp_path / "bench" / "other" / "x.json").exists()


def test_overwrite_refuses_a_foreign_session_json(tmp_path):
    session, curves, runs = _library()
    target = tmp_path / "b"
    target.mkdir()
    (target / "session.json").write_text("{}")
    (target / "README.md").write_text("# hand written\n")
    with pytest.raises(BundleError, match="written by session-export"):
        export_session_bundle(session, curves, runs, target, overwrite=True)
    assert (target / "README.md").read_text() == "# hand written\n"


def test_symlinked_out_dir_is_refused(tmp_path):
    session, curves, runs = _library()
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(BundleError, match="not a folder"):
        export_session_bundle(session, curves, runs, link, overwrite=True)
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "nowhere")
    with pytest.raises(BundleError, match="not a folder"):
        export_session_bundle(session, curves, runs, dangling)
    assert list(real.iterdir()) == []


def test_symlinked_bundle_file_is_refused(tmp_path):
    session, curves, runs = _library()
    target = tmp_path / "b"
    export_session_bundle(session, curves, runs, target)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    (target / "curve_x.json").symlink_to(victim)
    with pytest.raises(BundleError, match="plain file"):
        export_session_bundle(session, curves, runs, target, overwrite=True)
    assert victim.read_text() == "keep"


def test_overwrite_moves_files_with_replace_not_in_place(tmp_path, monkeypatch):
    import os

    session, curves, runs = _library()
    target = tmp_path / "b"
    export_session_bundle(session, curves, runs, target)
    before = (target / "session.json").stat().st_ino
    moved = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (moved.append(Path(b).name), real(a, b))[1])
    export_session_bundle(session, curves, runs, target, overwrite=True)
    assert "session.json" in moved and moved[-1] == "README.md"
    assert (target / "session.json").stat().st_ino != before


def test_a_failed_write_leaves_the_old_bundle_whole(tmp_path, monkeypatch):
    session, curves, runs = _library()
    target = tmp_path / "b"
    export_session_bundle(session, curves, runs, target)
    old = {p.name: p.read_text() for p in target.iterdir()}
    monkeypatch.setattr(Path, "write_text", lambda *a, **k: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        export_session_bundle(session, curves, runs, target, overwrite=True)
    monkeypatch.undo()
    assert {p.name: p.read_text() for p in target.iterdir()} == old
    assert [p.name for p in tmp_path.iterdir()] == ["b"]


def test_output_folder_is_readable_by_everyone(tmp_path):
    session, curves, runs = _library()
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    assert out.stat().st_mode & 0o777 == 0o755


@pytest.mark.parametrize("name", ["con", "NUL", "com1", "aux.txt", "lpt3"])
def test_windows_reserved_names_are_refused(tmp_path, name):
    session, curves, runs = _library()
    with pytest.raises(BundleError, match="reserved"):
        export_session_bundle(session, curves, runs, tmp_path / "ok", name=name)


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


# ---- scanner: wide net -----------------------------------------------------

# (payload, secret part that must not survive in any output file)
LEAKS = [
    ("addr fe80::1 up", "fe80::1"),
    ("addr ::1 up", "::1"),
    ("addr 2001:db8::8a2e:370:7334 up", "2001:db8"),
    ("share //nas/share/x data", "//nas/share"),
    ("share \\\\nas\\share\\x data", "nas\\share"),
    ("conf ~jane/notes.txt", "~jane"),
    ("conf ~/notes.txt", "~/notes"),
    ("file D:\\data\\run.json", "D:\\data"),
    ("file D:/data/run.json", "D:/data"),
    ("port /dev/ttyACM0 open", "/dev/tty"),
    ("lib /usr/local/lib/x", "/usr/local"),
    ("see ../../home/jane/x", "../../home"),
    ("dir /root/x", "/root/x"),
    ("cfg /etc/hosts", "/etc/hosts"),
    ("log /var/log/x", "/var/log"),
    ("dir /opt/x", "/opt/x"),
    ("disk /mnt/usb/x", "/mnt/usb"),
    ("disk /media/jane/x", "/media/jane"),
    ("sock /run/user/1000/x", "/run/user"),
    ("hdr Authorization: Bearer abcDEF123456xyz", "abcDEF123456xyz"),
    ("key sk-abcdef1234567890XYZ", "sk-abcdef"),
    ("key ghp_abcdef1234567890XYZabcdef", "ghp_abcdef"),
    ("password=hunter2 ok", "hunter2"),
    ("token=abcd1234 ok", "abcd1234"),
    ("secret: s3cr3tvalue", "s3cr3tvalue"),
    ("api_key=ZZtop99 ok", "ZZtop99"),
    ("blob 0123456789abcdef0123456789abcdef01234567", "0123456789abcdef0123"),
    ("blob QWxhZGRpbjpvcGVuIHNlc2FtZVF3ZXJ0eXVpb3BhYmM=", "QWxhZGRpbjpvcGVu"),
    ("mac aabb.ccdd.eeff ok", "aabb.ccdd"),
    ("site 34.6037 S 58.3816 W ok", "34.6037"),
    ("site 34.6037, -58.3816 ok", "58.3816"),
    ("site lat=-34.6037 ok", "34.6037"),
    ("site 34\u00b036'13\" S ok", "34\u00b036"),
    ("board SN123456 ok", "SN123456"),
    ("board SN-12345 ok", "SN-12345"),
    ("board serial 123 ok", "serial 123"),
    ("see github.com/jane/repo ok", "github.com/jane"),
    ("see claude.ai/code/x ok", "claude.ai/code"),
    ("see HOOKS.SLACK.COM/services/T0/B0 ok", "SLACK.COM"),
    ("see hooks.slack.com/services/T0/B0 ok", "hooks.slack"),
    ("mail jane@example.org ok", "jane@example"),
    ("mail jane\uff20example.org ok", "example.org"),
    ("dir /h\u043eme/jane/x ok", "jane/x"),
    ("dir /ho\u200bme/jane/x ok", "jane/x"),
    ("host pi5.local ok", "pi5.local"),
    ("addr 192.168.1.23 ok", "192.168.1.23"),
    ("hostname: labpc", "labpc"),
    ("dir /Users/jane/x", "/Users/jane"),
    ("dir /home/jane/x", "/home/jane"),
]


@pytest.mark.parametrize(("text", "_secret"), LEAKS)
def test_find_private_catches_each_leak(text, _secret):
    assert find_private(text), text


@pytest.mark.parametrize(
    "text",
    [
        "firmware 3129c01 (Python side 1fa6bfc)",
        "load 50 Ohm, 0.54 A at 18.6 V",
        "123456789012345678901234567890123456789",
        "0.0123456789012345678901234567890123456789",
        "a fairly long sentence without anything private in it at all",
        "ratio 3.14 and 2.71 and 1.41",
        "Isc 0.57 A, Voc 23.5 V, Vmp 18.6 V",
        "sections 4.1 and 8.2 of the plan",
    ],
)
def test_find_private_passes_real_data(text):
    assert find_private(text) == []


@pytest.mark.parametrize(
    "unit", ["a", "-", "0123456789", "a.", "a.a.a.", "a@", "1.", "::", "/", "\\", "~", "D:", "x-"]
)
def test_scanner_is_fast_on_hostile_input(unit, monkeypatch):
    from mpp_sdk.sessions import scan

    monkeypatch.setattr(scan, "_scan", REAL_SCAN)
    import time

    def cost(size: int) -> float:
        text = (unit * (size // len(unit) + 1))[:size]
        best = float("inf")
        for _ in range(2):
            t0 = time.process_time()
            find_private(text)
            find_private(text + ".local")
            best = min(best, time.process_time() - t0)
        return best

    # Linear cost gives a ratio of 4, quadratic 16. A ratio does not depend on machine load.
    assert cost(160_000) < 8 * cost(40_000) + 0.02, repr(unit)


def test_lookalike_letters_are_reported():
    assert "lookalike" in {f.pattern for f in find_private("/h\u043eme/jane/x")}
    assert "lookalike" in {f.pattern for f in find_private("x@exa\u043cple.org")}


def test_no_lookalike_in_plain_non_ascii_text():
    assert find_private("Tensi\u00f3n de salida 5 V") == []


# ---- every place of the session ---------------------------------------------


def _inject(place, payload):
    session, curves, runs = _library()
    if place == "title":
        session = replace(session, title=payload)
    elif place == "setup":
        session = replace(session, setup=payload)
    elif place == "fields":
        session = replace(session, fields={**session.fields, "distance": payload})
    elif place == "step notes":
        steps = list(session.steps)
        steps[0] = replace(steps[0], notes=payload)
        session = replace(session, steps=tuple(steps))
    elif place == "instructions":
        steps = list(session.steps)
        steps[0] = replace(steps[0], instructions=payload)
        session = replace(session, steps=tuple(steps))
    elif place == "plan":
        session = replace(
            session, plan={"protocol_id": payload, "items": [{"id": "a", "name": payload}]}
        )
    elif place == "results":
        session = replace(session, results={"k": {"status": "failed", "error": payload}})
    elif place == "questions":
        q = session.open_questions
        session = replace(
            session, open_questions=(replace(q[0], text=payload, answer=payload), *q[1:])
        )
    elif place == "labels":
        curves = {k: replace(c, label=payload) for k, c in curves.items()}
        runs = {k: replace(r, label=payload) for k, r in runs.items()}
    elif place == "notes":
        curves = {k: replace(c, notes=payload) for k, c in curves.items()}
        runs = {k: replace(r, notes=payload) for k, r in runs.items()}
    elif place == "settings":
        runs = {
            k: replace(r, settings={"firmware_commit": payload, "load": payload})
            for k, r in runs.items()
        }
    return session, curves, runs


PLACES = [
    "title",
    "setup",
    "fields",
    "step notes",
    "instructions",
    "plan",
    "results",
    "questions",
    "labels",
    "notes",
    "settings",
]


@pytest.mark.parametrize("place", PLACES)
def test_every_leak_is_removed_in_every_place(place, tmp_path):
    payload = " ; ".join(text for text, _ in LEAKS)
    out = export_session_bundle(*_inject(place, payload), tmp_path / "b", keep_operator=False)
    text = "\n".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    names = " ".join(p.name for p in out.iterdir())
    for _, secret in LEAKS:
        assert secret not in text, (place, secret)
        assert secret not in names, (place, secret)
    for p in out.iterdir():
        assert find_private(p.read_text(encoding="utf-8")) == []


MORE_LEAKS = [
    ("scp fd@bench-pc:/srv/x", "fd@bench"),
    ("login fd@pi5", "fd@pi5"),
    ("site -34.60, -58.38 ok", "34.60"),
    ("site -34.6, -58.4 ok", "34.6,"),
    ("site -34.6 -58.4 ok", "-34.6 -58"),
    ("board SN: 123", "SN: 123"),
    ("board S/N 123", "S/N 123"),
    ("board S/N 12345", "S/N 12345"),
    ("board serial 123", "serial 123"),
    ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkw.SflKxwRJSMeKKF2QT4fw", "eyJhbGci"),
    ("jwt abcdefghij.klmnopqrst.uvwxyzABCD", "abcdefghij"),
    ("blob ab-cd_efghijklmnopqrstuvwxyzABCDEFGH12", "ab-cd_efgh"),
]


@pytest.mark.parametrize(("payload", "secret"), LEAKS + MORE_LEAKS)
def test_each_leak_alone_is_removed_from_a_step_note(payload, secret, tmp_path):
    out = export_session_bundle(*_inject("step notes", payload), tmp_path / "b")
    text = "\n".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    assert secret not in text


# ---- unknown keys ----------------------------------------------------------

UNKNOWN = ["token", "password", "ssid", "pi_host", "ssh_user", "path", "owner", "location"]


def test_unknown_keys_are_dropped_in_settings_plan_and_results(tmp_path):
    session, curves, runs = _library()
    extra = {k: f"value_{k}_zq" for k in UNKNOWN}
    runs = {
        k: replace(r, settings={"firmware_commit": "3129c01", **extra, "algorithm_params": extra})
        for k, r in runs.items()
    }
    plan = {"protocol_id": "p", "items": [{"id": "a", "name": "n", **extra}], **extra}
    results = {"k": {"status": "done", **extra}}
    session = replace(session, plan=plan, results=results)
    notes: list[str] = []
    out = export_session_bundle(session, curves, runs, tmp_path / "b", report=notes)
    text = "\n".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    for k in UNKNOWN:
        assert f"value_{k}_zq" not in text
        assert f'"{k}"' not in text
    assert any(n.startswith("dropped unknown keys:") for n in notes)
    assert "Dropped unknown keys:" in (out / "README.md").read_text()
    data = json.loads((out / "session.json").read_text())
    assert data["results"]["k"] == {"status": "done"}
    assert data["plan"]["items"][0] == {"id": "a", "name": "n"}


def test_readme_counts_measurements_not_operator_steps(tmp_path):
    session, curves, runs = _library()
    items = [{"id": "o", "kind": "operator"}, {"id": "r", "kind": "run"}]
    results = {"o": {"status": "done"}, "r": {"status": "done"}}
    session = replace(session, plan={"items": items}, results=results)
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    assert "1 of 1 measurements done" in (out / "README.md").read_text()


def test_known_settings_keys_survive(tmp_path):
    session, curves, runs = _library()
    keep = {
        "algorithm_params": {"step": 0.01},
        "initial_duty": 0.5,
        "averaging": 4,
        "adc_divider_range": {"vin": 40.0, "vout": 60.0},
        "load": "50 Ohm",
        "firmware_commit": "3129c01 (Python side 1fa6bfc)",
        "control_period_ms": 100.0,
        "lamp": {"power": 0.59, "warmup_s": 3.0},
    }
    runs = {k: replace(r, settings=dict(keep)) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    run = json.loads(next(out.glob("run_*.json")).read_text())
    assert run["settings"] == keep


# ---- real data and size ----------------------------------------------------


def test_a_session_with_120_runs_exports_clean(tmp_path):
    session, curves, runs = _library()
    base = next(iter(runs.values()))
    many = {f"r{i:03d}": replace(base, label=f"run {i}", session_id=session.id) for i in range(120)}
    out = export_session_bundle(session, curves, many, tmp_path / "b")
    assert len(list(out.glob("run_*.json"))) == 120
    for p in out.iterdir():
        assert find_private(p.read_text(encoding="utf-8")) == []


def test_the_committed_example_exports_without_replacements(tmp_path):
    session, curves, runs = _library()
    notes: list[str] = []
    export_session_bundle(session, curves, runs, tmp_path / "b", report=notes)
    assert notes == []


# ---- selection of old sessions ---------------------------------------------


def test_old_style_session_selects_by_step_ids_only():
    session, curves, runs = _library()
    old = replace(session, results={})
    steps_c = {i.removesuffix(".json") for s in old.steps for i in s.curve_ids}
    steps_r = {i.removesuffix(".json") for s in old.steps for i in s.run_ids}
    sel_c, sel_r = select_session_records(old, curves, runs)
    stamped = {k for k, r in runs.items() if r.session_id == old.id}
    assert set(sel_c) == steps_c & set(curves)
    assert set(sel_r) == (steps_r | stamped) & set(runs)


# ---- second review round ---------------------------------------------------


@pytest.mark.parametrize(("text", "_s"), MORE_LEAKS)
def test_second_round_patterns_are_found(text, _s):
    assert find_private(text), text


@pytest.mark.parametrize(
    "text", ["Vmp 18.6 0.54 table", "a.b.c", "firmware 3129c01", "x@", "5 V, 0.5 A"]
)
def test_second_round_plain_text_passes(text):
    assert find_private(text) == []


NAME_LEAKS = [
    ("pi5 192.168.1.5", "192_168"),
    ("/home/fd/secret_dir", "secret_dir"),
    ("fd@pi5.local", "pi5"),
    ("bench ghp_abcdefghijklmnop1234", "ghp_"),
    ("SN123456", "123456"),
]


def _names(out):
    return " ".join(p.name for p in out.iterdir())


@pytest.mark.parametrize(("label", "secret"), NAME_LEAKS)
def test_private_labels_do_not_reach_file_names(label, secret, tmp_path):
    session, curves, runs = _library()
    curves = {k: replace(c, label=label) for k, c in curves.items()}
    runs = {k: replace(r, label=label) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    everything = _names(out) + "\n".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    assert secret not in everything
    assert any(p.name.startswith("curve_") for p in out.iterdir())
    assert len(list(out.glob("run_*.json"))) == len(runs)
    load_from_directory(out)


@pytest.mark.parametrize(("label", "secret"), NAME_LEAKS)
def test_private_algorithm_names_do_not_reach_file_names(label, secret, tmp_path):
    session, curves, runs = _library()
    runs = {k: replace(r, algorithm=label) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    everything = _names(out) + "\n".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    assert secret not in everything


def test_clean_labels_still_name_the_files(tmp_path):
    session, curves, runs = _library()
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    names = [p.name for p in out.iterdir()]
    assert not any(re.fullmatch(r"(curve|run)_\d+\.json", n) for n in names)
    assert any(n.startswith("curve_A") for n in names)


def test_a_private_file_name_aborts_the_export(tmp_path, monkeypatch):
    from mpp_sdk.sessions import export as ex

    session, curves, runs = _library()
    monkeypatch.setattr(ex, "_name_part", lambda text, limit=40: "192_168_1_5")
    with pytest.raises(BundleError, match="file name"):
        export_session_bundle(session, curves, runs, tmp_path / "b")
    assert not (tmp_path / "b").exists()


# ---- session fields allowlist ----------------------------------------------


def test_unknown_session_fields_are_dropped(tmp_path):
    session, curves, runs = _library()
    session = replace(session, fields={**session.fields, "UNKF": "u7", "/home/x": "v"})
    notes: list[str] = []
    out = export_session_bundle(session, curves, runs, tmp_path / "b", report=notes)
    text = (out / "session.json").read_text()
    assert "UNKF" not in text and "u7" not in text and "/home/x" not in text
    assert "dropped unknown keys: 2" in notes
    fields = json.loads(text)["fields"]
    assert set(fields) <= set(session.fields)
    assert "firmware_commit" in fields


# ---- survivors of the first round ------------------------------------------


def test_session_timestamps_are_cut_to_the_day(tmp_path):
    from datetime import datetime

    session, curves, runs = _library()
    session = replace(
        session,
        created_at=datetime(2026, 10, 17, 13, 45, 12, tzinfo=session.created_at.tzinfo),
        updated_at=datetime(2026, 10, 18, 9, 5, 1, tzinfo=session.created_at.tzinfo),
    )
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    data = json.loads((out / "session.json").read_text())
    assert data["created_at"] == "2026-10-17T00:00:00+00:00"
    assert data["updated_at"] == "2026-10-18T00:00:00+00:00"


def test_path_like_setting_keys_are_dropped(tmp_path):
    session, curves, runs = _library()
    bad = {"/home/fd/x": 1.0, "a b": 2.0, "ok_key": 3.0}
    runs = {k: replace(r, settings={"algorithm_params": bad}) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    for f in out.glob("run_*.json"):
        assert json.loads(f.read_text())["settings"]["algorithm_params"] == {"ok_key": 3.0}


def test_run_session_id_is_null_in_the_files(tmp_path):
    session, curves, runs = _library()
    runs = {k: replace(r, session_id=session.id) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    for f in out.glob("run_*.json"):
        assert json.loads(f.read_text())["session_id"] is None


def test_seed_is_kept_only_as_an_integer(tmp_path):
    session, curves, runs = _library()
    runs = {k: replace(r, settings={"seed": 42}) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    assert json.loads(next(out.glob("run_*.json")).read_text())["settings"] == {"seed": 42}
    runs = {k: replace(r, settings={"seed": "/home/fd"}) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "c")
    text = "".join(f.read_text() for f in out.iterdir())
    assert "/home/fd" not in text


# ---- record titles and automatic labels ------------------------------------

AUTO_LABEL = "20261129-1423-1p-fuzzy-single-d020-r1"


def test_automatic_labels_are_clean_and_keep_readable_names(tmp_path):
    assert find_private(AUTO_LABEL) == []
    assert find_private(f"{AUTO_LABEL}-2") == []  # a retried measurement
    session, curves, runs = _library()
    curves = {
        k: replace(c, label=f"{AUTO_LABEL[:-3]}-b{i}") for i, (k, c) in enumerate(curves.items())
    }
    runs = {k: replace(r, label=f"{AUTO_LABEL[:-3]}-r{i}") for i, (k, r) in enumerate(runs.items())}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    names = [p.name for p in out.iterdir()]
    assert any(n.startswith("curve_20261129_1423_1p_fuzzy") for n in names)
    assert any("20261129_1423_1p_fuzzy" in n for n in names if n.startswith("run_"))


def test_runs_of_an_algorithm_with_a_version_in_its_name_export(tmp_path):
    session, curves, runs = _library()
    runs = {
        k: replace(r, algorithm="AEE v2", label=f"20261129-1423-2p-aeev2-b57-r{i}")
        for i, (k, r) in enumerate(runs.items(), 1)
    }
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    assert any(p.name.startswith("run_AEE_v2_20261129") for p in out.iterdir())


def test_private_titles_are_scrubbed_and_not_used_in_names(tmp_path):
    session, curves, runs = _library()
    title = "bench at /home/fd/secret_dir 192.168.1.5"
    curves = {k: replace(c, title=title) for k, c in curves.items()}
    runs = {k: replace(r, title=title) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    text = _names(out) + "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    assert "secret_dir" not in text and "192.168" not in text
    run = json.loads(next(out.glob("run_*.json")).read_text())
    assert run["title"] == "[removed: private data pattern]"


def test_a_clean_title_is_kept(tmp_path):
    session, curves, runs = _library()
    runs = {k: replace(r, title="Fuzzy logic, single panel") for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    run = json.loads(next(out.glob("run_*.json")).read_text())
    assert run["title"] == "Fuzzy logic, single panel"


# ---- round 3: strict automatic labels, names, captured_at ------------------

ABUSE = [
    "20261129-1423-1p-192-168-1-5",
    "20261129-1423-1p-S-N-12345",
    "20261129-1423-1p-P_O-on-B90-curve",
    "20261129-1423-1p-fuzzy-192-168-1-5",
]


@pytest.mark.parametrize("label", ABUSE)
def test_abused_automatic_labels_get_neutral_names(label, tmp_path):
    session, curves, runs = _library()
    curves = {k: replace(c, label=label) for k, c in curves.items()}
    runs = {k: replace(r, label=label) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    text = _names(out) + "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    for secret in ("192-168", "192_168", "S-N", "S_N", "on_B90", "on-B90"):
        assert secret not in text
    assert len(list(out.glob("run_*.json"))) == len(runs)


@pytest.mark.parametrize("label", ABUSE)
def test_abused_algorithm_names_get_neutral_names(label, tmp_path):
    session, curves, runs = _library()
    runs = {k: replace(r, algorithm=label) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    text = _names(out) + "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    assert "192-168" not in text and "192_168" not in text
    assert "N-12345" not in text and "N_12345" not in text


@pytest.mark.parametrize("label", ["pi5-192-168-1-5", "S-N-12345", "x-192-168-1-5-y"])
def test_abused_titles_are_replaced(label, tmp_path):
    session, curves, runs = _library()
    runs = {k: replace(r, title=label) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    text = "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
    assert "192-168" not in text and "N-12345" not in text


def test_every_planned_label_stays_readable():
    from datetime import datetime

    from mpp_sdk.sessions.naming import record_label, session_prefix
    from mpp_sdk.sessions.protocol import get_protocol, list_protocols, plan_session
    from mpp_sdk.sessions.scan import is_auto_label

    seen = 0
    for proto in list_protocols():
        prefix = session_prefix(proto.id, datetime(2026, 11, 29, 14, 23))
        plan = plan_session(proto, seed=1, lamp=None if not proto.needs_lamp else {"alpha_deg": 90})
        for item in plan.items:
            label = record_label(prefix, item)
            assert is_auto_label(label), label
            assert _name_ok(label), label
            seen += 1
    assert seen > 20
    assert get_protocol("single-panel")


def test_every_named_tracker_gets_a_readable_label():
    from mpp_sdk.sessions.naming import algorithm_tokens
    from mpp_sdk.sessions.scan import is_auto_label

    assert "probetrack" in algorithm_tokens()
    for token in algorithm_tokens():
        assert is_auto_label(f"20261129-1423-2p-{token}-b45-d035-r2"), token


def _name_ok(label):
    from mpp_sdk.sessions.export import _name_part

    return _name_part(label) != ""


def test_record_captured_at_is_cut_to_midnight(tmp_path):
    from datetime import datetime

    session, curves, runs = _library()
    stamp = datetime(
        2026, 10, 17, 13, 45, 12, tzinfo=next(iter(curves.values())).captured_at.tzinfo
    )
    curves = {k: replace(c, captured_at=stamp) for k, c in curves.items()}
    runs = {k: replace(r, captured_at=stamp) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    for f in list(out.glob("curve_*.json")) + list(out.glob("run_*.json")):
        got = json.loads(f.read_text())["captured_at"]
        assert "T00:00:00" in got and got.startswith("2026-10-17"), got


def test_duplicate_automatic_labels_still_export(tmp_path):
    session, curves, runs = _library()
    runs = {k: replace(r, label="20261129-1423-1p-po-b45-d035-r1") for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    assert any(p.name.endswith("_2.json") for p in out.glob("run_*"))


@pytest.mark.parametrize(
    "label",
    ["lab-pc-local", "bench_pi5_local", "20261129-1423-1p-fuzzy-hello"],
)
def test_dashed_hosts_and_unknown_auto_tails_are_found(label):
    from mpp_sdk.sessions.scan import find_private_text

    assert find_private_text(label), label


def test_readme_has_the_results_of_the_report(tmp_path):
    from mpp_sdk.reports.plain import spread_text, summarise
    from tests.passes_session import build

    loaded = build("two-panel-static-passes")
    export_session_bundle(*loaded, tmp_path / "bundle")
    text = (tmp_path / "bundle" / "README.md").read_text()
    assert "## Results" in text
    assert "Add here" not in text
    saved = json.loads((tmp_path / "bundle" / "results.json").read_text())
    assert [s["headline"] for s in saved["scenarios"]] == [
        s["headline"] for s in summarise(*loaded)["scenarios"]
    ]
    for scenario in summarise(*loaded)["scenarios"]:
        assert scenario["headline"] in text
        for row in scenario["algorithms"]:
            assert spread_text(row["kept_pct"]) in text


def test_readme_without_a_comparison_has_no_results(tmp_path):
    export_session_bundle(*_library(), tmp_path / "bundle")
    assert "## Results" not in (tmp_path / "bundle" / "README.md").read_text()


def test_lamp_command_times_survive_the_export(tmp_path):
    session, curves, runs = _library()
    commands = [{"t": 10.25, "alpha_deg": 90}, {"t": 15.0, "alpha_deg": 101.5}]
    runs = {k: replace(r, settings={"lamp_commands": commands}) for k, r in runs.items()}

    out = export_session_bundle(session, curves, runs, tmp_path / "b")

    run = json.loads(next(out.glob("run_*.json")).read_text())
    assert run["settings"]["lamp_commands"] == commands


def test_recall_table_names_the_visit_of_a_repeated_light():
    from mpp_sdk.sessions.export import _result_lines

    def header(steps):
        scenario = {"kind": "dynamic", "title": "t", "headline": "h", "steps": steps}
        row = {"algorithm": "AEE", "energy_pct": 1, "counted": 1, "left_out": 0}
        row["levels"] = [{"counted": False} for _ in steps]
        scenario |= {"algorithms": [row], "left_out": [], "warnings": []}
        lines = _result_lines({"scenarios": [scenario], "how_to_read": []}, str, str)
        return next(line for line in lines if line.startswith("| Algorithm"))

    visits = [
        {"light": "35 %", "change": "first visit"},
        {"light": "35 %", "change": "return visits"},
    ]
    assert "light 35 %, first visit [s]" in header(visits)
    assert "light 35 %, return visits [s]" in header(visits)
    assert "light 35 % [s]" in header([{"light": "35 %", "change": "less light"}])


def test_recall_headline_counts_returns_and_ranks_nobody():
    from mpp_sdk.reports.plain import _dynamic_headline

    def row(name, energy, back):
        levels = [{"recovered": back, "counted": 7}]
        return {"algorithm": name, "counted": 7, "energy_pct": {"median": energy}, "levels": levels}

    rows = [row("AEE", 87.0, 7), row("AEE no memory", 84.4, 4), row("PSO", 83.9, 4)]
    text = _dynamic_headline(rows, [{"light": "35 %", "change": "return visits"}])

    assert "83.9 to 87.0 %" in text
    assert "AEE 7 of 7, AEE no memory 4 of 7, PSO 4 of 7" in text
    assert "harvest the most" not in text and "all are back" not in text
    assert not any(r["strongest"] for r in rows)


def test_pdf_table_says_how_many_runs_got_back():
    from mpp_sdk.reports.report import _plain_dynamic_rows

    level = {"counted": 7, "recovered": 4, "recovery_s": {"median": 2.0, "min": 1.0, "n": 4}}
    level["recovery_s"]["max"] = 3.0
    row = {"algorithm": "PSO", "energy_pct": None, "strongest": False, "counted": 7, "left_out": 0}
    row["levels"] = [level]

    assert "back in 4 of 7" in _plain_dynamic_rows({"algorithms": [row]})[0][2]


def test_results_table_says_how_many_runs_got_back():
    from mpp_sdk.sessions.export import _result_lines

    level = {"counted": 7, "recovered": 4, "recovery_s": {"median": 2.0}}
    row = {"algorithm": "PSO", "energy_pct": 1, "counted": 7, "left_out": 0, "levels": [level]}
    scenario = {"kind": "dynamic", "title": "t", "headline": "h", "algorithms": [row]}
    scenario |= {"steps": [{"light": "35 %", "change": "return visits"}]}
    scenario |= {"left_out": [], "warnings": []}

    lines = _result_lines(
        {"scenarios": [scenario], "how_to_read": []}, str, lambda x, counted: "2.0"
    )

    assert any("2.0, back in 4 of 7" in line for line in lines)


def test_boolean_algorithm_params_are_kept(tmp_path):
    session, curves, runs = _library()
    params = {"two_sided_accept": True, "track_step": 0.0112}
    runs = {k: replace(r, settings={"algorithm_params": params}) for k, r in runs.items()}
    out = export_session_bundle(session, curves, runs, tmp_path / "b")
    for f in out.glob("run_*.json"):
        assert json.loads(f.read_text())["settings"]["algorithm_params"] == params


def test_held_power_is_the_report_tail_of_the_run():
    # 7 samples: the tail is the last 2.
    samples = [{"v": 1.0, "i": float(k)} for k in range(7)]
    assert _held_power(samples) == pytest.approx(5.5)


def test_an_unnamed_run_that_was_measured_again_is_not_selected():
    session, curves, runs = _library()
    name, run = next(iter(runs.items()))
    named = replace(run, label="item-1", session_id=session.id)
    session = replace(session, steps=(), results={"a": {"run_id": "kept"}})
    runs = {"kept": named, "orphan": named, "stopped": replace(named, aborted=True)}
    assert set(select_session_records(session, curves, runs)[1]) == {"kept", "stopped"}
