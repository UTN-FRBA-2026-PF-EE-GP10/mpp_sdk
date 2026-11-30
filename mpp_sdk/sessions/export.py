"""Export a finished session as one scrubbed folder for `data/bench/<name>/`.

The folder has the layout of `data/bench/two_panels_50R_20261017/`:
`session.json`, `curve_*.json`, `run_*.json` and a `README.md` filled from the
session metadata. `mpp-sdk session-report --from-dir` reads it back.

The scrub is a rule set plus a scanner. The scanner is a net, not a
guarantee: a human must still read the README and a few records.

Plain stdlib only, like the record modules.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..curves.record import CURVE_SOURCES, CurveRecord
from ..runs.record import RUN_SOURCES, RunRecord
from .record import SessionRecord

NOTE_MARKER = "[note removed: private data pattern]"
TEXT_MARKER = "[removed: private data pattern]"
NEUTRAL_OPERATOR = ""

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")

# Keys that name a person, a host or a place. Dropped wherever they appear in
# free-form blocks (plan, results, settings).
_PRIVATE_KEYS = frozenset(
    {
        "hostname",
        "host",
        "ip",
        "ip_address",
        "mac",
        "serial",
        "serial_number",
        "latitude",
        "longitude",
        "lat",
        "lon",
        "lng",
        "gps",
        "user",
        "username",
        "operator",
        "email",
    }
)


class BundleError(Exception):
    """The bundle cannot be written, or something private remains in it."""


@dataclass(frozen=True)
class Finding:
    """One private-looking span. Holds the pattern name and place, never the text."""

    pattern: str
    line: int
    start: int
    end: int


_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*")),
    ("url", re.compile(r"(?:https?|ftp|ssh)://[^\s\"'<>)]+|\b(?:www\.|claude\.ai)[^\s\"'<>)]*")),
    ("ipv4", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)")),
    ("ipv6", re.compile(r"(?<![\w:])(?:[0-9A-Fa-f]{1,4}:){3,7}[0-9A-Fa-f]{1,4}(?![\w:])")),
    ("mac", re.compile(r"(?<![\w:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![\w:-])")),
    ("local-hostname", re.compile(r"\b[A-Za-z0-9][A-Za-z0-9-]*\.(?:local|lan|home|internal)\b")),
    (
        "abs-path",
        re.compile(
            r"(?<![\w.])/(?:home|Users|root|tmp|var|mnt|media|opt|etc|srv|run)/[^\s\"']*"
            r"|\b[A-Za-z]:\\{1,2}(?:Users|Documents|home)\b[^\s\"']*"
        ),
    ),
    (
        "serial",
        re.compile(
            r"\b(?:serial(?:\s*(?:no|number|nr|#))?|s/n|sn)\b\s*[:=#]?\s*[A-Za-z0-9-]*\d[A-Za-z0-9-]*",
            re.IGNORECASE,
        ),
    ),
    (
        "gps",
        re.compile(
            r"-?\d{1,3}\.\d{4,}\s*,\s*-?\d{1,3}\.\d{4,}"
            r"|\b(?:lat(?:itude)?|lon(?:gitude)?|lng|gps)\b[\"']?\s*[:=]\s*-?\d",
            re.IGNORECASE,
        ),
    ),
    (
        "hostname",
        re.compile(
            r"\b(?:host(?:name)?|machine|node)\b[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9][\w.-]*", re.I
        ),
    ),
)

PATTERN_NAMES = tuple(name for name, _ in _PATTERNS)


def find_private(text: str) -> list[Finding]:
    """Find spans in `text` that look like private data.

    Patterns: email, url, ipv4, ipv6, mac, local-hostname, abs-path, serial,
    gps, hostname. The result has no matched text, so it is safe to print.
    """
    out: list[Finding] = []
    for name, rx in _PATTERNS:
        for m in rx.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            out.append(Finding(name, line, m.start(), m.end()))
    out.sort(key=lambda f: (f.start, f.pattern))
    return out


# ---- selection -------------------------------------------------------------


def select_session_records(
    session: SessionRecord,
    curves: dict[str, CurveRecord],
    runs: dict[str, RunRecord],
) -> tuple[dict[str, CurveRecord], dict[str, RunRecord]]:
    """Pick the curves and runs that belong to a session.

    Linked ones are named in the steps or in the results map, or stamped with
    the session id. A curve that a chosen run names as its reference is added.
    """
    wanted_curves = {c for s in session.steps for c in s.curve_ids}
    wanted_runs = {r for s in session.steps for r in s.run_ids}
    for item in session.results.values():
        if isinstance(item, dict):
            if isinstance(item.get("curve_id"), str):
                wanted_curves.add(item["curve_id"])
            if isinstance(item.get("run_id"), str):
                wanted_runs.add(item["run_id"])
    wanted_curves = {c.removesuffix(".json") for c in wanted_curves}
    run_sel = {k: v for k, v in runs.items() if k in wanted_runs or v.session_id == session.id}
    wanted_curves |= {c.removesuffix(".json") for r in run_sel.values() if (c := r.curve_ref)}
    curve_sel = {
        k: v for k, v in curves.items() if k in wanted_curves or v.session_id == session.id
    }
    return curve_sel, run_sel


# ---- scrub -----------------------------------------------------------------


class _Scrubber:
    def __init__(self, keep_operator: bool) -> None:
        self.keep_operator = keep_operator
        self.removed_notes: list[str] = []  # where, never what
        self.removed_text: list[str] = []
        self.dropped_keys = 0

    def note(self, text: str, where: str) -> str:
        if text and find_private(text):
            self.removed_notes.append(where)
            return NOTE_MARKER
        return text

    def text(self, text: str, where: str) -> str:
        if text and find_private(text):
            self.removed_text.append(where)
            return TEXT_MARKER
        return text

    def obj(self, value, where: str):
        """Scrub a free-form JSON value: drop private keys, replace dirty strings."""
        if isinstance(value, str):
            return self.text(value, where)
        if isinstance(value, list):
            return [self.obj(v, f"{where}[{i}]") for i, v in enumerate(value)]
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                if str(k).lower() in _PRIVATE_KEYS:
                    self.dropped_keys += 1
                    continue
                key = self.text(str(k), f"{where} key")
                out[key] = self.obj(v, f"{where}.{k}")
            return out
        return value


def _date_only(dt: datetime) -> str:
    return datetime(dt.year, dt.month, dt.day, tzinfo=UTC).isoformat()


def _date_only_str(value):
    if isinstance(value, str):
        try:
            return _date_only(datetime.fromisoformat(value))
        except ValueError:
            return None
    return value


def _source_kind(value: str, vocab: tuple[str, ...]) -> str:
    """Keep only a kind from the vocabulary. Host or detail suffixes are cut."""
    if value in vocab:
        return value
    head = re.split(r"[^a-z-]", value.lower(), maxsplit=1)[0].strip("-")
    return head if head in vocab else "unknown"


def _slug(text: str, limit: int = 40) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")[:limit].strip("_")
    return s or "item"


def _unique(base: str, used: set[str]) -> str:
    name, n = base, 2
    while name in used:
        name = f"{base}_{n}"
        n += 1
    used.add(name)
    return name


def _scrub_curve(rec: CurveRecord, sc: _Scrubber, where: str, new_session) -> dict:
    d = rec.to_dict()
    d["captured_at"] = _date_only(rec.captured_at)
    d["label"] = sc.text(rec.label, f"{where} label")
    d["notes"] = sc.note(rec.notes, f"{where} notes")
    d["source"] = _source_kind(rec.source, CURVE_SOURCES)
    d["session_id"] = new_session
    d["measurement"] = sc.text(rec.measurement, f"{where} measurement")
    d["panels"] = [{**p, "id": sc.text(str(p["id"]), f"{where} panel id")} for p in d["panels"]]
    return d


def _scrub_run(rec: RunRecord, sc: _Scrubber, where: str, curve_names: dict[str, str]) -> dict:
    d = rec.to_dict()
    d["captured_at"] = _date_only(rec.captured_at)
    d["label"] = sc.text(rec.label, f"{where} label")
    d["algorithm"] = sc.text(rec.algorithm, f"{where} algorithm")
    d["notes"] = sc.note(rec.notes, f"{where} notes")
    d["source"] = _source_kind(rec.source, RUN_SOURCES)
    d["session_id"] = None
    ref = rec.curve_ref.removesuffix(".json") if rec.curve_ref else None
    d["curve_ref"] = curve_names.get(ref) if ref else None
    d["settings"] = sc.obj(rec.settings, f"{where} settings") if rec.settings else rec.settings
    return d


def _scrub_session(
    s: SessionRecord,
    sc: _Scrubber,
    curve_names: dict[str, str],
    run_names: dict[str, str],
) -> dict:
    d = s.to_dict()
    d["id"] = "session"
    d["title"] = sc.text(s.title, "session title")
    d["created_at"] = _date_only(s.created_at)
    d["updated_at"] = _date_only(s.updated_at)
    fields = {}
    for k, v in s.fields.items():
        if k == "operator" and not sc.keep_operator:
            fields[k] = NEUTRAL_OPERATOR
        else:
            fields[k] = sc.text(str(v), f"session field {k}")
    d["fields"] = fields

    def remap(ids, names):
        return [names[i.removesuffix(".json")] for i in ids if i.removesuffix(".json") in names]

    steps = []
    for st in d["steps"]:
        where = f"step {st['id']}"
        st["curve_ids"] = remap(st["curve_ids"], curve_names)
        st["run_ids"] = remap(st["run_ids"], run_names)
        st["notes"] = sc.note(st["notes"], f"{where} notes")
        st["instructions"] = sc.text(st["instructions"], f"{where} instructions")
        st["title"] = sc.text(st["title"], f"{where} title")
        if isinstance(st["value"], str):
            st["value"] = sc.text(st["value"], f"{where} value")
        steps.append(st)
    d["steps"] = steps
    d["open_questions"] = [
        {
            **q,
            "text": sc.text(q["text"], f"question {q['id']}"),
            "answer": sc.note(q["answer"], f"question {q['id']} answer"),
        }
        for q in d["open_questions"]
    ]
    if "plan" in d:
        d["plan"] = sc.obj(d["plan"], "plan")
    if "results" in d:
        results = {}
        for key, item in d["results"].items():
            item = dict(item) if isinstance(item, dict) else item
            if isinstance(item, dict):
                for idk, names in (("curve_id", curve_names), ("run_id", run_names)):
                    if isinstance(item.get(idk), str):
                        item[idk] = names.get(item[idk].removesuffix(".json"))
                for tk in ("started_at", "finished_at"):
                    if tk in item:
                        item[tk] = _date_only_str(item[tk])
            results[sc.text(str(key), "results key")] = sc.obj(item, f"results {key}")
        d["results"] = results
    d["protocol_id"] = d.get("protocol_id")
    if d["protocol_id"] is None:
        d.pop("protocol_id")
    return d


# ---- README ----------------------------------------------------------------


def _held_power(samples) -> float | None:
    if not samples:
        return None
    tail = samples[max(0, int(len(samples) * 0.7)) :]
    return sum(s["v"] * s["i"] for s in tail) / len(tail)


def _cell(text: str) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def _readme(
    name: str,
    session: dict,
    curves: dict[str, dict],
    runs: dict[str, dict],
    sc: _Scrubber,
) -> str:
    f = session["fields"]
    day = session["created_at"][:10]
    setup = [
        ("Panel A", f.get("panel_a")),
        ("Panel B", f.get("panel_b")),
        ("Light", f.get("light_source")),
        ("Load", f.get("load_resistor")),
        ("ADC range", f.get("adc_range")),
        ("Firmware", f.get("firmware_commit")),
    ]
    lines = [
        f"# {_cell(session['title']) or name}",
        "",
        f"{len(curves)} curve-tracer sweeps, {len(runs)} closed-loop runs and the session "
        f"checklist, from the session of {day}. Exported by `mpp-sdk session-export`.",
        "",
        "## Setup",
        "",
    ]
    lines += [f"- {k}: {_cell(v)}" for k, v in setup if v]
    n_done = sum(1 for s in session["steps"] if s["status"] == "done")
    lines += [
        f"- Template `{session['template_id']}` v{session['template_version']}, "
        f"{n_done} of {len(session['steps'])} steps done.",
        "",
        "## Files",
        "",
        "| File | Content |",
        "|------|---------|",
        "| `session.json` | The session checklist, with the curves and runs linked. |",
    ]
    for stem, c in curves.items():
        pts = c["points"]
        best = max((p["v"] * p["i"] for p in pts), default=0.0)
        lines.append(
            f"| `{stem}.json` | {_cell(c['label'])}. {len(pts)} points, best {best:.2f} W. |"
        )
    for stem, r in runs.items():
        held = _held_power(r["samples"])
        tail = f", held {held:.2f} W" if held is not None else ""
        ref = f", reference `{r['curve_ref']}`" if r["curve_ref"] else ""
        lines.append(
            f"| `{stem}.json` | {_cell(r['label'])} ({_cell(r['algorithm'])}). "
            f"{len(r['samples'])} steps{tail}{ref}. |"
        )
    lines += [
        "",
        "Each file uses the record format in `mpp_sdk/curves/record.py`,",
        "`mpp_sdk/runs/record.py` and `mpp_sdk/sessions/record.py`.",
        "",
        "## What was removed",
        "",
        "- Time stamps are cut to the date. Labels and ids are rewritten as file names.",
        "- Session ids are null, and the session id is `session`.",
        "- The `source` field keeps only its kind.",
        "- Text with an e-mail, URL, address, path, serial or position is replaced by a marker.",
    ]
    if sc.keep_operator:
        lines.append("- The operator field was kept on request.")
    else:
        lines.append("- The operator field is empty.")
    n_notes = len(sc.removed_notes) + len(sc.removed_text)
    lines.append(f"- Replaced text: {n_notes} item(s). Check them in the files.")
    lines += [
        "",
        "## Known limits of this data",
        "",
        "- Add here what a reader must know: spread, run length, missing measurements.",
        "",
    ]
    return "\n".join(lines)


# ---- export ----------------------------------------------------------------


def _dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def export_session_bundle(
    session: SessionRecord,
    curves: dict[str, CurveRecord],
    runs: dict[str, RunRecord],
    out_dir: Path | str,
    *,
    name: str | None = None,
    keep_operator: bool = False,
    overwrite: bool = False,
    report: list[str] | None = None,
) -> Path:
    """Write a scrubbed bundle of `session` to `out_dir` and return it.

    `curves` and `runs` are whole libraries, keyed by file stem; the ones that
    belong to the session are picked with `select_session_records`. Inputs are
    never changed. Raises `BundleError` when the folder is not empty (and
    `overwrite` is false), when a name is unsafe, or when the scanner still
    finds something in an output file. `report`, if given, receives one line
    per replaced text (its place, never its content).
    """
    out_dir = Path(out_dir)
    name = name if name is not None else out_dir.name
    if not _NAME_RE.fullmatch(name) or ".." in name:
        raise BundleError("the bundle name must use letters, digits, '_', '-' and '.' only")
    if out_dir.exists() and not out_dir.is_dir():
        raise BundleError("the output path is not a folder")
    if out_dir.is_dir() and any(out_dir.iterdir()) and not overwrite:
        raise BundleError("the output folder is not empty (use overwrite)")

    curve_sel, run_sel = select_session_records(session, curves, runs)
    ordered_curves = sorted(curve_sel.items(), key=lambda kv: (kv[1].captured_at, kv[0]))
    ordered_runs = sorted(run_sel.items(), key=lambda kv: (kv[1].captured_at, kv[0]))

    used = {"session"}
    curve_names: dict[str, str] = {}
    for old, rec in ordered_curves:
        curve_names[old] = _unique(f"curve_{_slug(rec.label)}", used)
    run_names: dict[str, str] = {}
    for old, rec in ordered_runs:
        label = _slug(rec.label)
        alg = _slug(rec.algorithm, 16)
        base = label if alg.lower() in label.lower() else f"{alg}_{label}"
        run_names[old] = _unique(f"run_{base}", used)

    sc = _Scrubber(keep_operator)
    files: dict[str, str] = {}
    out_curves: dict[str, dict] = {}
    out_runs: dict[str, dict] = {}
    for old, rec in ordered_curves:
        stem = curve_names[old]
        out_curves[stem] = _scrub_curve(rec, sc, stem, None)
    for old, rec in ordered_runs:
        stem = run_names[old]
        out_runs[stem] = _scrub_run(rec, sc, stem, curve_names)
    session_dict = _scrub_session(session, sc, curve_names, run_names)

    files["session.json"] = _dump(session_dict)
    for stem, d in out_curves.items():
        files[f"{stem}.json"] = _dump(d)
    for stem, d in out_runs.items():
        files[f"{stem}.json"] = _dump(d)
    files["README.md"] = _readme(name, session_dict, out_curves, out_runs, sc)

    problems = []
    for fname, text in files.items():
        for pat in sorted({f.pattern for f in find_private(text)}):
            problems.append(f"{fname}: {pat}")
    if problems:
        raise BundleError("private data remains: " + "; ".join(problems))

    if report is not None:
        report += [f"note replaced: {w}" for w in sc.removed_notes]
        report += [f"text replaced: {w}" for w in sc.removed_text]

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".bundle-", dir=out_dir.parent))
    try:
        for fname, text in files.items():
            target = (tmp / fname).resolve()
            if target.parent != tmp.resolve():
                raise BundleError("a file name leaves the output folder")
            target.write_text(text, encoding="utf-8")
        if out_dir.exists():
            for child in out_dir.iterdir():
                shutil.rmtree(child) if child.is_dir() else child.unlink()
            for f in tmp.iterdir():
                os.replace(f, out_dir / f.name)
        else:
            os.replace(tmp, out_dir)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out_dir


__all__ = [
    "BundleError",
    "Finding",
    "PATTERN_NAMES",
    "export_session_bundle",
    "find_private",
    "select_session_records",
]
