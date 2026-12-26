"""What the server fills in by itself before and during an automatic session."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from mpp_sdk.curves import CurveRecord
from mpp_sdk.sessions import get_protocol
from mpp_sdk.sessions import library as sessions
from mpp_sdk.sessions.protocol import SetupItem
from scripts.curve_tracer import setup_checks as sc
from tests.test_curve_tracer_auto_session import rig, small_plan  # noqa: F401

TWO = get_protocol("two-panel-angles-passes")
LAMP = {
    "available": True,
    "link_ok": True,
    "tripped": False,
    "mains": True,
    "state": "off",
    "error": None,
}
ONE_PEAK = [(0, 0.5), (10, 0.5), (30, 0.4), (36, 0.1), (40, 0)]
TWO_PEAKS = [(0, 0.5), (15, 0.5), (18, 0.2), (32, 0.19), (36, 0.1), (40, 0)]


def config(vin="mid", vout="mid", **kw):
    ranges = {"vin_range": vin, "vout_range": vout}
    return {"config": ranges, "last_error": None, "last_warning": None, **kw}


def checks(**kw):
    args = {"needs_lamp": True, "link": "ok", "lamp": LAMP, "config": config(), "record": None}
    return {c["id"]: c for c in sc.auto_checks(TWO, **(args | kw))}


def test_healthy_bench_needs_no_tick():
    got = checks()
    assert {k: c["status"] for k, c in got.items()} == {
        "adc-range": "ok",
        "link": "ok",
        "lamp": "ok",
        "light-calibration": "unknown",
        "light-levels": "unknown",
    }
    assert got["adc-range"]["value"] == "Mid"
    assert all(c["source"] for c in got.values())


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"link_ok": False}, "no answer"),
        ({"tripped": True}, "tripped"),
        ({"mains": False}, "no mains"),
    ],
)
def test_lamp_problems(change, text):
    lamp = checks(lamp=LAMP | change)["lamp"]
    assert lamp["status"] == "warn" and lamp["value"] == text


def test_wrong_or_unconfirmed_range_and_lost_link():
    adc = checks(config=config("low", "mid"))["adc-range"]
    assert adc["status"] == "warn" and adc["value"] == "Low (input), Mid (output)"
    assert "needs Mid" in adc["note"] and "jumpers first" in adc["note"]
    assert "Start anyway?" in adc["confirm"]
    assert checks(config=config(last_warning="NOT confirmed"))["adc-range"]["status"] == "warn"
    assert checks(config=None)["adc-range"]["status"] == "unknown"
    assert checks(link="error: no valid frames")["link"]["status"] == "warn"


def test_no_lamp_checks_without_a_lamp():
    assert set(checks(needs_lamp=False)) == {"adc-range", "link"}


def light_record(tmp_path, monkeypatch, items):
    """A session with one sweep per (angle, power, points); points None is a failed sweep."""
    from datetime import UTC, datetime

    from mpp_sdk.curves import library

    monkeypatch.setenv("MPP_SDK_CURVE_DIR", str(tmp_path))
    plan, results = [], {}
    for n, (angle, power, points) in enumerate(items):
        key = f"s{n}"
        plan.append({"id": key, "kind": "sweep", "b_angle": angle, "lamp": {"power": power}})
        results[key] = {"status": "failed"}
        if points:
            curve = CurveRecord(
                label=key,
                measurement="baseline",
                panels=(),
                captured_at=datetime(2026, 1, 1, tzinfo=UTC),
                source="hardware",
                points=tuple(points),
            )
            results[key] = {"status": "done", "curve_id": library.save(curve).stem}
    return SimpleNamespace(protocol_id=TWO.id, plan={"items": plan}, results=results, fields={})


def test_light_check_flags_a_second_peak_only_at_90(tmp_path, monkeypatch):
    items = [(90, 0.59, TWO_PEAKS), (57, 0.59, TWO_PEAKS)]
    record = light_record(tmp_path, monkeypatch, items)
    out = sc.light_check(record)
    assert out["status"] == "warn"
    assert [r["peaks"] for r in out["levels"]] == [2, 2]
    assert "Second power peak at 90 degrees" in out["levels"][0]["note"]
    assert out["levels"][1]["note"] is None
    assert checks(record=record)["light-calibration"]["status"] == "warn"


def test_light_check_uses_the_newest_curve_and_reports_each_level(tmp_path, monkeypatch):
    items = [(90, 0.59, TWO_PEAKS), (90, 0.59, ONE_PEAK), (90, 0.25, None)]
    record = light_record(tmp_path, monkeypatch, items)
    good, collapsed = sc.light_check(record)["levels"]
    assert good["peaks"] == 1 and good["note"] is None
    assert (good["voc"], good["isc"], good["p_max"]) == (40, 0.5, 12)
    assert collapsed["peaks"] is None and "No complete curve" in collapsed["note"]
    got = checks(record=record)
    assert got["light-calibration"]["status"] == "ok"
    assert got["light-levels"]["status"] == "warn"
    assert "lamp 59 %: Voc 40.0 V, Isc 0.50 A, Pmax 12.00 W" in got["light-levels"]["value"]


def test_operator_items_keep_the_safety_line():
    kinds = [i["kind"] for i in sc.operator_items(TWO, None, needs_lamp=True)]
    assert kinds.count("safety") == 1 and kinds.count("fact") == 3
    assert "safety" not in [i["kind"] for i in sc.operator_items(TWO, None, needs_lamp=False)]


def test_unknown_kind_is_refused():
    with pytest.raises(ValueError, match="kind"):
        SetupItem("a", "A", "", None, "", kind="nope")


def test_routes_facts_and_last_session(rig):  # noqa: F811
    first = rig.create("two-panel-angles-passes", fields={"lamp_position": "mark 2"}).json()["id"]
    second = rig.create("two-panel-angles-passes", distance_cm=42).json()["id"]
    _mark_started(first)
    _mark_started(second)
    body = rig.client.get(f"/api/setup-checks?session_id={second}").json()
    assert body["last"]["fields"]["lamp_position"] == "mark 2"
    assert "distance" not in [i["id"] for i in body["operator"]]
    # A session never offers its own values as the last ones.
    body = rig.client.get(f"/api/setup-checks?session_id={first}").json()
    assert body["last"]["distance_cm"] == 42
    assert rig.client.get("/api/setup-checks").status_code == 400
    assert rig.client.get("/api/setup-checks?protocol_id=nope").status_code == 404


def _mark_started(sid):
    from scripts.curve_tracer.library_paths import _session_path

    record = sessions.load(_session_path(sid))
    sessions.update(replace(record, results={"sweep": {"status": "done"}}))


def test_a_session_that_never_started_gives_no_facts(rig):  # noqa: F811
    started = rig.create("two-panel-angles-passes", fields={"lamp_position": "mark 2"}).json()["id"]
    _mark_started(started)
    rig.create("two-panel-angles-passes", fields={"lamp_position": "never used"})
    assert sc.last_facts(TWO)["fields"]["lamp_position"] == "mark 2"


def test_panel_names_come_from_the_template_not_the_last_session(rig):  # noqa: F811
    wrong = {"panel_a": "Old A", "panel_b": "Old B"}
    _mark_started(rig.create("two-panel-angles-passes", fields=wrong).json()["id"])
    fields = rig.create("two-panel-angles-passes").json()["fields"]
    assert fields["panel_a"] == "Luxen LN-10P, 10 W"
    assert fields["panel_b"] == "Solartec SOL10-36-M, 10 W"


def test_light_route_reads_the_session_sweeps(rig):  # noqa: F811
    sid = small_plan(rig, keep=1)
    assert rig.client.get(f"/api/sessions/{sid}/light-check").json()["levels"] == []
    rig.post(sid, "start")
    rig.wait(sid, ("done",))
    (row,) = rig.client.get(f"/api/sessions/{sid}/light-check").json()["levels"]
    assert row["peaks"] == 1 and row["p_max"] > 0


def test_session_without_the_new_fields_still_works(rig):  # noqa: F811
    from scripts.curve_tracer.library_paths import _session_path

    sid = small_plan(rig, "two-panel-angles-passes", keep=1)
    record = sessions.load(_session_path(sid))
    new = ("lamp_position", "panels_cleaned")
    old = {k: v for k, v in record.fields.items() if k not in new}
    sessions.update(replace(record, fields=old))
    r = rig.client.get(f"/api/setup-checks?session_id={sid}")
    assert r.status_code == 200
    assert {"lamp_position", "panels_cleaned"} <= {i["id"] for i in r.json()["operator"]}
    assert rig.client.get(f"/api/sessions/{sid}").json()["fields"] == old


def test_start_records_the_ranges_in_use(tmp_path, monkeypatch):
    """Only outside demo mode, so the route is built here with a fake runner."""
    import threading

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from mpp_sdk.sessions import get_template
    from scripts.curve_tracer.routes_auto import register_auto_routes

    monkeypatch.setenv("MPP_SDK_SESSION_DIR", str(tmp_path))
    record = sessions.create(get_template("full-setup-characterization"), "t")
    app = FastAPI()
    register_auto_routes(
        app,
        runner=SimpleNamespace(bind=lambda io: None, start=lambda sid: {}, active=lambda: False),
        cache=None,
        commands=None,
        run_cache=SimpleNamespace(snapshot=None, set_lamp_check=None, add_lamp_command=None),
        lamp=None,
        lamp_steps=None,
        patch_lock=threading.Lock(),
        get_template=get_template,
        demo=False,
        config_cache=SimpleNamespace(snapshot=lambda: config("low", "mid")),
    )
    assert TestClient(app).post(f"/api/sessions/{record.id}/auto/start").status_code == 200
    stored = sessions.load(tmp_path / f"{record.id}.json")
    assert stored.fields["adc_range"] == "Low (input), Mid (output)"


def test_the_bundle_keeps_the_new_facts():
    from mpp_sdk.sessions.export import _FIELD_KEYS

    assert {"lamp_position", "panels_cleaned"} <= _FIELD_KEYS
