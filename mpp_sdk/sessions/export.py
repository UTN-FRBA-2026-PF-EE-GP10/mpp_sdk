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
from datetime import UTC, datetime
from pathlib import Path

from ..curves.record import CURVE_SOURCES, CurveRecord
from ..runs.record import RUN_SOURCES, RunRecord
from .protocol import SETUP_FACT_KEYS
from .record import SessionRecord
from .scan import PATTERN_NAMES, Finding, find_private, find_private_text, is_auto_label
from .templates import list_templates

NOTE_MARKER = "[note removed: private data pattern]"
TEXT_MARKER = "[removed: private data pattern]"
README_MARKER = "<!-- written by mpp-sdk session-export -->"
NEUTRAL_OPERATOR = ""

_RESERVED = frozenset(
    {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}
)
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_OWNED_RE = re.compile(
    r"^(?:(?:session|README|results|(?:curve|run)_[A-Za-z0-9_.-]+)\.(?:json|md)|(?:metrics|stats)\.csv)$"
)

# Free-form blocks keep only the keys listed here. A key that is not listed is
# dropped, so a new field cannot leak until someone adds it on purpose.
# A spec is "s" (scalar: number, bool, None or scrubbed string), "num" (a map of
# numbers and bools), a dict of nested specs, or a one-item list (list of that spec).
_PLAN_ITEM = {
    "id": "s",
    "name": "s",
    "kind": "s",
    "block": "s",
    "est_seconds": "s",
    "text": "s",
    "algorithm": "s",
    "algorithm_params": "num",
    "initial_duty": "s",
    "duration_s": "s",
    "control_period_ms": "s",
    "seed": "s",
    "lamp": "num",
    "curve_ref": "s",
    "lamp_profile": [
        {"start_s": "s", "duration_s": "s", "alpha_deg": "s", "power": "s", "curve_ref": "s"}
    ],
    "pass_no": "s",
    "curve_ref_after": "s",
    "b_angle": "s",
    "min_duty": "s",
}
_PLAN_SPEC = {
    "protocol_id": "s",
    "protocol_version": "s",
    "seed": "s",
    "schema": "s",
    "items": [_PLAN_ITEM],
}
_SETTINGS_SPEC = {
    "algorithm_params": "num",
    "seed": "int",
    "initial_duty": "s",
    "averaging": "s",
    "adc_divider_range": "num_any",
    "load": "s",
    "firmware_commit": "s",
    "control_period_ms": "s",
    "lamp": "num",
    "lamp_commands": [{"t": "s", "alpha_deg": "s"}],
}
_RESULT_SPEC = {
    "status": "s",
    "started_at": "date",
    "finished_at": "date",
    "curve_id": "id",
    "run_id": "id",
    "error": "s",
    "retries": [{"attempt": "int", "error": "s", "at": "date"}],
}
# Session fields that are kept. The template field keys plus the keys that
# the planner and the report read. Other keys are dropped.
_FIELD_KEYS = frozenset(
    {"operator", "firmware_commit", "load_resistor", *SETUP_FACT_KEYS}
    | {f.key for t in list_templates() for f in t.field_defs}
)
_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,40}$")


class BundleError(Exception):
    """The bundle cannot be written, or something private remains in it."""


# ---- selection -------------------------------------------------------------


def select_session_records(
    session: SessionRecord,
    curves: dict[str, CurveRecord],
    runs: dict[str, RunRecord],
) -> tuple[dict[str, CurveRecord], dict[str, RunRecord]]:
    """Pick the curves and runs that belong to a session.

    Linked ones are named in the steps or in the results map, or stamped with
    the session id. A curve that a chosen run names as its reference is added.

    A complete stamped run that the session does not name is left out when a
    named run has the same label: it was measured again (for example the "done"
    mark could not be saved), and both must not be counted.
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
    measured = {
        runs[i].label
        for item in session.results.values()
        if isinstance(item, dict) and (i := item.get("run_id")) in runs
    } - {""}
    run_sel = {
        k: v
        for k, v in runs.items()
        if k in wanted_runs
        or (v.session_id == session.id and (v.aborted or v.label not in measured))
    }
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

    def text(self, text: str, where: str, *, name: bool = False) -> str:
        """Scrub free text. `name=True` is for labels, titles and algorithm
        names, which also become file names: scan them harder."""
        if text and (find_private_text(text) if name else find_private(text)):
            self.removed_text.append(where)
            return TEXT_MARKER
        return text

    def allow(self, value, spec, where: str):
        """Copy `value` keeping only what `spec` lists. Strings are scrubbed."""
        if isinstance(spec, list):
            if not isinstance(value, list):
                return None
            return [self.allow(v, spec[0], f"{where}[{i}]") for i, v in enumerate(value)]
        if isinstance(spec, dict):
            if not isinstance(value, dict):
                return None
            out = {}
            for k, v in value.items():
                if k in spec:
                    out[k] = self.allow(v, spec[k], f"{where}.{k}")
                else:
                    self.dropped_keys += 1
            return out
        if spec == "int":
            if isinstance(value, int) and not isinstance(value, bool):
                return value
            self.dropped_keys += 1
            return None
        if spec in ("num", "num_any"):
            if not isinstance(value, dict):
                return None
            out = {}
            for k, v in value.items():
                num = isinstance(v, (int, float))  # bools are flags such as two_sided_accept
                if _KEY_RE.fullmatch(str(k)) and (num or v is None or spec == "num_any"):
                    out[k] = v if not isinstance(v, str) else self.text(v, f"{where}.{k}")
                else:
                    self.dropped_keys += 1
            return out
        if isinstance(value, str):
            return self.text(value, where)
        if value is None or isinstance(value, (int, float, bool)):
            return value
        self.dropped_keys += 1
        return None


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


def _name_private(name: str) -> bool:
    """True when a file name stem looks private, also with `_` read as `.` or space."""
    body = name.split("_", 1)[1] if name.startswith(("curve_", "run_")) else name
    if is_auto_label(body.replace("_", "-")):
        return False
    # An automatic label inside a longer name: check the label and the rest apart.
    m = re.search(r"\d{8}_\d{4}_[12]p(?:_[a-z]+\d*)*", body)
    if m and is_auto_label(m.group(0).replace("_", "-")):
        body = body[: m.start()] + "x" + body[m.end() :]
    return any(find_private(body.replace("_", sep)) for sep in ("_", ".", " "))


def _name_part(text: str, limit: int = 40) -> str:
    """The slug of a label, or "" when the label or its slug looks private."""
    if not text or find_private_text(text):
        return ""
    slug = _slug(text, limit)
    return "" if _name_private(slug) else slug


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
    d["label"] = sc.text(rec.label, f"{where} label", name=True)
    if d.get("title") is not None:
        d["title"] = sc.text(d["title"], f"{where} title", name=True)
    d["notes"] = sc.note(rec.notes, f"{where} notes")
    d["source"] = _source_kind(rec.source, CURVE_SOURCES)
    d["session_id"] = new_session
    d["measurement"] = sc.text(rec.measurement, f"{where} measurement")
    d["panels"] = [{**p, "id": sc.text(str(p["id"]), f"{where} panel id")} for p in d["panels"]]
    return d


def _scrub_run(rec: RunRecord, sc: _Scrubber, where: str, curve_names: dict[str, str]) -> dict:
    d = rec.to_dict()
    d["captured_at"] = _date_only(rec.captured_at)
    d["label"] = sc.text(rec.label, f"{where} label", name=True)
    if d.get("title") is not None:
        d["title"] = sc.text(d["title"], f"{where} title", name=True)
    d["algorithm"] = sc.text(rec.algorithm, f"{where} algorithm", name=True)
    d["notes"] = sc.note(rec.notes, f"{where} notes")
    d["source"] = _source_kind(rec.source, RUN_SOURCES)
    d["session_id"] = None
    ref = rec.curve_ref.removesuffix(".json") if rec.curve_ref else None
    d["curve_ref"] = curve_names.get(ref) if ref else None
    d["settings"] = (
        sc.allow(rec.settings, _SETTINGS_SPEC, f"{where} settings") if rec.settings else None
    )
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
    d["template_id"] = sc.text(s.template_id, "template id")
    d["setup"] = sc.text(s.setup, "setup")
    if "protocol_id" in d:
        d["protocol_id"] = sc.text(s.protocol_id, "protocol id")
    d["created_at"] = _date_only(s.created_at)
    d["updated_at"] = _date_only(s.updated_at)
    fields = {}
    for k, v in s.fields.items():
        if k not in _FIELD_KEYS:
            sc.dropped_keys += 1
            continue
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
        for k in ("id", "section", "kind", "unit"):
            if isinstance(st.get(k), str):
                st[k] = sc.text(st[k], f"{where} {k}")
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
        d["plan"] = sc.allow(d["plan"], _PLAN_SPEC, "plan")
    if "results" in d:
        results = {}
        for key, item in d["results"].items():
            if not isinstance(item, dict):
                continue
            item = sc.allow(item, _RESULT_SPEC, f"results {key}")
            for tk in ("started_at", "finished_at"):
                if tk in item:
                    item[tk] = _date_only_str(item[tk])
            for retry in item.get("retries") or []:
                if "at" in retry:
                    retry["at"] = _date_only_str(retry["at"])
            for idk, names in (("curve_id", curve_names), ("run_id", run_names)):
                if idk in item:
                    item[idk] = names.get(str(item[idk]).removesuffix(".json"))
            results[sc.text(str(key), "results key")] = item
        d["results"] = results
    if d.get("protocol_id") is None:
        d.pop("protocol_id", None)
    return d


# ---- README ----------------------------------------------------------------


def _held_power(samples) -> float | None:
    if not samples:
        return None
    # The same tail as the report. Imported here to keep this module light.
    from ..reports.analysis import tail_length

    tail = samples[-tail_length(len(samples)) :]
    return sum(s["v"] * s["i"] for s in tail) / len(tail)


def _result_lines(summary: dict, spread_text, time_text) -> list[str]:
    """The `## Results` section: the same words and numbers as the report."""
    if not summary["scenarios"]:
        return []
    lines = ["", "## Results", ""]
    for s in summary["scenarios"]:
        static = s["kind"] == "static"
        lines += [f"### {_cell(s['title'])}", "", _cell(s["headline"]), ""]
        if s["algorithms"]:
            head = ["Algorithm"]
            if static:
                head += ["Time to 95 % [s]", "Power kept [% of best]"]
            head.append("Energy harvested [% of a perfect tracker]")
            if not static:
                # A recall test has two columns for the same light: name the visit.
                lights = [x["light"] for x in s["steps"]]
                head += [
                    f"Back at 95 % after light {x['light']}"
                    + (f", {x['change']}" if lights.count(x["light"]) > 1 else "")
                    + " [s]"
                    for x in s["steps"]
                ]
            head += ["Runs counted", "Runs left out"]
            lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
            for r in s["algorithms"]:
                cells = [_cell(r["algorithm"])]
                if static:
                    cells += [time_text(r["time_s"], r["counted"]), spread_text(r["kept_pct"])]
                cells.append(spread_text(r["energy_pct"]))
                if not static:
                    for x in r["levels"]:
                        cell = time_text(x["recovery_s"], x["counted"]) if x["counted"] else "-"
                        # The time covers only the runs that got back: say how many.
                        if x["counted"] and x["recovered"] < x["counted"]:
                            cell += f", back in {x['recovered']} of {x['counted']}"
                        cells.append(cell)
                lines.append(
                    "| " + " | ".join([*cells, str(r["counted"]), str(r["left_out"])]) + " |"
                )
            lines.append("")
        for r in s["algorithms"]:
            if r.get("outcome_text"):
                lines.append(f"- {_cell(r['algorithm'])}: {r['outcome_text']}.")
        lines += [
            f"- Left out: {_cell(x['algorithm'])}, {_cell(x['run'])}: {_cell(x['reason'])}."
            for x in s["left_out"]
        ]
        lines += [f"- {_cell(x)}" for x in s["warnings"]]
        lines.append("")
    lines += ["How to read the numbers:", ""]
    return lines + [f"- {x}" for x in summary["how_to_read"]]


def _cell(text: str) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def _readme(
    name: str,
    session: dict,
    curves: dict[str, dict],
    runs: dict[str, dict],
    sc: _Scrubber,
    results_text: list[str],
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
        README_MARKER,
        "",
        f"# {_cell(session['title']) or name}",
        "",
        f"{len(curves)} curve-tracer sweeps, {len(runs)} closed-loop runs and the session "
        f"checklist, from the session of {day}. Exported by `mpp-sdk session-export`.",
        "",
        "## Setup",
        "",
    ]
    lines += [f"- {k}: {_cell(v)}" for k, v in setup if v]
    # An automatic session records its progress in the plan, not in the checklist.
    items = (session.get("plan") or {}).get("items")
    if items:
        # Operator steps are in the plan too, but they measure nothing.
        items = [i for i in items if i.get("kind") != "operator"]
        results = session.get("results") or {}
        parts = [results.get(i.get("id"), {}) for i in items]
        what, kinds = "measurements", " (sweeps and runs)"
    else:
        items = parts = session["steps"]
        what, kinds = "steps", ""
    n_done = sum(1 for p in parts if p.get("status") == "done")
    lines += [
        f"- Template `{session['template_id']}` v{session['template_version']}, "
        f"{n_done} of {len(items)} {what} done{kinds}.",
        *results_text,
        "",
        "## Files",
        "",
        "| File | Content |",
        "|------|---------|",
        "| `session.json` | The session checklist, with the curves and runs linked. |",
    ]
    if results_text:
        lines.append("| `results.json` | The results of the web page, without the chart traces. |")
    lines.append("| `metrics.csv` | The metrics of each run, one row for each run. |")
    lines.append("| `stats.csv` | Paired statistics of the static runs; empty without them. |")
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
    lines.append(f"- Dropped unknown keys: {sc.dropped_keys} (names and values are not kept).")
    lines.append("")
    return "\n".join(lines)


# ---- export ----------------------------------------------------------------


def _dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def _check_owned(out_dir: Path) -> None:
    """Allow overwrite only for a folder that an earlier export wrote."""
    sess = out_dir / "session.json"
    readme = out_dir / "README.md"
    if sess.is_symlink() or readme.is_symlink() or not sess.is_file() or not readme.is_file():
        raise BundleError("overwrite needs a folder written by session-export")
    try:
        head = readme.read_text(encoding="utf-8")[:200]
    except OSError, UnicodeDecodeError:
        head = ""
    if README_MARKER not in head:
        raise BundleError("overwrite needs a folder written by session-export")


def _replace_owned(tmp: Path, out_dir: Path, files: dict[str, str]) -> None:
    """Replace only the bundle files in `out_dir`, one file at a time.

    Other files and folders stay. All new files exist before the first move,
    so a failed write leaves the old bundle whole. Old `curve_*`, `run_*` files
    that the new bundle no longer has are removed, so no orphan stays behind.
    """
    existing = {p.name: p for p in out_dir.iterdir() if _OWNED_RE.fullmatch(p.name)}
    if any(p.is_symlink() or not p.is_file() for p in existing.values()):
        raise BundleError("a bundle file in the output folder is not a plain file")
    for fname in files:
        dest = out_dir / fname
        if dest.is_symlink() or (dest.exists() and fname not in existing):
            raise BundleError("a bundle file in the output folder is not a plain file")
    first = [f for f in files if f not in ("session.json", "README.md")]
    for fname in [*first, "session.json", "README.md"]:
        os.replace(tmp / fname, out_dir / fname)
    for fname, path in existing.items():
        if fname not in files:
            path.unlink()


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
    if name.split(".")[0].lower() in _RESERVED:
        raise BundleError("the bundle name is a reserved device name")
    if out_dir.is_symlink() or (out_dir.exists() and not out_dir.is_dir()):
        raise BundleError("the output path is not a folder")
    if out_dir.is_dir() and any(out_dir.iterdir()):
        if not overwrite:
            raise BundleError("the output folder is not empty (use overwrite)")
        _check_owned(out_dir)

    curve_sel, run_sel = select_session_records(session, curves, runs)
    ordered_curves = sorted(curve_sel.items(), key=lambda kv: (kv[1].captured_at, kv[0]))
    ordered_runs = sorted(run_sel.items(), key=lambda kv: (kv[1].captured_at, kv[0]))

    used = {"session"}
    curve_names: dict[str, str] = {}
    for n, (old, rec) in enumerate(ordered_curves, 1):
        part = _name_part(rec.label)
        curve_names[old] = _unique(f"curve_{part}" if part else f"curve_{n}", used)
    run_names: dict[str, str] = {}
    for n, (old, rec) in enumerate(ordered_runs, 1):
        label = _name_part(rec.label)
        alg = _name_part(rec.algorithm, 16)
        if not label:
            base = f"{alg}_{n}" if alg else str(n)
        else:
            base = (
                label
                if alg and alg.lower() in label.lower()
                else f"{alg}_{label}"
                if alg
                else label
            )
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
    # Built from the scrubbed records, so a rebuild from the folder gives the same files.
    # Imported here: `reports` imports this module.
    from ..reports.campaign import csv_files
    from ..reports.plain import spread_text, summarise, time_text

    records = (
        SessionRecord.from_dict(session_dict),
        {k: CurveRecord.from_dict(v) for k, v in out_curves.items()},
        {k: RunRecord.from_dict(v) for k, v in out_runs.items()},
    )
    summary = summarise(*records)
    results_text = _result_lines(summary, spread_text, time_text)
    if summary["scenarios"]:
        # Without the chart traces: their number pairs look like positions to the
        # privacy scan, and the run files have the samples.
        slim = [{k: v for k, v in s.items() if k != "chart"} for s in summary["scenarios"]]
        files["results.json"] = _dump({**summary, "scenarios": slim})
    files["README.md"] = _readme(name, session_dict, out_curves, out_runs, sc, results_text)
    files.update(csv_files(*records))

    problems = []
    for fname in files:
        stem = fname.rsplit(".", 1)[0]
        if _name_private(stem):
            problems.append(f"file name {fname}: private pattern")
    for fname, text in files.items():
        for pat in sorted({f.pattern for f in find_private(text)}):
            problems.append(f"{fname}: {pat}")
    if problems:
        raise BundleError("private data remains: " + "; ".join(problems))

    if report is not None:
        report += [f"note replaced: {w}" for w in sc.removed_notes]
        report += [f"text replaced: {w}" for w in sc.removed_text]
        if sc.dropped_keys:
            report.append(f"dropped unknown keys: {sc.dropped_keys}")

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".bundle-", dir=out_dir.parent))
    try:
        tmp_real = tmp.resolve()
        for fname, text in files.items():
            target = (tmp / fname).resolve()
            if target.parent != tmp_real:
                raise BundleError("a file name leaves the output folder")
            target.write_text(text, encoding="utf-8")
        tmp.chmod(0o755)
        if out_dir.exists():
            _replace_owned(tmp, out_dir, files)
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
