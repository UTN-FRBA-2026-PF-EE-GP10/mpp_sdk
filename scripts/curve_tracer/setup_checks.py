"""What the server can read about the bench before and during an automatic session.

Each check is read-only and never blocks a start: the runner has its own safety
checks. A value that no sensor can read is left to the operator and is not guessed."""

from __future__ import annotations

import re

from mpp_sdk.curves import library as curve_library
from mpp_sdk.io.dimmer import lamp_power_fraction
from mpp_sdk.sessions import library as session_library

FACT_FIELDS = ("lamp_position",)
"""Session fields that are worth offering again in the next session. Not
`panels_cleaned`: that is true for one day only. Not the panel names: they come
from the template, or one wrong name is copied into each later session."""

_LAST_LOOKBACK = 30


def _check(item, status: str, value: str, source: str, note: str | None = None) -> dict:
    return {
        "id": item.id,
        "title": item.title,
        "status": status,  # ok, warn or unknown
        "value": value,
        "source": source,
        "note": note,
    }


def uses_lamp(record) -> bool:
    items = (record.plan or {}).get("items", [])
    return any(i.get("lamp") or i.get("lamp_profile") for i in items)


def range_text(config: dict) -> str:
    c = config["config"]
    vin, vout = (str(c[k]).capitalize() for k in ("vin_range", "vout_range"))
    return vin if vin == vout else f"{vin} (input), {vout} (output)"


def _link(item, link: str) -> dict:
    ok = link in ("ok", "demo", "waiting for sweep")
    note = None if ok else "Power the board and plug in the probe."
    return _check(item, "ok" if ok else "warn", link, "board link", note)


def _lamp(item, lamp: dict | None) -> dict:
    source = "dimmer status"
    if lamp is None or not lamp["available"] or not lamp["link_ok"]:
        return _check(item, "warn", "no answer", source, (lamp or {}).get("error"))
    if lamp["tripped"]:
        return _check(item, "warn", "tripped", source, "The 120 s safety trip is active.")
    if lamp["mains"] is False:
        return _check(item, "warn", "no mains", source, "Plug in the mains of the dimmer.")
    if lamp["mains"] is None:
        return _check(item, "unknown", "mains not known", source)
    return _check(item, "ok", f"mains on, link ok, lamp {lamp['state']}", source)


def _adc(item, config: dict | None) -> dict:
    # The board cannot sense its jumpers, so this is the range that was set.
    source = "range set in the software, not the jumpers"
    if config is None:
        return _check(item, "unknown", "not known", source)
    value = range_text(config)
    if value.lower() != (item.expected or "").lower():
        need = f"This measurement needs {item.expected}."
        note = (
            f"{need} Move the jumpers first (docs/hardware_v1/calibration.md), "
            "then change it in Tools, Pico Config."
        )
        confirm = f"{need} The range is {value}. Start anyway?"
        return {**_check(item, "warn", value, source, note), "confirm": confirm}
    problem = config.get("last_error") or config.get("last_warning")
    return _check(item, "warn" if problem else "ok", value, source, problem)


def _angle(item: dict) -> int | None:
    if item.get("b_angle") is not None:
        return item["b_angle"]
    m = re.fullmatch(r"b(\d+)", item.get("block", ""))  # plans stored without b_angle
    return int(m[1]) if m else None


def _power(item: dict) -> float | None:
    lamp = item.get("lamp") or {}
    if lamp.get("power") is not None:
        return round(lamp["power"], 2)
    if lamp.get("alpha_deg") is not None:
        return round(lamp_power_fraction(lamp["alpha_deg"]), 2)
    return None


def light_check(record) -> dict:
    """The newest reference curve of each angle and lamp level, and what is wrong.

    A sweep that aborts is never saved, so a curve that collapses shows up as a
    failed sweep item."""
    from mpp_sdk.reports.analysis import curve_facts  # loads the report code: only when asked

    single = record.protocol_id == "single-panel"
    levels: dict[tuple, dict] = {}
    for item in (record.plan or {}).get("items", []):
        result = record.results.get(item["id"]) or {}
        if item.get("kind") != "sweep" or result.get("status") not in ("done", "failed"):
            continue
        angle, power = _angle(item), _power(item)
        row = {
            "b_angle": angle,
            "lamp_power": power,
            "curve_id": None,
            "peaks": None,
            "voc": None,
            "isc": None,
            "p_max": None,
            "note": "No complete curve: the sweep stopped early.",
        }
        where = "" if angle is None else f" at {angle} degrees"
        if result["status"] == "done" and result.get("curve_id"):
            path = curve_library.default_dir() / f"{result['curve_id']}.json"
            try:
                facts = curve_facts(curve_library.load(path))
            except OSError, ValueError:
                continue  # deleted or damaged: nothing to say about the light
            if facts is not None and facts.p_max > 0:
                peaks = facts.n_local_max
                # Two peaks are normal when panel B is tilted.
                bad = peaks > 1 and (single or angle == 90)
                row |= {
                    "curve_id": result["curve_id"],
                    "peaks": peaks,
                    "voc": facts.voc,
                    "isc": facts.isc,
                    "p_max": facts.p_max,
                    "note": f"Second power peak{where}: the light is not even. "
                    "Move or aim the lamp before the next session."
                    if bad
                    else None,
                }
        levels[(angle, power)] = row
    rows = list(levels.values())
    status = "unknown" if not rows else "warn" if any(r["note"] for r in rows) else "ok"
    return {"status": status, "levels": rows}


def _light(item, record) -> dict:
    source = "reference curves of this session"
    rows = light_check(record)["levels"] if record is not None else []
    if item.id == "light-calibration":
        rows = [r for r in rows if r["b_angle"] == 90 and r["peaks"]]
        value = "one power peak at 90 degrees"
        bad = [r for r in rows if r["note"]]
        if bad:
            value = f"{max(r['peaks'] for r in bad)} power peaks at 90 degrees"
    else:
        bad = [r for r in rows if r["peaks"] is None]
        value = "; ".join(
            f"{_level(r)}: Voc {r['voc']:.1f} V, Isc {r['isc']:.2f} A, Pmax {r['p_max']:.2f} W"
            for r in rows
            if r["peaks"]
        )
    if not rows:
        return _check(item, "unknown", "checked after the first sweeps", source)
    note = bad[0]["note"] if bad else None
    return _check(item, "warn" if bad else "ok", value or "no complete curve", source, note)


def _level(row: dict) -> str:
    lamp = "no lamp" if row["lamp_power"] is None else f"lamp {100 * row['lamp_power']:.0f} %"
    return lamp if row["b_angle"] is None else f"{row['b_angle']} degrees, {lamp}"


def auto_checks(protocol, *, needs_lamp: bool, link: str, lamp, config, record) -> list[dict]:
    out = []
    for item in protocol.setup:
        if item.kind != "auto":
            continue
        if item.check == "link":
            out.append(_link(item, link))
        elif item.check == "lamp_link" and needs_lamp:
            out.append(_lamp(item, lamp))
        elif item.check == "adc_range":
            out.append(_adc(item, config))
        elif item.check == "light" and needs_lamp:
            out.append(_light(item, record))
    return out


def operator_items(protocol, record, *, needs_lamp: bool) -> list[dict]:
    """What the software cannot read. Facts that the session already has are left out."""
    out = [
        {"id": i.id, "kind": i.kind, "text": i.how if i.kind == "safety" else _short(i)}
        for i in protocol.setup
        if i.kind == "remind" or (i.kind == "safety" and needs_lamp)
    ]
    fields = record.fields if record is not None else {}
    missing = [
        ("distance", "lamp to panel distance", record is not None and record.distance_cm),
        ("lamp_position", "lamp position", fields.get("lamp_position")),
        ("panels_cleaned", "panels cleaned or not", fields.get("panels_cleaned")),
    ]
    return out + [{"id": k, "kind": "fact", "text": t} for k, t, known in missing if not known]


def _short(item) -> str:
    return f"{item.title}: {item.expected}" if item.expected else item.title


def last_facts(protocol, skip_id: str | None = None) -> dict | None:
    """Facts of the newest earlier session with results and the same number of panels."""
    single = protocol.id == "single-panel"
    paths = sorted(session_library.default_dir().glob("*.json"), reverse=True)
    for path in [p for p in paths if p.stem != skip_id][:_LAST_LOOKBACK]:
        try:
            record = session_library.load(path)
        except OSError, ValueError:
            continue
        # A plan that never started holds facts that nobody confirmed.
        if not record.results:
            continue
        if not record.protocol_id or (record.protocol_id == "single-panel") != single:
            continue
        fields = {k: record.fields[k] for k in FACT_FIELDS if record.fields.get(k)}
        return {"fields": fields, "distance_cm": record.distance_cm}
    return None
