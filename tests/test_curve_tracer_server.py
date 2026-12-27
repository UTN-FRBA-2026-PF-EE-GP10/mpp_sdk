"""Unit tests for scripts/curve_tracer_server.py's FastAPI routes.

`fastapi` (and its `httpx2`-backed `TestClient`) live behind the optional
``[web]`` extra - skip cleanly if it isn't installed, same convention this
repo already uses for pvlib-dependent tests. No hardware/`spidev` needed:
`create_app()` takes a `_SweepCache`/command queue directly, and only
`_poll_loop` (never called here) touches `SpiMcuSource`.
"""

import json
import queue
import sys
import threading
import time
import types
from dataclasses import replace
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

import scripts.curve_tracer_server as server_module  # noqa: E402
from harness.common import AlgorithmSpec, algorithm_specs  # noqa: E402
from mpp_sdk import IdealSingleDiode  # noqa: E402
from mpp_sdk.curves import CurveRecord, PanelSetup, save  # noqa: E402
from mpp_sdk.curves import library as curve_library  # noqa: E402
from mpp_sdk.curves.record import now_utc  # noqa: E402
from mpp_sdk.io.sweep_source import SweepPoints  # noqa: E402
from mpp_sdk.runs import RunRecord, RunSample  # noqa: E402
from mpp_sdk.runs import load as load_run  # noqa: E402
from mpp_sdk.runs import save as save_run  # noqa: E402
from mpp_sdk.sessions import FieldDef, get_template, list_templates  # noqa: E402
from scripts.curve_tracer_server import (  # noqa: E402
    _CURVE_LABEL_MAX_LEN,
    _DEFAULT_I_MAX,
    _DEFAULT_RUN_DURATION_S,
    _DEFAULT_V_MAX,
    _DEFAULT_V_OUT_MAX,
    _MAX_BATCH_DELETE_IDS,
    _MAX_RUN_DURATION_S,
    _PANEL_MANUFACTURER_MAX_LEN,
    _PANEL_MODEL_MAX_LEN,
    _PANEL_NAME_MAX_LEN,
    _PANEL_NOTES_MAX_LEN,
    _RUN_LABEL_MAX_LEN,
    _SESSION_FIELD_VALUE_MAX_LEN,
    _SESSION_NOTES_MAX_LEN,
    _SESSION_TITLE_MAX_LEN,
    _SWEEP_PENDING_TIMEOUT_S,
    _curve_path,
    _downsample_samples,
    _LiveRunCache,
    _make_simulated_source,
    _panel_path,
    _poll_loop,
    _run_live,
    _run_path,
    _run_simulated,
    _RunRequest,
    _session_path,
    _StartRunRequest,
    _SweepCache,
    create_app,
)


def _make_client(monkeypatch, tmp_path, *, demo=False):
    """Shared by `client` and `demo_client` below - see `client`'s
    docstring for the directory-isolation reasoning. Always wires up the
    live-run objects (`run_cache`/`run_requests`/`stop_event`) too, even
    for tests that never touch `/api/runs/start` - `create_app` defaults
    them to fresh instances anyway, so exposing the real ones costs
    nothing and lets a run-focused test reach them directly."""
    monkeypatch.setenv("MPP_SDK_CURVE_DIR", str(tmp_path))
    run_dir = tmp_path / "runs"
    monkeypatch.setenv("MPP_SDK_RUN_DIR", str(run_dir))
    session_dir = tmp_path / "sessions"
    monkeypatch.setenv("MPP_SDK_SESSION_DIR", str(session_dir))
    panel_dir = tmp_path / "panels"
    monkeypatch.setenv("MPP_SDK_PANEL_DIR", str(panel_dir))
    cache = _SweepCache()
    commands: queue.Queue[str] = queue.Queue()
    run_cache = _LiveRunCache()
    run_requests: queue.Queue[_RunRequest] = queue.Queue()
    stop_event = threading.Event()
    app = create_app(
        cache,
        commands,
        demo=demo,
        run_cache=run_cache,
        run_requests=run_requests,
        stop_event=stop_event,
    )
    test_client = TestClient(app)
    test_client.cache = cache  # type: ignore[attr-defined]
    test_client.commands = commands  # type: ignore[attr-defined]
    test_client.run_dir = run_dir  # type: ignore[attr-defined]
    test_client.session_dir = session_dir  # type: ignore[attr-defined]
    test_client.panel_dir = panel_dir  # type: ignore[attr-defined]
    test_client.run_cache = run_cache  # type: ignore[attr-defined]
    test_client.run_requests = run_requests  # type: ignore[attr-defined]
    test_client.stop_event = stop_event  # type: ignore[attr-defined]
    return test_client


@pytest.fixture
def client(monkeypatch, tmp_path):
    """A TestClient against a fresh, hardware-free app: `default_dir()`
    (via `MPP_SDK_CURVE_DIR`/`MPP_SDK_RUN_DIR`) points at isolated
    directories under tmp_path, and the returned `cache` lets a test drive
    `/api/data` directly, the same way `_poll_loop` would.

    Curves and runs get separate directories (tmp_path itself, and a
    `runs/` subdirectory) - both glob `*.json` in their own default_dir(),
    and sharing one directory would make each listing pick up the other's
    files."""
    with _make_client(monkeypatch, tmp_path) as test_client:
        yield test_client


@pytest.fixture
def demo_client(monkeypatch, tmp_path):
    """Same as `client`, but built with `demo=True` - for the one thing
    that differs in demo mode: `POST /api/runs/start` must refuse (no
    board), same as running the real server with `--demo`."""
    with _make_client(monkeypatch, tmp_path, demo=True) as test_client:
        yield test_client


class _FakeProgress:
    def __init__(self, index, voltage, current, active, final_point=False):
        self.index, self.voltage, self.current = index, voltage, current
        self.active, self.final_point = active, final_point


def _save(
    directory, label="t", measurement="baseline", points=((21.3, 0.006), (18.0, 0.195)), **overrides
):
    fields = {
        "captured_at": now_utc(),
        "label": label,
        "measurement": measurement,
        "panels": (PanelSetup(id="A", tilt_deg=0),),
        "points": tuple(points),
    }
    fields.update(overrides)
    return save(CurveRecord(**fields), directory=directory)


def _save_run(directory, label="run", algorithm="P&O", samples=None, **overrides):
    if samples is None:
        samples = (
            RunSample(t=0.0, voltage=20.0, current=0.05, duty=0.5),
            RunSample(t=0.1, voltage=18.0, current=0.10, duty=0.55),
        )
    fields = {
        "captured_at": now_utc(),
        "label": label,
        "algorithm": algorithm,
        "samples": tuple(samples),
        "curve_ref": None,
        "aborted": False,
        "notes": "",
    }
    fields.update(overrides)
    return save_run(RunRecord(**fields), directory=directory)


# ------------------------------------------------------------------
# GET /api/data
# ------------------------------------------------------------------


def test_data_defaults_before_anything_is_cached(client):
    r = client.get("/api/data")
    assert r.status_code == 200
    assert r.json() == {
        "points": [],
        "partial": [],
        "active": False,
        "link": "no data yet",
        "seq": 0,
        "sweep_id": client.cache.boot_id,
        "command_error": None,
        "incomplete": False,
        "psu_alert": None,
        "demo_source": False,
        "lamp_phase": None,
        "lamp_warmup_left_s": None,
    }


def test_data_reflects_a_completed_sweep_in_milliamps(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    payload = client.get("/api/data").json()
    assert payload["points"] == [{"x": 21.3, "y": 6.0}, {"x": 18.0, "y": 195.0}]
    assert payload["link"] == "ok"
    assert payload["seq"] == 1


def test_data_reflects_live_progress_while_active(client):
    client.cache.set_progress(_FakeProgress(0, 21.3, 0.006, active=True))
    payload = client.get("/api/data").json()
    assert payload["active"] is True
    assert payload["partial"] == [{"x": 21.3, "y": 6.0}]


def test_a_zero_point_sweep_clears_a_previous_sweeps_stale_partial(client):
    """A sweep that aborts with zero points (e.g. auto_range() finds no
    panel) publishes only one inactive update, with no preceding
    active=True calls of its own - `partial` must not keep serving the
    previous, unrelated sweep's leftover points as if they belonged to
    this (empty) one."""
    client.cache.set_progress(_FakeProgress(0, 21.3, 0.006, active=True))
    client.cache.set_progress(_FakeProgress(1, 20.1, 0.105, active=True))

    client.cache.set_progress(_FakeProgress(255, 0.0, 0.0, active=False, final_point=True))

    payload = client.get("/api/data").json()
    assert payload["active"] is False
    assert payload["partial"] == []


def test_an_index_below_the_high_water_mark_starts_a_new_sweep(client):
    """A new sweep's own early point (low index) arriving while the cache
    still thinks the previous, higher-indexed sweep is active must replace
    `partial`, not merge with it - see set_progress()'s comment on why
    index==0 alone isn't a reliable "new sweep" signal."""
    client.cache.set_progress(_FakeProgress(5, 15.0, 0.050, active=True))
    client.cache.set_progress(_FakeProgress(6, 14.5, 0.060, active=True))

    # Next sweep's first observed point - index 1, well below the previous
    # sweep's high-water mark of 6 - arrives while `active` is still True
    # (no intervening inactive update, matching how a fast next sweep can
    # actually be observed by a lossy poller).
    client.cache.set_progress(_FakeProgress(1, 21.0, 0.010, active=True))

    payload = client.get("/api/data").json()
    assert payload["active"] is True
    assert payload["partial"] == [{"x": 21.0, "y": 10.0}]


def test_redelivering_the_current_max_index_does_not_reset_partial(client):
    """poll_sweep_progress() is peek-not-consume (see SpiMcuSource /
    DemoSweepSource docstrings) - a slow poller can observe the same
    in-progress point more than once before the sweep advances. That must
    not be mistaken for a new sweep starting (the reset condition is
    index < max, strictly), and must not lose earlier points."""
    client.cache.set_progress(_FakeProgress(0, 21.3, 0.006, active=True))
    client.cache.set_progress(_FakeProgress(1, 20.1, 0.105, active=True))

    # Same index (1) delivered again, same sweep still active.
    client.cache.set_progress(_FakeProgress(1, 20.1, 0.105, active=True))

    payload = client.get("/api/data").json()
    assert payload["active"] is True
    assert payload["partial"] == [
        {"x": 21.3, "y": 6.0},
        {"x": 20.1, "y": 105.0},
    ]


# ------------------------------------------------------------------
# GET /api/measurement-kinds
# ------------------------------------------------------------------


def test_measurement_kinds_returns_the_seed_vocabulary(client):
    r = client.get("/api/measurement-kinds")
    assert r.status_code == 200
    assert "baseline" in r.json()
    assert "tilted" in r.json()


# ------------------------------------------------------------------
# GET /api/run-config
# ------------------------------------------------------------------


def test_run_config_lists_the_registered_roster(client):
    r = client.get("/api/run-config")
    assert r.status_code == 200
    assert r.json()["algorithms"] == [s.label for s in algorithm_specs()]


def test_run_config_matches_what_start_run_will_accept(client):
    # POST /api/runs/start matches algorithm names case-insensitively
    # against algorithm_specs() - this pins that the served roster is
    # drawn from that exact same source, not a hand-copied list that
    # could drift from it.
    labels = client.get("/api/run-config").json()["algorithms"]
    assert len(labels) == len(algorithm_specs())
    assert all(label.lower() in {s.label.lower() for s in algorithm_specs()} for label in labels)


def test_run_config_serves_the_bounds_a_run_is_actually_held_to(client):
    """The page shows these before starting something that drives a power
    converter, so they have to be the values the server enforces rather
    than a copy that can drift."""
    body = client.get("/api/run-config").json()
    assert body["max_duration_s"] == _MAX_RUN_DURATION_S
    assert body["default_v_max"] == _DEFAULT_V_MAX
    assert body["default_i_max"] == _DEFAULT_I_MAX
    assert body["default_v_out_max"] == _DEFAULT_V_OUT_MAX

    # A start request that omits the limits must be held to exactly these.
    assert _StartRunRequest(algorithm="P&O").v_max == body["default_v_max"]
    assert _StartRunRequest(algorithm="P&O").i_max == body["default_i_max"]
    assert _StartRunRequest(algorithm="P&O").v_out_max == body["default_v_out_max"]


# ------------------------------------------------------------------
# GET /api/curves
# ------------------------------------------------------------------


def test_curves_empty_library_returns_empty_list(client):
    assert client.get("/api/curves").json() == []


def test_curves_lists_saved_records_with_stats(client, tmp_path):
    _save(tmp_path, label="both flat", points=((21.3, 0.006), (18.0, 0.195), (8.0, 0.215)))
    entries = client.get("/api/curves").json()
    assert len(entries) == 1
    entry = entries[0]
    assert entry["label"] == "both flat"
    assert entry["measurement"] == "baseline"
    assert entry["n_points"] == 3
    assert entry["voc"] == pytest.approx(21.3)
    assert entry["isc"] == pytest.approx(0.215)
    assert entry["panels"] == [{"id": "A", "tilt_deg": 0}]


def test_curves_reports_points_in_amps_matching_the_saved_record(client, tmp_path):
    """GET /api/curves must stay internally consistent with its own
    voc/isc/p_mpp (amps/volts/watts) - unlike GET /api/data, which reports
    current in milliamps for the live-capture UI."""
    points = ((21.3, 0.006), (18.0, 0.195), (8.0, 0.215))
    _save(tmp_path, label="both flat", points=points)
    entry = client.get("/api/curves").json()[0]
    assert entry["points"] == [{"v": v, "i": i} for v, i in points]


def test_curves_reports_a_malformed_file_without_failing_the_whole_list(client, tmp_path):
    (tmp_path / "bad.json").write_text("not json")
    _save(tmp_path, label="good")
    entries = client.get("/api/curves").json()
    by_label_or_error = {e.get("label", e.get("error")) for e in entries}
    assert "good" in by_label_or_error
    assert any("error" in e for e in entries)


def test_curves_include_an_id_matching_the_filename_stem(client, tmp_path):
    path = _save(tmp_path, label="both flat")
    entry = client.get("/api/curves").json()[0]
    assert entry["id"] == path.stem


def test_curves_reports_session_id_when_present(client, tmp_path):
    _save(tmp_path, label="both flat", session_id="20260101T000000Z-a-session")
    entry = client.get("/api/curves").json()[0]
    assert entry["session_id"] == "20260101T000000Z-a-session"


def test_curves_reports_session_id_as_none_when_absent(client, tmp_path):
    _save(tmp_path, label="both flat")
    entry = client.get("/api/curves").json()[0]
    assert entry["session_id"] is None


# ------------------------------------------------------------------
# DELETE /api/curves/{id}
# ------------------------------------------------------------------


def test_delete_curve_removes_the_file(client, tmp_path):
    path = _save(tmp_path, label="both flat")
    r = client.delete(f"/api/curves/{path.stem}")
    assert r.status_code == 204
    assert not path.exists()
    assert client.get("/api/curves").json() == []


def test_delete_curve_unknown_id_is_404(client):
    r = client.delete("/api/curves/does-not-exist")
    assert r.status_code == 404


def test_delete_curve_rejects_an_id_with_disallowed_characters(client):
    r = client.delete("/api/curves/weird id")
    assert r.status_code == 400


def test_curve_path_rejects_an_id_containing_a_slash(client):
    with pytest.raises(fastapi.HTTPException) as exc_info:
        _curve_path("../secret")
    assert exc_info.value.status_code == 400


# ------------------------------------------------------------------
# POST /api/curves/delete-batch
# ------------------------------------------------------------------


def test_delete_curves_batch_removes_every_file(client, tmp_path):
    a = _save(tmp_path, label="a")
    b = _save(tmp_path, label="b")
    r = client.post("/api/curves/delete-batch", json={"ids": [a.stem, b.stem]})
    assert r.status_code == 200
    assert sorted(r.json()["deleted"]) == sorted([a.stem, b.stem])
    assert r.json()["failed"] == []
    assert not a.exists()
    assert not b.exists()


def test_delete_curves_batch_reports_an_invalid_id_as_failed_not_a_500(client):
    r = client.post("/api/curves/delete-batch", json={"ids": ["weird id"]})
    assert r.status_code == 200
    assert r.json()["deleted"] == []
    assert r.json()["failed"] == [{"id": "weird id", "error": "invalid curve id"}]


def test_delete_curves_batch_reports_an_unknown_id_as_failed(client):
    r = client.post("/api/curves/delete-batch", json={"ids": ["does-not-exist"]})
    assert r.status_code == 200
    assert r.json()["deleted"] == []
    assert r.json()["failed"] == [{"id": "does-not-exist", "error": "curve not found"}]


def test_delete_curves_batch_mixed_result_deletes_the_good_ones_and_reports_the_rest(
    client, tmp_path
):
    ok = _save(tmp_path, label="ok")
    r = client.post(
        "/api/curves/delete-batch",
        json={"ids": [ok.stem, "does-not-exist", "weird id"]},
    )
    assert r.status_code == 200
    assert r.json()["deleted"] == [ok.stem]
    failed_ids = {entry["id"] for entry in r.json()["failed"]}
    assert failed_ids == {"does-not-exist", "weird id"}
    assert not ok.exists()


def test_delete_curves_batch_reports_a_filesystem_error_and_keeps_going(
    client, tmp_path, monkeypatch
):
    """One file that cannot be removed (permissions, disk) must be reported
    as failed, not turn the whole request into a 500 that skips the rest."""
    stuck = _save(tmp_path, label="stuck")
    ok = _save(tmp_path, label="ok")
    real_delete = curve_library.delete

    def flaky_delete(path):
        if path.stem == stuck.stem:
            raise PermissionError(13, "Permission denied")
        real_delete(path)

    monkeypatch.setattr(curve_library, "delete", flaky_delete)
    r = client.post("/api/curves/delete-batch", json={"ids": [stuck.stem, ok.stem]})
    assert r.status_code == 200
    assert r.json()["deleted"] == [ok.stem]
    assert [f["id"] for f in r.json()["failed"]] == [stuck.stem]
    assert stuck.exists()
    assert not ok.exists()


def test_delete_curves_batch_ignores_a_repeated_id(client, tmp_path):
    a = _save(tmp_path, label="a")
    r = client.post("/api/curves/delete-batch", json={"ids": [a.stem, a.stem]})
    assert r.json() == {"deleted": [a.stem], "failed": []}


def test_delete_curves_batch_empty_list_is_a_no_op(client):
    r = client.post("/api/curves/delete-batch", json={"ids": []})
    assert r.status_code == 200
    assert r.json() == {"deleted": [], "failed": []}


def test_delete_curves_batch_over_the_limit_is_rejected_with_400(client):
    ids = [f"id-{i}" for i in range(_MAX_BATCH_DELETE_IDS + 1)]
    r = client.post("/api/curves/delete-batch", json={"ids": ids})
    assert r.status_code == 400


# ------------------------------------------------------------------
# POST /api/save-curve
# ------------------------------------------------------------------


def test_save_curve_without_a_captured_sweep_returns_409(client):
    r = client.post("/api/save-curve", json={"label": "x", "measurement": "baseline"})
    assert r.status_code == 409


def test_save_curve_with_the_current_sweep_id_saves_and_returns_it(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    sweep_id = client.get("/api/data").json()["sweep_id"]
    r = client.post("/api/save-curve", json={"label": "x", "sweep_id": sweep_id})
    assert r.status_code == 200
    assert r.json()["sweep_id"] == sweep_id
    r = client.post("/api/save-curve", json={"label": "x", "sweep_id": str(sweep_id)})
    assert r.status_code == 422


def test_save_curve_with_a_stale_sweep_id_returns_409_and_saves_nothing(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    stale = client.get("/api/data").json()["sweep_id"]
    client.cache.set([(21.0, 0.007), (17.0, 0.2)], "ok")
    r = client.post("/api/save-curve", json={"label": "x", "sweep_id": stale})
    assert r.status_code == 409
    assert "nothing was saved" in r.json()["detail"]
    assert client.get("/api/curves").json() == []


def test_save_curve_stores_distance_and_any_tilt(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    body = {"label": "x", "panels": [{"id": "B", "tilt_deg": 52}], "distance_cm": 35.5}
    r = client.post("/api/save-curve", json=body)
    assert r.status_code == 200
    saved = client.get("/api/curves").json()[0]
    assert saved["distance_cm"] == 35.5 and saved["panels"][0]["tilt_deg"] == 52
    assert client.post("/api/save-curve", json={**body, "distance_cm": 0}).status_code == 422


def test_save_curve_round_trips(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    r = client.post(
        "/api/save-curve",
        json={
            "label": "both flat",
            "measurement": "baseline",
            "panels": [{"id": "A", "tilt_deg": 0}],
            "notes": "",
        },
    )
    assert r.status_code == 200
    assert Path(r.json()["path"]).exists()


def test_save_curve_defaults_measurement_and_panels_when_omitted(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    r = client.post("/api/save-curve", json={})
    assert r.status_code == 200


def test_save_curve_response_includes_the_new_curves_id(client):
    """The client needs the id (not just the path) to link the new curve
    straight into a session step right after saving it - see
    SessionView's "Capture into this step"."""
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    r = client.post("/api/save-curve", json={"label": "x", "measurement": "baseline"})
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == Path(body["path"]).stem


def test_save_curve_stamps_the_active_session_from_the_request(client):
    session_id = _create_session(client).json()["id"]
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    r = client.post(
        "/api/save-curve",
        json={"label": "x", "measurement": "baseline", "session_id": session_id},
    )
    assert r.status_code == 200
    saved = json.loads(Path(r.json()["path"]).read_text())
    assert saved["session_id"] == session_id
    assert client.get("/api/curves").json()[0]["session_id"] == session_id


def test_save_curve_without_an_active_session_stamps_none(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    r = client.post("/api/save-curve", json={"label": "x", "measurement": "baseline"})
    assert r.status_code == 200
    saved = json.loads(Path(r.json()["path"]).read_text())
    assert saved["session_id"] is None


def test_save_curve_rejects_an_unknown_active_session_id(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    r = client.post(
        "/api/save-curve",
        json={"label": "x", "measurement": "baseline", "session_id": "does-not-exist"},
    )
    assert r.status_code == 404
    # Nothing saved - a rejected active session must not silently save an
    # unstamped curve either.
    assert client.get("/api/curves").json() == []


def test_save_curve_rejects_an_active_session_id_with_disallowed_characters(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    r = client.post(
        "/api/save-curve",
        json={"label": "x", "measurement": "baseline", "session_id": "../../etc/passwd"},
    )
    assert r.status_code == 400
    assert client.get("/api/curves").json() == []


def test_save_curve_rejects_an_empty_active_session_id_rather_than_stamping_it(client):
    """ "" is not "no session" (that is null/omitted): stamping it would
    file the curve under an id no session can ever have."""
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    r = client.post(
        "/api/save-curve",
        json={"label": "x", "measurement": "baseline", "session_id": ""},
    )
    assert r.status_code == 400
    assert client.get("/api/curves").json() == []


# ------------------------------------------------------------------
# POST /api/start-sweep, /api/release-relay
# ------------------------------------------------------------------


def test_start_sweep_enqueues_the_command(client):
    r = client.post("/api/start-sweep")
    assert r.status_code == 204
    assert client.commands.get_nowait() == "start_sweep"


def test_release_relay_enqueues_the_command(client):
    r = client.post("/api/release-relay")
    assert r.status_code == 204
    assert client.commands.get_nowait() == "release_relay"


def test_start_sweep_refuses_while_a_hardware_run_is_in_progress(client):
    """The unattended-sweep race: a run already holds the one SPI link a
    sweep would also need. Must be refused server-side - the client-side
    guard in sessionCapture.ts is only a courtesy."""
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)
    r = client.post("/api/start-sweep")
    assert r.status_code == 409
    assert client.commands.empty()


def test_start_demo_sweep_refuses_while_a_hardware_run_is_in_progress(client):
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)
    r = client.post("/api/start-demo-sweep")
    assert r.status_code == 409
    assert client.commands.empty()


def test_start_sweep_allowed_while_a_simulated_run_is_in_progress(client):
    """A simulated run never touches the SPI link, so it does not block a
    sweep, the same way a sweep does not block starting a simulated run."""
    assert client.run_cache.try_start(algorithm="P&O", label="sim", curve_ref=None, simulated=True)
    r = client.post("/api/start-sweep")
    assert r.status_code == 204
    assert client.commands.get_nowait() == "start_sweep"


# ------------------------------------------------------------------
# Command-error visibility (_SweepCache.set_command_error)
# ------------------------------------------------------------------


def test_command_error_is_reported_via_api_data(client):
    client.cache.set_command_error("release_relay failed: SPI timeout")
    payload = client.get("/api/data").json()
    assert payload["command_error"] == "release_relay failed: SPI timeout"


def test_command_error_survives_a_later_telemetry_update(client):
    """A command can fail on a transient glitch while the very next
    request_sweep() call (same _poll_loop iteration) succeeds. The error
    must still be visible afterward - cache.set() must not clobber it."""
    client.cache.set_command_error("start_sweep failed: SPI timeout")
    client.cache.set([(21.3, 0.006)], "ok")

    payload = client.get("/api/data").json()
    assert payload["link"] == "ok"
    assert payload["command_error"] == "start_sweep failed: SPI timeout"


def test_command_error_clears_on_the_next_successful_command(client):
    client.cache.set_command_error("release_relay failed: SPI timeout")
    client.cache.set_command_error(None)

    payload = client.get("/api/data").json()
    assert payload["command_error"] is None


def test_demo_source_flag_survives_polling_and_flips_back(client):
    """A replayed curve must stay marked as one for as long as it is the
    curve on screen - otherwise the page would show firmware-stored points
    as if they had just been measured."""
    client.cache.set_demo_source(True)
    client.cache.set([(19.3, 0.006)], "ok")
    assert client.get("/api/data").json()["demo_source"] is True
    # Repeated polls must not clear it.
    assert client.get("/api/data").json()["demo_source"] is True

    # Dispatching a real-sweep command alone must not flip the flag - the
    # points on screen are still the demo curve until a result lands.
    client.cache.set_demo_source(False)
    assert client.get("/api/data").json()["demo_source"] is True

    client.cache.set([(21.0, 0.010)], "ok")
    assert client.get("/api/data").json()["demo_source"] is False


def test_demo_source_does_not_flip_before_the_commanded_sweep_completes(client):
    """Reproduces the provenance bug: a real sweep is commanded (flipping
    the PENDING flag) but auto_range() hasn't produced a result yet, so
    `_points` still holds the previous demo curve. GET /api/data - and a
    save taken in this window - must keep describing that demo data, not
    the still-in-flight real command."""
    client.cache.set_demo_source(True)
    client.cache.set([(19.3, 0.006)], "ok")

    # Operator clicks Start Measurement: the poll loop dispatches the
    # command and flips the pending flag immediately, seconds before
    # auto_range() finishes and a result is fetched.
    client.cache.set_demo_source(False)

    payload = client.get("/api/data").json()
    assert payload["demo_source"] is True
    assert payload["points"] == [{"x": 19.3, "y": 6.0}]

    r = client.post("/api/save-curve", json={"label": "mid-command", "measurement": "baseline"})
    assert r.status_code == 200
    saved = json.loads(Path(r.json()["path"]).read_text())
    assert saved["source"] == "firmware-replay"


def test_demo_source_does_not_flip_early_the_other_direction(client):
    """Same bug, opposite direction: a demo sweep is commanded while a real
    measurement is still on screen. The real curve must not be mislabeled
    as firmware-replay before the demo sweep's own points arrive."""
    client.cache.set([(19.3, 0.006)], "ok")
    assert client.get("/api/data").json()["demo_source"] is False

    client.cache.set_demo_source(True)

    payload = client.get("/api/data").json()
    assert payload["demo_source"] is False
    assert payload["points"] == [{"x": 19.3, "y": 6.0}]

    r = client.post("/api/save-curve", json={"label": "still-real", "measurement": "baseline"})
    assert r.status_code == 200
    saved = json.loads(Path(r.json()["path"]).read_text())
    assert saved["source"] == "hardware"

    # Once the demo sweep's own points land, the label follows the data.
    client.cache.set([(21.0, 0.010)], "demo")
    assert client.get("/api/data").json()["demo_source"] is True


def test_saved_curve_records_provenance_from_the_server_not_the_request(client):
    """The page cannot be trusted to admit that the curve on screen was
    replayed rather than measured, so the source is taken from the cache."""
    client.cache.set_demo_source(True)
    client.cache.set([(19.3, 0.006), (13.9, 0.555)], "ok")

    r = client.post("/api/save-curve", json={"label": "replayed", "measurement": "baseline"})
    assert r.status_code == 200
    saved = json.loads(Path(r.json()["path"]).read_text())
    assert saved["source"] == "firmware-replay"
    assert client.get("/api/curves").json()[0]["source"] == "firmware-replay"


def test_a_real_sweep_is_saved_as_hardware(client):
    client.cache.set([(19.3, 0.006)], "ok")
    r = client.post("/api/save-curve", json={"label": "measured", "measurement": "baseline"})
    assert json.loads(Path(r.json()["path"]).read_text())["source"] == "hardware"


def test_demo_mode_saves_as_simulated(client):
    client.cache.set_simulated(True)
    client.cache.set([(21.3, 0.006)], "demo")
    r = client.post("/api/save-curve", json={"label": "sim", "measurement": "baseline"})
    assert json.loads(Path(r.json()["path"]).read_text())["source"] == "simulated"


# ------------------------------------------------------------------
# GET /api/runs
# ------------------------------------------------------------------


def test_runs_empty_library_returns_empty_list(client):
    assert client.get("/api/runs").json() == []


def test_runs_lists_saved_records_as_summaries_without_samples(client):
    path = _save_run(client.run_dir, label="bench check", algorithm="P&O")
    entries = client.get("/api/runs").json()
    assert len(entries) == 1
    entry = entries[0]
    assert entry["id"] == path.stem
    assert entry["path"] == str(path)
    assert entry["label"] == "bench check"
    assert entry["algorithm"] == "P&O"
    assert entry["n_samples"] == 2
    assert entry["duration_s"] == pytest.approx(0.1)
    assert entry["aborted"] is False
    assert entry["curve_ref"] is None
    assert entry["notes"] == ""
    assert "samples" not in entry


def test_runs_reports_curve_ref_when_present(client):
    _save_run(client.run_dir, curve_ref="20260908T120000Z-baseline.json")
    entry = client.get("/api/runs").json()[0]
    assert entry["curve_ref"] == "20260908T120000Z-baseline.json"


def test_runs_reports_session_id_when_present(client):
    _save_run(client.run_dir, session_id="20260101T000000Z-a-session")
    entry = client.get("/api/runs").json()[0]
    assert entry["session_id"] == "20260101T000000Z-a-session"


def test_runs_reports_session_id_as_none_when_absent(client):
    _save_run(client.run_dir)
    entry = client.get("/api/runs").json()[0]
    assert entry["session_id"] is None


def test_runs_reports_a_malformed_file_without_failing_the_whole_list(client):
    client.run_dir.mkdir(parents=True, exist_ok=True)
    (client.run_dir / "bad.json").write_text("not json")
    _save_run(client.run_dir, label="good")
    entries = client.get("/api/runs").json()
    by_label_or_error = {e.get("label", e.get("error")) for e in entries}
    assert "good" in by_label_or_error
    assert any("error" in e for e in entries)


# ------------------------------------------------------------------
# GET /api/runs/{id}
# ------------------------------------------------------------------


def test_get_run_returns_the_full_record_with_samples(client):
    path = _save_run(client.run_dir, label="bench check")
    entry = client.get(f"/api/runs/{path.stem}").json()
    assert entry["id"] == path.stem
    assert entry["label"] == "bench check"
    assert entry["n_samples"] == 2
    assert entry["downsampled"] is False
    assert entry["samples"] == [
        {"t": 0.0, "v": 20.0, "i": 0.05, "d": 0.5},
        {"t": 0.1, "v": 18.0, "i": 0.10, "d": 0.55},
    ]


def test_get_run_reports_session_id(client):
    path = _save_run(client.run_dir, session_id="20260101T000000Z-a-session")
    entry = client.get(f"/api/runs/{path.stem}").json()
    assert entry["session_id"] == "20260101T000000Z-a-session"


def test_get_run_unknown_id_is_404(client):
    r = client.get("/api/runs/does-not-exist")
    assert r.status_code == 404


def test_get_run_rejects_an_id_with_disallowed_characters(client):
    # A slash itself never reaches this test: the HTTP client collapses
    # ".." dot-segments (encoded or not) during URL normalization before
    # the request is even sent, same as a browser would - see
    # test_run_path_rejects_an_id_containing_a_slash below for a direct,
    # client-independent check of _run_path's own rejection. This test
    # instead exercises the same 400 path through a real HTTP request,
    # using a character the id regex disallows but that no URL layer
    # normalizes away.
    r = client.get("/api/runs/weird id")
    assert r.status_code == 400


def test_get_run_with_an_all_dots_id_is_a_plain_404_not_a_traversal(client):
    # "." and ".." pass the id regex (it only restricts the character
    # set), but they can never escape the library directory: the id is
    # always joined as `{id}.json`, a single filename, never a path
    # segment on its own - so this can only ever miss, never traverse.
    r = client.get("/api/runs/..")
    assert r.status_code == 404


def test_get_run_downsamples_over_the_cap_but_keeps_first_and_last(client):
    samples = tuple(
        RunSample(t=float(i), voltage=20.0 - i, current=0.05, duty=0.5) for i in range(10)
    )
    path = _save_run(client.run_dir, samples=samples)

    entry = client.get(f"/api/runs/{path.stem}", params={"max_samples": 3}).json()

    assert entry["n_samples"] == 10  # true on-disk count, not the returned count
    assert entry["downsampled"] is True
    assert len(entry["samples"]) < 10
    assert entry["samples"][0] == samples[0].to_dict()
    assert entry["samples"][-1] == samples[-1].to_dict()


def test_get_run_reports_the_duration_of_the_full_trace_even_when_downsampled(client):
    samples = tuple(
        RunSample(t=float(i) * 0.5, voltage=20.0, current=0.05, duty=0.5) for i in range(11)
    )
    path = _save_run(client.run_dir, samples=samples)

    detail = client.get(f"/api/runs/{path.stem}", params={"max_samples": 3}).json()
    listed = client.get("/api/runs").json()[0]

    assert detail["downsampled"] is True
    assert detail["duration_s"] == pytest.approx(5.0)
    assert detail["duration_s"] == listed["duration_s"]


def test_get_run_duration_is_zero_with_fewer_than_two_samples(client):
    path = _save_run(
        client.run_dir, samples=(RunSample(t=3.0, voltage=20.0, current=0.05, duty=0.5),)
    )
    assert client.get(f"/api/runs/{path.stem}").json()["duration_s"] == 0.0


def test_get_run_max_samples_zero_returns_everything(client):
    samples = tuple(RunSample(t=float(i), voltage=20.0, current=0.05, duty=0.5) for i in range(10))
    path = _save_run(client.run_dir, samples=samples)

    entry = client.get(f"/api/runs/{path.stem}", params={"max_samples": 0}).json()

    assert entry["downsampled"] is False
    assert len(entry["samples"]) == 10


def test_get_run_default_cap_does_not_downsample_a_small_run(client):
    path = _save_run(client.run_dir)
    entry = client.get(f"/api/runs/{path.stem}").json()
    assert entry["downsampled"] is False
    assert len(entry["samples"]) == 2


# ------------------------------------------------------------------
# DELETE /api/runs/{id}
# ------------------------------------------------------------------


def test_delete_run_removes_the_file(client):
    path = _save_run(client.run_dir)
    r = client.delete(f"/api/runs/{path.stem}")
    assert r.status_code == 204
    assert not path.exists()
    assert client.get("/api/runs").json() == []


def test_delete_run_unknown_id_is_404(client):
    r = client.delete("/api/runs/does-not-exist")
    assert r.status_code == 404


def test_delete_run_rejects_an_id_with_disallowed_characters(client):
    r = client.delete("/api/runs/weird id")
    assert r.status_code == 400


# ------------------------------------------------------------------
# POST /api/runs/delete-batch
# ------------------------------------------------------------------


def test_delete_runs_batch_removes_every_file(client):
    a = _save_run(client.run_dir, label="a")
    b = _save_run(client.run_dir, label="b")
    r = client.post("/api/runs/delete-batch", json={"ids": [a.stem, b.stem]})
    assert r.status_code == 200
    assert sorted(r.json()["deleted"]) == sorted([a.stem, b.stem])
    assert r.json()["failed"] == []
    assert not a.exists()
    assert not b.exists()


def test_delete_runs_batch_reports_an_invalid_id_as_failed_not_a_500(client):
    r = client.post("/api/runs/delete-batch", json={"ids": ["weird id"]})
    assert r.status_code == 200
    assert r.json()["deleted"] == []
    assert r.json()["failed"] == [{"id": "weird id", "error": "invalid run id"}]


def test_delete_runs_batch_reports_an_unknown_id_as_failed(client):
    r = client.post("/api/runs/delete-batch", json={"ids": ["does-not-exist"]})
    assert r.status_code == 200
    assert r.json()["deleted"] == []
    assert r.json()["failed"] == [{"id": "does-not-exist", "error": "run not found"}]


def test_delete_runs_batch_mixed_result_deletes_the_good_ones_and_reports_the_rest(client):
    ok = _save_run(client.run_dir, label="ok")
    r = client.post(
        "/api/runs/delete-batch",
        json={"ids": [ok.stem, "does-not-exist", "weird id"]},
    )
    assert r.status_code == 200
    assert r.json()["deleted"] == [ok.stem]
    failed_ids = {entry["id"] for entry in r.json()["failed"]}
    assert failed_ids == {"does-not-exist", "weird id"}
    assert not ok.exists()


def test_delete_runs_batch_empty_list_is_a_no_op(client):
    r = client.post("/api/runs/delete-batch", json={"ids": []})
    assert r.status_code == 200
    assert r.json() == {"deleted": [], "failed": []}


def test_delete_runs_batch_over_the_limit_is_rejected_with_400(client):
    ids = [f"id-{i}" for i in range(_MAX_BATCH_DELETE_IDS + 1)]
    r = client.post("/api/runs/delete-batch", json={"ids": ids})
    assert r.status_code == 400


# ------------------------------------------------------------------
# _run_path / _downsample_samples (unit-level, direct traversal checks)
# ------------------------------------------------------------------


def test_run_path_rejects_an_id_containing_a_slash(client):
    with pytest.raises(fastapi.HTTPException) as exc_info:
        _run_path("../secret")
    assert exc_info.value.status_code == 400


def test_downsample_samples_always_keeps_first_and_last():
    samples = tuple(RunSample(t=float(i), voltage=0.0, current=0.0, duty=0.0) for i in range(100))
    picked, downsampled = _downsample_samples(samples, 10)
    assert downsampled is True
    assert picked[0] == samples[0]
    assert picked[-1] == samples[-1]
    assert len(picked) < 100


def test_downsample_samples_below_the_cap_is_unchanged():
    samples = tuple(RunSample(t=float(i), voltage=0.0, current=0.0, duty=0.0) for i in range(5))
    picked, downsampled = _downsample_samples(samples, 10)
    assert downsampled is False
    assert picked == list(samples)


# ------------------------------------------------------------------
# POST /api/runs/start, POST /api/runs/stop, GET /api/runs/live
# ------------------------------------------------------------------


class _FakeRunSource:
    """Minimal fake board for `_run_live`: `read()`/`write()` like
    `test_run_loop.py`'s `_FakeSource`, plus `vout` and
    `consecutive_bad_frames` since `_run_live`/`run_control_loop` read
    both (`SpiMcuSource` has both; a plain SignalSource fake would not,
    and must still work - see `test_a_fake_source...` in
    test_run_loop.py)."""

    def __init__(self):
        self._duty = 0.0
        self.vout = 12.0
        self.consecutive_bad_frames = 0
        self.writes: list[float] = []

    def write(self, duty):
        self._duty = duty
        self.writes.append(duty)

    def read(self):
        v = 20.0 * (1.0 - self._duty)
        i = 0.2 * self._duty
        return v, i


class _FakeRunSourceWithRelay(_FakeRunSource):
    """Same fake, plus a `release_relay()` a test can confirm was called -
    a real `SpiMcuSource` has one, but `_run_live` must still work against
    a fake/simulated source that doesn't (see `getattr` in `_run_live`)."""

    def __init__(self):
        super().__init__()
        self.relay_released = False

    def release_relay(self):
        self.relay_released = True


class _RaisingAfterNAlgorithm:
    """Steps normally `n` times, then raises - stands in for a broken
    algorithm or a hard mid-run fault, to check the samples collected
    before the failure still get saved (see _execute_run)."""

    def __init__(self, n):
        self._n = n
        self.calls = 0

    def step(self, voltage, current):
        self.calls += 1
        if self.calls > self._n:
            raise RuntimeError("algorithm boom")
        return 0.5


def _po_spec():
    return next(s for s in algorithm_specs() if s.label == "P&O")


def test_start_run_rejected_in_demo_mode(demo_client):
    """Never start a run without a real board - --demo's source has no
    read()/write() at all, so this must be refused up front, not after
    queuing something doomed to fail partway."""
    r = demo_client.post("/api/runs/start", json={"algorithm": "P&O"})
    assert r.status_code == 409
    assert demo_client.run_requests.empty()


def test_start_run_rejects_an_unknown_algorithm(client):
    r = client.post("/api/runs/start", json={"algorithm": "not-a-real-algorithm"})
    assert r.status_code == 400
    assert client.run_requests.empty()


def test_start_run_rejects_an_unknown_curve_ref(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "curve_ref": "does-not-exist"})
    assert r.status_code == 404
    assert client.run_requests.empty()


def test_start_run_rejects_a_non_positive_duration(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "duration_s": 0})
    assert r.status_code == 400
    assert client.run_requests.empty()


def test_start_run_rejects_a_nan_v_max(client):
    """JSON's non-standard NaN literal parses straight into a pydantic
    float field, and `nan <= 0` is False - without an explicit
    math.isfinite check this would sail past the non-positive check and
    disable the overvoltage abort for the run's whole duration."""
    r = client.post(
        "/api/runs/start",
        content=b'{"algorithm":"P&O","v_max":NaN}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400
    assert "v_max" in r.json()["detail"]
    assert client.run_requests.empty()


def test_start_run_rejects_a_nan_v_out_max(client):
    r = client.post(
        "/api/runs/start",
        content=b'{"algorithm":"P&O","v_out_max":NaN}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400
    assert "v_out_max" in r.json()["detail"]
    assert client.run_requests.empty()


@pytest.mark.parametrize(("sent", "held"), [(10.0, 10.0), (500.0, _DEFAULT_V_OUT_MAX)])
def test_start_run_narrows_v_out_max_but_never_widens_it(client, sent, held):
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "v_out_max": sent})
    assert r.status_code == 200
    assert client.run_requests.get_nowait().v_out_max == held


def test_start_run_rejects_a_non_positive_v_out_max(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "v_out_max": 0})
    assert r.status_code == 400
    assert client.run_requests.empty()


def test_start_run_rejects_an_infinite_i_max(client):
    r = client.post(
        "/api/runs/start",
        content=b'{"algorithm":"P&O","i_max":Infinity}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400
    assert "i_max" in r.json()["detail"]
    assert client.run_requests.empty()


def test_start_run_rejects_a_nan_duration_and_initial_duty(client):
    r = client.post(
        "/api/runs/start",
        content=b'{"algorithm":"P&O","duration_s":NaN}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400
    assert "duration_s" in r.json()["detail"]

    r = client.post(
        "/api/runs/start",
        content=b'{"algorithm":"P&O","initial_duty":NaN}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400
    assert "initial_duty" in r.json()["detail"]


def test_start_run_accepts_a_valid_request_and_enqueues_it(client):
    r = client.post(
        "/api/runs/start",
        json={
            "algorithm": "p&o",  # case-insensitive, like the CLI's --algorithm
            "duration_s": 5.0,
            "v_max": 30.0,
            "i_max": 0.5,
            "label": "bench",
        },
    )
    assert r.status_code == 200
    assert r.json() == {
        "status": "running",
        "algorithm": "P&O",
        "label": "bench",
        "duration_s": 5.0,
    }

    queued = client.run_requests.get_nowait()
    assert queued.spec.label == "P&O"
    assert queued.duration_s == 5.0
    assert queued.v_max == 30.0
    assert queued.i_max == 0.5
    assert queued.label == "bench"
    assert queued.curve_ref is None

    live = client.get("/api/runs/live").json()
    assert live["status"] == "running"
    assert live["algorithm"] == "P&O"
    assert live["label"] == "bench"


def test_start_run_defaults_label_to_the_algorithm_label_when_omitted(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O"})
    assert r.json()["label"] == "P&O"


def test_start_run_defaults_to_a_short_watchable_duration(client):
    """Not the backstop. A run drives a real converter and is something an
    operator watches, so the default is a look, not the ceiling."""
    r = client.post("/api/runs/start", json={"algorithm": "P&O"})
    assert r.json()["duration_s"] == pytest.approx(_DEFAULT_RUN_DURATION_S)
    assert _DEFAULT_RUN_DURATION_S < _MAX_RUN_DURATION_S


def test_start_run_clamps_an_excessive_duration_to_the_backstop(client):
    """The backstop against a forgotten run applies regardless of what the
    caller asks for, not just when nothing is specified."""
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "duration_s": 10_000.0})
    assert r.json()["duration_s"] == pytest.approx(600.0)


def test_start_run_rejects_a_non_positive_v_max(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "v_max": 0})
    assert r.status_code == 400
    assert client.run_requests.empty()


def test_start_run_rejects_a_non_positive_i_max(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "i_max": -1.0})
    assert r.status_code == 400
    assert client.run_requests.empty()


def test_start_run_clamps_an_excessive_v_max_and_i_max_to_the_board_limit(client):
    """An operator may narrow the safety limits, never widen them past the
    board's 45 V / 1 A limits - those are the only overvoltage/
    overcurrent protection a continuous drive has (run_algorithm.py's own
    module docstring)."""
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "v_max": 999999, "i_max": 999999})
    assert r.status_code == 200
    queued = client.run_requests.get_nowait()
    assert queued.v_max == _DEFAULT_V_MAX
    assert queued.i_max == _DEFAULT_I_MAX


def test_start_run_respects_a_v_max_and_i_max_below_the_ceiling(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "v_max": 12.0, "i_max": 0.3})
    assert r.status_code == 200
    queued = client.run_requests.get_nowait()
    assert queued.v_max == 12.0
    assert queued.i_max == 0.3


def test_start_run_with_a_valid_curve_ref_is_recorded(client, tmp_path):
    curve_path = _save(tmp_path, label="ref curve")
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "curve_ref": curve_path.stem})
    assert r.status_code == 200
    queued = client.run_requests.get_nowait()
    assert queued.curve_ref == curve_path.stem
    assert client.get("/api/runs/live").json()["curve_ref"] == curve_path.stem


def test_start_run_queues_the_active_session_from_the_request(client):
    session_id = _create_session(client).json()["id"]
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "session_id": session_id})
    assert r.status_code == 200
    queued = client.run_requests.get_nowait()
    assert queued.session_id == session_id


def test_start_run_without_an_active_session_queues_none(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O"})
    assert r.status_code == 200
    assert client.run_requests.get_nowait().session_id is None


def test_start_run_rejects_an_unknown_active_session_id(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "session_id": "does-not-exist"})
    assert r.status_code == 404
    assert client.run_requests.empty()


def test_start_run_rejects_an_active_session_id_with_disallowed_characters(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "session_id": "../../etc/passwd"})
    assert r.status_code == 400
    assert client.run_requests.empty()


def test_start_run_rejects_an_empty_active_session_id_rather_than_stamping_it(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "session_id": ""})
    assert r.status_code == 400
    assert client.run_requests.empty()


def test_start_run_simulated_stamps_the_active_session_on_the_saved_record(client):
    session_id = _create_session(client).json()["id"]
    r = client.post(
        "/api/runs/start",
        json={
            "algorithm": "P&O",
            "simulated": True,
            "duration_s": 0.05,
            "session_id": session_id,
        },
    )
    assert r.status_code == 200
    _wait_for_run_done(client)
    live = client.get("/api/runs/live").json()
    record = load_run(client.run_dir / f"{live['saved_run_id']}.json")
    assert record.session_id == session_id


def test_start_run_refuses_a_hardware_run_while_a_sweep_is_active(client):
    """A hardware run and curve-tracer polling cannot share the one SPI
    link - queuing a run behind an active sweep would have it "complete"
    while the firmware silently held the gate at 0 throughout."""
    client.cache.set_progress(_FakeProgress(0, 21.3, 0.006, active=True))
    r = client.post("/api/runs/start", json={"algorithm": "P&O"})
    assert r.status_code == 409
    assert client.run_requests.empty()


def test_start_run_refuses_while_a_sweep_command_is_queued_but_not_yet_active(client):
    """The same conflict as above, caught earlier: a sweep command just
    queued (POST /api/start-sweep) hasn't reached the firmware yet, so
    `cache.snapshot().active` is still False - a run must not slip in
    during that gap."""
    client.commands.put_nowait("start_sweep")
    r = client.post("/api/runs/start", json={"algorithm": "P&O"})
    assert r.status_code == 409
    assert client.run_requests.empty()


def test_start_run_simulated_is_allowed_while_a_sweep_is_active(client):
    """A simulated run never touches the SPI link, so it is unaffected by
    a sweep in progress."""
    client.cache.set_progress(_FakeProgress(0, 21.3, 0.006, active=True))
    r = client.post(
        "/api/runs/start", json={"algorithm": "P&O", "simulated": True, "duration_s": 0.02}
    )
    assert r.status_code == 200


def test_start_run_conflicts_when_a_run_is_already_in_progress(client):
    r1 = client.post("/api/runs/start", json={"algorithm": "P&O"})
    assert r1.status_code == 200
    r2 = client.post("/api/runs/start", json={"algorithm": "InCond"})
    assert r2.status_code == 409
    # The second, rejected request must never reach the queue - only the
    # first request's spec should be sitting there.
    assert client.run_requests.get_nowait().spec.label == "P&O"
    assert client.run_requests.empty()


def test_stop_run_sets_the_stop_event(client):
    client.post("/api/runs/start", json={"algorithm": "P&O"})
    assert client.stop_event.is_set() is False
    r = client.post("/api/runs/stop")
    assert r.status_code == 204
    assert client.stop_event.is_set() is True


def test_stop_run_without_an_active_run_is_409(client):
    r = client.post("/api/runs/stop")
    assert r.status_code == 409


def test_live_run_defaults_to_idle_with_no_samples(client):
    live = client.get("/api/runs/live").json()
    assert live["status"] == "idle"
    assert live["samples"] == []
    assert live["vout"] is None
    assert live["aborted"] is False


# ------------------------------------------------------------------
# _run_live: the poll-thread side of a run, exercised directly with a
# fake source (no threads, no hardware) - _poll_loop itself is never
# called in this test module, same as the rest of this file.
# ------------------------------------------------------------------


def test_run_live_saves_the_full_series_while_the_live_window_stays_bounded(client):
    source = _FakeRunSource()
    request = _RunRequest(
        spec=_po_spec(), duration_s=0.1, v_max=100.0, i_max=100.0, curve_ref=None, label="bench"
    )
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)

    _run_live(source, client.cache, client.run_cache, request, client.stop_event)

    live = client.get("/api/runs/live", params={"max_samples": 50}).json()
    assert live["status"] == "done"
    assert live["aborted"] is False
    assert live["n_samples"] > 50  # a fast fake loop over 0.1s records plenty of steps
    assert live["downsampled"] is True
    assert len(live["samples"]) <= 52  # _downsample_samples always keeps both endpoints

    saved_id = live["saved_run_id"]
    assert saved_id is not None
    record = load_run(client.run_dir / f"{saved_id}.json")
    assert len(record.samples) == live["n_samples"]  # the saved record keeps everything
    assert record.algorithm == "P&O"
    assert record.label == "bench"
    assert record.aborted is False


def test_run_live_records_the_chosen_curve_ref_on_the_saved_run(client, tmp_path):
    curve_path = _save(tmp_path, label="ref curve")
    curve_id = curve_path.stem
    source = _FakeRunSource()
    request = _RunRequest(
        spec=_po_spec(),
        duration_s=0.02,
        v_max=100.0,
        i_max=100.0,
        curve_ref=curve_id,
        label="bench",
    )
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=curve_id)

    _run_live(source, client.cache, client.run_cache, request, client.stop_event)

    live = client.get("/api/runs/live").json()
    assert live["curve_ref"] == curve_id
    record = load_run(client.run_dir / f"{live['saved_run_id']}.json")
    assert record.curve_ref == curve_id


def test_run_live_exposes_vout_live(client):
    source = _FakeRunSource()
    source.vout = 27.5
    request = _RunRequest(
        spec=_po_spec(),
        duration_s=0.02,
        v_max=100.0,
        i_max=100.0,
        v_out_max=100.0,
        curve_ref=None,
        label="bench",
    )
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)

    _run_live(source, client.cache, client.run_cache, request, client.stop_event)

    assert client.get("/api/runs/live").json()["vout"] == 27.5


def test_run_live_overvoltage_aborts_zeroes_duty_and_records_the_reason(client):
    source = _FakeRunSource()
    request = _RunRequest(
        spec=_po_spec(), duration_s=100.0, v_max=1.0, i_max=100.0, curve_ref=None, label="bench"
    )
    # P&O's initial_duty of 0.5 gives V=10.0 on the very first read - over v_max=1.0.
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)

    _run_live(source, client.cache, client.run_cache, request, client.stop_event)

    live = client.get("/api/runs/live").json()
    assert live["aborted"] is True
    assert live["abort_reason"] == "overvoltage"
    assert source._duty == 0.0
    record = load_run(client.run_dir / f"{live['saved_run_id']}.json")
    assert record.aborted is True
    assert record.notes == "overvoltage"


def test_run_live_link_down_aborts(client):
    source = _FakeRunSource()
    source.consecutive_bad_frames = 999
    request = _RunRequest(
        spec=_po_spec(), duration_s=100.0, v_max=100.0, i_max=100.0, curve_ref=None, label="bench"
    )
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)

    _run_live(source, client.cache, client.run_cache, request, client.stop_event)

    live = client.get("/api/runs/live").json()
    assert live["aborted"] is True
    assert live["abort_reason"] == "link-down"
    assert source._duty == 0.0


def test_run_live_releases_the_relay_before_starting_the_control_loop(client):
    """A relay left engaged by an earlier sweep (or But1) would have the
    firmware hold the SEPIC gate at 0 for the run's whole duration - see
    _run_live's own note."""
    source = _FakeRunSourceWithRelay()
    request = _RunRequest(
        spec=_po_spec(), duration_s=0.02, v_max=100.0, i_max=100.0, curve_ref=None, label="bench"
    )
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)

    _run_live(source, client.cache, client.run_cache, request, client.stop_event)

    assert source.relay_released is True


def test_run_live_works_with_a_fake_source_that_has_no_release_relay(client):
    """Every other _run_live test uses plain _FakeRunSource, which has no
    release_relay() at all - confirms the getattr guard actually makes
    that safe rather than raising."""
    source = _FakeRunSource()
    request = _RunRequest(
        spec=_po_spec(), duration_s=0.02, v_max=100.0, i_max=100.0, curve_ref=None, label="bench"
    )
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)

    _run_live(source, client.cache, client.run_cache, request, client.stop_event)

    assert client.get("/api/runs/live").json()["status"] == "done"


def test_run_live_saves_partial_samples_and_notes_the_error_when_the_loop_raises(client):
    """A mid-run crash must not discard whatever the run had already
    recorded - see _execute_run's `collected` list."""
    source = _FakeRunSourceWithRelay()
    spec = AlgorithmSpec(label="Raiser", color="k", make=lambda _duty: _RaisingAfterNAlgorithm(2))
    request = _RunRequest(
        spec=spec, duration_s=100.0, v_max=100.0, i_max=100.0, curve_ref=None, label="bench"
    )
    assert client.run_cache.try_start(algorithm="Raiser", label="bench", curve_ref=None)

    _run_live(source, client.cache, client.run_cache, request, client.stop_event)

    assert source._duty == 0.0  # the zero-duty guarantee still held
    live = client.get("/api/runs/live").json()
    assert live["status"] == "done"
    assert live["aborted"] is True
    assert "algorithm boom" in live["abort_reason"]
    saved_id = live["saved_run_id"]
    assert saved_id is not None
    record = load_run(client.run_dir / f"{saved_id}.json")
    assert record.aborted is True
    assert "algorithm boom" in record.notes
    assert len(record.samples) == 2  # recorded before the third step() raised


def test_a_stop_request_actually_stops_an_in_progress_run(client):
    """Simulates an operator clicking Stop partway through: the fake
    source sets the real stop_event (the same one POST /api/runs/stop
    would set) as a side effect of its third read() call, standing in for
    a concurrent request thread without needing real threads here."""
    source = _FakeRunSource()
    calls = []
    real_read = source.read

    def read():
        calls.append(1)
        if len(calls) == 3:
            client.stop_event.set()
        return real_read()

    source.read = read

    request = _RunRequest(
        spec=_po_spec(), duration_s=100.0, v_max=100.0, i_max=100.0, curve_ref=None, label="bench"
    )
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)

    _run_live(source, client.cache, client.run_cache, request, client.stop_event)

    live = client.get("/api/runs/live").json()
    assert live["status"] == "done"
    assert live["aborted"] is True
    assert live["abort_reason"] == "stopped"
    assert source._duty == 0.0
    # Confirms this really did stop early rather than happening to finish
    # on its own: duration_s=100 real seconds never elapsed in this test.
    assert live["n_samples"] < 100


def test_run_live_pauses_the_curve_tracer_cache_while_running(client):
    """_run_live must make the displacement visible on /api/data rather
    than leaving a client polling it looking at a silently frozen sweep -
    see the module docstring."""
    source = _FakeRunSource()
    request = _RunRequest(
        spec=_po_spec(), duration_s=0.01, v_max=100.0, i_max=100.0, curve_ref=None, label="bench"
    )
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)

    _run_live(source, client.cache, client.run_cache, request, client.stop_event)

    # The run has already finished by the time _run_live returns, but the
    # "paused" message it set at the start must still be the cache's
    # link state - nothing in this (short) run's path resets it, matching
    # how a real _poll_loop would only refresh /api/data on its next
    # ordinary sweep-polling iteration after the run ends.
    assert client.get("/api/data").json()["link"] == "paused: a live MPPT run is in progress"


# ------------------------------------------------------------------
# Simulated runs: _make_simulated_source, _run_simulated, and
# POST /api/runs/start with "simulated": true - Part 2 of live runs.
# ------------------------------------------------------------------


def _wait_for_run_done(test_client, timeout=5.0):
    """Poll GET /api/runs/live until the run started on a background
    thread (a simulated run - see post_start_run) reports "done", instead
    of leaving that thread still writing into a torn-down tmp_path once
    the test that started it has already finished."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if test_client.get("/api/runs/live").json()["status"] == "done":
            return
        time.sleep(0.01)
    raise TimeoutError("simulated run did not finish in time")


def test_make_simulated_source_uses_the_reference_curve_when_given(client, tmp_path):
    curve_path = _save(tmp_path, label="ref", points=((19.3, 0.006), (14.0, 0.5), (0.1, 0.6)))
    src = _make_simulated_source(curve_path.stem)
    # Distinctly the curve's own ballpark, not the no-curve fallback's (see
    # the next test) - proof MeasuredPanel, not IdealSingleDiode, backs it.
    assert 15.0 < src._panel.open_circuit_voltage < 22.0


def test_make_simulated_source_falls_back_to_ideal_single_diode_with_no_curve(client):
    src = _make_simulated_source(None)
    fallback = IdealSingleDiode(photocurrent=0.79, cells_in_series=36)
    assert src._panel.open_circuit_voltage == pytest.approx(fallback.open_circuit_voltage)


def test_run_simulated_never_touches_the_spi_mcu_module(monkeypatch, client):
    """A simulated run must never construct a SpiMcuSource - poison the
    module it lives in so importing it for any reason raises loudly, then
    confirm a simulated run still runs to completion regardless."""
    monkeypatch.setitem(sys.modules, "mpp_sdk.io.spi_mcu", None)
    request = _RunRequest(
        spec=_po_spec(), duration_s=0.05, v_max=100.0, i_max=100.0, curve_ref=None, label="bench"
    )
    assert client.run_cache.try_start(
        algorithm="P&O", label="bench", curve_ref=None, simulated=True
    )

    _run_simulated(client.run_cache, request, client.stop_event)

    live = client.get("/api/runs/live").json()
    assert live["status"] == "done"
    assert live["source"] == "simulated"


def test_run_simulated_stamps_simulated_provenance_hardware_stamps_hardware(client):
    """The saved RunRecord's source must say which of the two actually
    ran - never left to the caller, see RUN_SOURCES."""
    sim_request = _RunRequest(
        spec=_po_spec(), duration_s=0.05, v_max=100.0, i_max=100.0, curve_ref=None, label="sim"
    )
    assert client.run_cache.try_start(algorithm="P&O", label="sim", curve_ref=None, simulated=True)
    _run_simulated(client.run_cache, sim_request, client.stop_event)
    sim_saved = client.get("/api/runs/live").json()["saved_run_id"]
    assert load_run(client.run_dir / f"{sim_saved}.json").source == "simulated"

    hw_source = _FakeRunSource()
    hw_request = _RunRequest(
        spec=_po_spec(), duration_s=0.02, v_max=100.0, i_max=100.0, curve_ref=None, label="hw"
    )
    assert client.run_cache.try_start(algorithm="P&O", label="hw", curve_ref=None)
    _run_live(hw_source, client.cache, client.run_cache, hw_request, client.stop_event)
    hw_saved = client.get("/api/runs/live").json()["saved_run_id"]
    assert load_run(client.run_dir / f"{hw_saved}.json").source == "hardware"


def test_start_run_simulated_is_allowed_in_demo_mode(demo_client):
    """The one kind of run --demo mode (no board at all) can still offer -
    see post_start_run's refusal for a non-simulated request."""
    r = demo_client.post(
        "/api/runs/start", json={"algorithm": "P&O", "simulated": True, "duration_s": 0.05}
    )
    assert r.status_code == 200
    # Never touches the hardware queue - _run_simulated runs on its own
    # thread instead (see post_start_run).
    assert demo_client.run_requests.empty()
    _wait_for_run_done(demo_client)
    live = demo_client.get("/api/runs/live").json()
    assert live["source"] == "simulated"
    assert live["aborted"] is False


def test_start_run_live_reports_source_while_hardware_run_is_queued(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O"})
    assert r.status_code == 200
    assert client.get("/api/runs/live").json()["source"] == "hardware"
    client.run_requests.get_nowait()  # drain - nothing executes it in this test


def test_start_run_simulated_and_hardware_can_never_overlap(demo_client):
    """try_start's single run slot must refuse a second start of either
    kind while a simulated run (started on its own thread) is still in
    progress - the one concurrency guarantee Part 2 asks for."""
    r1 = demo_client.post(
        "/api/runs/start", json={"algorithm": "P&O", "simulated": True, "duration_s": 5.0}
    )
    assert r1.status_code == 200
    try:
        r2 = demo_client.post("/api/runs/start", json={"algorithm": "InCond", "simulated": True})
        assert r2.status_code == 409
    finally:
        demo_client.post("/api/runs/stop")
        _wait_for_run_done(demo_client)


def test_start_run_simulated_uses_the_chosen_curve_and_saves_it_as_curve_ref(client, tmp_path):
    curve_path = _save(tmp_path, label="ref curve")
    r = client.post(
        "/api/runs/start",
        json={
            "algorithm": "P&O",
            "simulated": True,
            "duration_s": 0.05,
            "curve_ref": curve_path.stem,
        },
    )
    assert r.status_code == 200
    _wait_for_run_done(client)
    live = client.get("/api/runs/live").json()
    assert live["curve_ref"] == curve_path.stem
    record = load_run(client.run_dir / f"{live['saved_run_id']}.json")
    assert record.curve_ref == curve_path.stem
    assert record.source == "simulated"


SHIPPED_PANEL_IDS = {"luxen-ln-10p", "hissuma-psf10mono", "solartec-sol10-36m"}

_INLINE_POINTS = [[19.3, 0.006], [16.0, 0.34], [14.0, 0.54], [9.0, 0.57], [0.1, 0.6]]


def test_start_run_simulated_tracks_inline_curve_points_and_reports_them(demo_client):
    """Demo mode's bundled curves are not in the server's library, so they
    arrive inline - the run must track them and echo them back for the
    grey reference line."""
    r = demo_client.post(
        "/api/runs/start",
        json={
            "algorithm": "P&O",
            "simulated": True,
            "duration_s": 0.3,
            "curve_points": _INLINE_POINTS,
        },
    )
    assert r.status_code == 200
    live = demo_client.get("/api/runs/live").json()
    assert live["reference_points"] == [{"v": v, "i": i} for v, i in _INLINE_POINTS]
    _wait_for_run_done(demo_client)
    live = demo_client.get("/api/runs/live").json()
    assert live["aborted"] is False
    assert live["curve_ref"] is None
    # MeasuredPanel extrapolates Voc a little past the last swept point.
    assert 0.0 < live["voltage"] <= 21.0


def test_start_run_saves_the_reference_label_as_curve_ref(demo_client):
    """Demo mode's bundled curves never live in the server's own curve
    library, so an inline curve_points run has nothing to save as
    curve_ref on its own (see the previous test) - the run player then has
    no way back to the curve it tracked. reference_label plugs that gap:
    the caller's own curve id, saved as curve_ref even though it names no
    file here, for that same caller to look up again by id (the demo
    fixtures, in demo mode - see frontend's findCurveForRun)."""
    r = demo_client.post(
        "/api/runs/start",
        json={
            "algorithm": "P&O",
            "simulated": True,
            "duration_s": 0.05,
            "curve_points": _INLINE_POINTS,
            "reference_label": "demo-fixture-psf10-bright",
        },
    )
    assert r.status_code == 200
    live = demo_client.get("/api/runs/live").json()
    assert live["curve_ref"] == "demo-fixture-psf10-bright"
    _wait_for_run_done(demo_client)
    live = demo_client.get("/api/runs/live").json()
    record = load_run(demo_client.run_dir / f"{live['saved_run_id']}.json")
    assert record.curve_ref == "demo-fixture-psf10-bright"


def test_start_run_rejects_a_reference_label_without_curve_points(demo_client):
    r = demo_client.post(
        "/api/runs/start",
        json={"algorithm": "P&O", "simulated": True, "reference_label": "some-curve"},
    )
    assert r.status_code == 400
    assert demo_client.get("/api/runs/live").json()["status"] == "idle"


@pytest.mark.parametrize(
    "label",
    ["../etc/passwd", "..", "some-curve", "demo-a.b", "demo-", "demo-" + "x" * 65],
)
def test_start_run_rejects_an_invalid_reference_label(demo_client, label):
    """Only demo-<name> labels: never a path piece, never "..", bounded,
    and never shaped like a library id."""
    r = demo_client.post(
        "/api/runs/start",
        json={
            "algorithm": "P&O",
            "simulated": True,
            "curve_points": _INLINE_POINTS,
            "reference_label": label,
        },
    )
    assert r.status_code == 400
    assert demo_client.get("/api/runs/live").json()["status"] == "idle"


def test_start_run_rejects_a_reference_label_that_names_a_real_curve(demo_client, tmp_path):
    """A run tracked against inline points must never be saved pointing
    at a different, real curve - the player would draw it as the run's
    ground truth with no warning."""
    (tmp_path / "demo-collide.json").write_text("{}")
    r = demo_client.post(
        "/api/runs/start",
        json={
            "algorithm": "P&O",
            "simulated": True,
            "curve_points": _INLINE_POINTS,
            "reference_label": "demo-collide",
        },
    )
    assert r.status_code == 400
    assert "real curve" in r.json()["detail"]


def test_start_run_rejects_curve_points_for_a_hardware_run(client):
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "curve_points": _INLINE_POINTS})
    assert r.status_code == 400
    assert client.run_requests.empty()


def test_start_run_rejects_curve_points_together_with_curve_ref(client, tmp_path):
    curve_path = _save(tmp_path, label="ref")
    r = client.post(
        "/api/runs/start",
        json={
            "algorithm": "P&O",
            "simulated": True,
            "curve_ref": curve_path.stem,
            "curve_points": _INLINE_POINTS,
        },
    )
    assert r.status_code == 400


@pytest.mark.parametrize("points", [[[1.0, 0.1]], [[1.0, 0.1], [1.0, 0.2]]])
def test_start_run_rejects_unusable_inline_curve_points(client, points):
    r = client.post(
        "/api/runs/start",
        json={"algorithm": "P&O", "simulated": True, "curve_points": points},
    )
    assert r.status_code == 400
    assert client.get("/api/runs/live").json()["status"] == "idle"


def test_start_run_reports_reference_points_for_curve_ref_and_builtin_panel(client, tmp_path):
    curve_path = _save(tmp_path, label="ref")
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "curve_ref": curve_path.stem})
    assert r.status_code == 200
    reference = client.get("/api/runs/live").json()["reference_points"]
    assert len(reference) == 2  # _save's default sweep
    client.run_requests.get_nowait()  # drain - nothing executes it in this test
    client.run_cache.finish(aborted=True, reason="stopped", saved_run_id=None)

    r = client.post(
        "/api/runs/start", json={"algorithm": "P&O", "simulated": True, "duration_s": 0.05}
    )
    assert r.status_code == 200
    reference = client.get("/api/runs/live").json()["reference_points"]
    assert len(reference) > 10
    assert reference[0]["v"] == 0.0
    _wait_for_run_done(client)


def test_start_run_seeds_the_algorithm_with_the_requested_initial_duty(client):
    """The seed is not cosmetic: a local tracker hill-climbs from it, so on
    a multi-peak curve it decides which maximum the run settles on."""
    r = client.post(
        "/api/runs/start",
        json={"algorithm": "P&O", "simulated": True, "duration_s": 0.2, "initial_duty": 0.7},
    )
    assert r.status_code == 200


@pytest.mark.parametrize("duty", [0.0, 1.0, -0.1, 1.5])
def test_start_run_rejects_an_initial_duty_outside_the_open_unit_interval(client, duty):
    """Rejected, not clamped - silently moving the seed would change which
    maximum a hill-climber converges on without telling anyone."""
    r = client.post("/api/runs/start", json={"algorithm": "P&O", "initial_duty": duty})
    assert r.status_code == 400
    assert "initial_duty" in r.json()["detail"]


def test_poll_loop_exits_on_shutdown_event_but_not_on_a_run_stop():
    """The poll thread must end when the process is shutting down, so a
    live run gets to exit through run_control_loop's zero-duty path
    instead of being abandoned at whatever duty it was driving. It must
    NOT end on `stop_event`, which only ends one run - a Stop button that
    also killed polling would take every later sweep down with it."""
    cache = _SweepCache()
    stop_event = threading.Event()
    shutdown_event = threading.Event()
    thread = threading.Thread(
        target=_poll_loop,
        args=(cache, queue.Queue(), 0, 0, 200_000, 0.01),
        kwargs={"demo": True, "stop_event": stop_event, "shutdown_event": shutdown_event},
        daemon=True,
    )
    thread.start()
    try:
        stop_event.set()
        thread.join(timeout=0.5)
        assert thread.is_alive(), "a run's stop must not end the poll loop"
    finally:
        shutdown_event.set()
        thread.join(timeout=5.0)
    assert not thread.is_alive()


# ------------------------------------------------------------------
# Panel models
# ------------------------------------------------------------------


def _create_panel(client, name="Test Panel", **kw):
    body = {"name": name, **kw}
    return client.post("/api/panels", json=body)


def test_get_panels_seeds_and_lists_the_shipped_defaults(client):
    r = client.get("/api/panels")
    assert r.status_code == 200
    ids = {p["id"] for p in r.json()}
    assert ids == SHIPPED_PANEL_IDS


def test_get_panels_reflects_the_seeded_files_on_disk(client):
    client.get("/api/panels")
    assert (client.panel_dir / "luxen-ln-10p.json").exists()
    assert (client.panel_dir / "hissuma-psf10mono.json").exists()


def test_luxen_default_carries_its_full_label(client):
    r = client.get("/api/panels")
    luxen = next(p for p in r.json() if p["id"] == "luxen-ln-10p")
    assert luxen["voc"] == 23.5
    assert luxen["isc"] == 0.57
    assert luxen["vmp"] == 18.6
    assert luxen["imp"] == 0.54
    assert "STC" in luxen["notes"]


def _panel_voc(client, panel_id):
    return next(p for p in client.get("/api/panels").json() if p["id"] == panel_id)["voc"]


def test_a_panel_model_with_unset_numbers_is_served_as_null_never_zero(client):
    # No shipped default has an unset number any more, so this is the
    # server-side coverage for "unknown stays unknown" - a synthetic one.
    created = _create_panel(client, name="Unknown Vmp", voc=21.0).json()
    r = next(p for p in client.get("/api/panels").json() if p["id"] == created["id"])
    assert r["voc"] == 21.0
    assert r["vmp"] is None
    assert r["imp"] is None
    assert r["p_max_w"] is None


def test_hissuma_default_carries_vmp_and_imp(client):
    r = client.get("/api/panels")
    hissuma = next(p for p in r.json() if p["id"] == "hissuma-psf10mono")
    assert hissuma["vmp"] == 14.0
    assert hissuma["imp"] == 0.72


def test_post_create_panel_returns_the_new_panel(client):
    r = _create_panel(
        client,
        name="Acme A-1",
        manufacturer="Acme",
        model="A-1",
        p_max_w=20.0,
        voc=40.0,
        isc=0.6,
        vmp=32.0,
        imp=0.55,
        notes="bench spare",
    )
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == "acme-a-1"
    assert body["name"] == "Acme A-1"
    assert body["p_max_w"] == 20.0
    assert body["notes"] == "bench spare"


def test_post_create_panel_writes_a_file_under_the_panel_dir(client):
    r = _create_panel(client, name="Acme A-1")
    panel_id = r.json()["id"]
    assert (client.panel_dir / f"{panel_id}.json").exists()


def test_post_create_panel_defaults_unset_numbers_to_none(client):
    r = _create_panel(client, name="Bare panel")
    body = r.json()
    assert body["p_max_w"] is None
    assert body["voc"] is None


def test_post_create_panel_rejects_an_empty_name(client):
    r = _create_panel(client, name="   ")
    assert r.status_code == 400


def test_post_create_panel_rejects_an_oversized_name(client):
    r = _create_panel(client, name="x" * (_PANEL_NAME_MAX_LEN + 1))
    assert r.status_code == 400


def test_post_create_panel_rejects_an_oversized_manufacturer(client):
    r = _create_panel(client, manufacturer="x" * (_PANEL_MANUFACTURER_MAX_LEN + 1))
    assert r.status_code == 400


def test_post_create_panel_rejects_an_oversized_model(client):
    r = _create_panel(client, model="x" * (_PANEL_MODEL_MAX_LEN + 1))
    assert r.status_code == 400


def test_post_create_panel_rejects_an_oversized_notes(client):
    r = _create_panel(client, notes="x" * (_PANEL_NOTES_MAX_LEN + 1))
    assert r.status_code == 400


@pytest.mark.parametrize("field", ["p_max_w", "voc", "isc", "vmp", "imp"])
@pytest.mark.parametrize("bad_value", [0.0, -1.0])
def test_post_create_panel_rejects_a_non_positive_number(client, field, bad_value):
    r = _create_panel(client, **{field: bad_value})
    assert r.status_code == 400


@pytest.mark.parametrize("field", ["p_max_w", "voc", "isc", "vmp", "imp"])
@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_post_create_panel_rejects_a_non_finite_number(client, field, value):
    # Bare (unquoted) so it round-trips as Python's float('nan')/inf, not a
    # JSON string - same technique test_patch_session_rejects_a_non_finite_value
    # uses; `json=` would serialize a Python NaN/inf the same way, this just
    # skips the roundabout float("nan") construction.
    r = client.post(
        "/api/panels",
        content=f'{{"name": "Bad panel", "{field}": {value}}}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400


def test_post_create_panel_on_collision_appends_a_suffix_to_the_id(client):
    first = _create_panel(client, name="Acme A-1").json()
    second = _create_panel(client, name="Acme A-1").json()
    assert first["id"] != second["id"]
    assert second["id"] == "acme-a-1-2"


def test_panel_path_rejects_an_id_containing_a_slash(client):
    with pytest.raises(fastapi.HTTPException) as exc_info:
        _panel_path("../secret")
    assert exc_info.value.status_code == 400


def test_patch_panel_updates_given_fields_only(client):
    panel_id = _create_panel(client, name="Acme A-1", voc=40.0, isc=0.6).json()["id"]
    r = client.patch(f"/api/panels/{panel_id}", json={"voc": 40.5})
    assert r.status_code == 200
    body = r.json()
    assert body["voc"] == 40.5
    assert body["isc"] == 0.6  # untouched
    assert body["name"] == "Acme A-1"  # untouched


def test_patch_panel_can_add_a_previously_unset_number(client):
    panel_id = _create_panel(client, name="Acme A-1").json()["id"]
    r = client.patch(f"/api/panels/{panel_id}", json={"vmp": 32.0})
    assert r.status_code == 200
    assert r.json()["vmp"] == 32.0


def test_patch_panel_writes_atomically_no_temp_file_left_behind(client):
    panel_id = _create_panel(client, name="Acme A-1").json()["id"]
    client.patch(f"/api/panels/{panel_id}", json={"voc": 41.0})
    names = {p.name for p in client.panel_dir.iterdir()}
    expected = {f"{p_id}.json" for p_id in [panel_id, *SHIPPED_PANEL_IDS]}
    # The seeded-ids record sits beside the panel files; nothing else may.
    assert names == expected | {".seeded-defaults"}


def test_patch_panel_persists_an_edit_to_a_shipped_default(client):
    """The point of `ensure_defaults_seeded`: once seeded, a shipped
    panel is an ordinary library entry - editing it must not be silently
    reverted, here or on a later restart (covered at the library level
    by test_panels.py)."""
    client.get("/api/panels")  # trigger seeding (already done at app startup too)
    r = client.patch("/api/panels/luxen-ln-10p", json={"voc": 23.9})
    assert r.status_code == 200
    assert r.json()["voc"] == 23.9
    assert _panel_voc(client, "luxen-ln-10p") == 23.9


def test_patch_panel_rejects_an_empty_name(client):
    panel_id = _create_panel(client, name="Acme A-1").json()["id"]
    r = client.patch(f"/api/panels/{panel_id}", json={"name": "   "})
    assert r.status_code == 400


def test_patch_panel_rejects_an_oversized_field(client):
    panel_id = _create_panel(client, name="Acme A-1").json()["id"]
    r = client.patch(f"/api/panels/{panel_id}", json={"notes": "x" * (_PANEL_NOTES_MAX_LEN + 1)})
    assert r.status_code == 400


@pytest.mark.parametrize("field", ["p_max_w", "voc", "isc", "vmp", "imp"])
def test_patch_panel_rejects_a_non_positive_number(client, field):
    panel_id = _create_panel(client, name="Acme A-1").json()["id"]
    r = client.patch(f"/api/panels/{panel_id}", json={field: -1.0})
    assert r.status_code == 400


def test_patch_panel_unknown_id_is_404(client):
    r = client.patch("/api/panels/does-not-exist", json={"voc": 1.0})
    assert r.status_code == 404


def test_patch_panel_rejects_an_id_with_disallowed_characters(client):
    r = client.patch("/api/panels/weird id", json={"voc": 1.0})
    assert r.status_code == 400


def test_get_panels_lists_a_malformed_file_without_failing_the_whole_list(client):
    client.get("/api/panels")  # seed defaults first
    client.panel_dir.mkdir(parents=True, exist_ok=True)
    (client.panel_dir / "bad.json").write_text("not json")
    r = client.get("/api/panels")
    assert r.status_code == 200
    entries = r.json()
    assert any(e.get("id") == "luxen-ln-10p" for e in entries)
    assert any("error" in e for e in entries)


def test_the_seeded_ids_record_is_not_listed_as_a_broken_panel(client):
    entries = client.get("/api/panels").json()
    assert (client.panel_dir / ".seeded-defaults").exists()
    assert all("error" not in e for e in entries)
    assert {e["id"] for e in entries} == SHIPPED_PANEL_IDS


def test_a_deleted_shipped_panel_stays_deleted_after_a_server_restart(
    client, monkeypatch, tmp_path
):
    client.get("/api/panels")  # seed defaults first
    (client.panel_dir / "luxen-ln-10p.json").unlink()

    # A restart is a fresh create_app() against the same directories.
    with _make_client(monkeypatch, tmp_path) as restarted:
        ids = {p["id"] for p in restarted.get("/api/panels").json()}
        assert ids == SHIPPED_PANEL_IDS - {"luxen-ln-10p"}


def test_an_edited_shipped_panel_survives_a_server_restart(client, monkeypatch, tmp_path):
    assert client.patch("/api/panels/luxen-ln-10p", json={"voc": 23.9}).status_code == 200
    with _make_client(monkeypatch, tmp_path) as restarted:
        assert _panel_voc(restarted, "luxen-ln-10p") == 23.9


def test_a_custom_panel_named_like_a_shipped_default_gets_a_suffixed_id(client):
    created = _create_panel(client, name="Luxen LN-10P", voc=99.0)
    assert created.status_code == 200
    assert created.json()["id"] == "luxen-ln-10p-2"

    # Both exist, and the shipped one still has its own label values.
    assert _panel_voc(client, "luxen-ln-10p-2") == 99.0
    assert _panel_voc(client, "luxen-ln-10p") == 23.5


def test_a_malformed_shipped_default_does_not_stop_the_server_starting(
    monkeypatch, tmp_path, caplog
):
    from mpp_sdk.panels import defaults as panel_defaults

    shipped = tmp_path / "shipped"
    shipped.mkdir()
    (shipped / "broken.json").write_text("{not json")
    (shipped / "good.json").write_text(
        json.dumps({"schema": 1, "id": "good-one", "name": "Good one", "voc": 20.0})
    )
    monkeypatch.setattr(panel_defaults, "_defaults_dir", lambda: shipped)

    with (
        caplog.at_level("WARNING", logger="mpp_sdk.panels.defaults"),
        _make_client(monkeypatch, tmp_path / "app") as booted,  # must not raise
    ):
        r = booted.get("/api/panels")

    assert r.status_code == 200
    assert [p["id"] for p in r.json()] == ["good-one"]
    assert any("broken.json" in rec.getMessage() for rec in caplog.records)


def test_panels_routes_are_unaffected_by_demo_mode(demo_client):
    r = demo_client.get("/api/panels")
    assert r.status_code == 200
    ids = {p["id"] for p in r.json()}
    assert ids == SHIPPED_PANEL_IDS


# ------------------------------------------------------------------
# GET /api/session-templates
# ------------------------------------------------------------------


def test_get_session_templates_lists_the_shipped_templates(client):
    r = client.get("/api/session-templates")
    assert r.status_code == 200
    ids = {t["template_id"] for t in r.json()}
    assert ids == {
        "single-panel-characterization",
        "full-setup-characterization",
        "dimmer-bench",
    }
    for entry in r.json():
        assert entry.keys() == {"template_id", "version", "title", "setup", "n_steps"}
        assert entry["n_steps"] > 0


def test_get_session_template_returns_the_full_template(client):
    r = client.get("/api/session-templates/single-panel-characterization")
    assert r.status_code == 200
    body = r.json()
    assert body["setup"] == "single"
    assert body["field_defs"][0]["default"] == "Luxen LN-10P, 10 W, 12 V"
    step_ids = [s["id"] for s in body["steps"]]
    assert len(step_ids) == len(set(step_ids)), "step ids must be unique"


def test_get_session_template_unknown_id_is_404(client):
    r = client.get("/api/session-templates/does-not-exist")
    assert r.status_code == 404


# ------------------------------------------------------------------
# POST /api/sessions
# ------------------------------------------------------------------


def _create_session(
    client, template_id="single-panel-characterization", title="Panel A alone", **kw
):
    body = {"template_id": template_id, "title": title, **kw}
    return client.post("/api/sessions", json=body)


def test_post_create_session_returns_the_new_session(client):
    r = _create_session(client)
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "Panel A alone"
    assert body["template_id"] == "single-panel-characterization"
    assert body["setup"] == "single"
    assert body["fields"]["panel"] == "Luxen LN-10P, 10 W, 12 V"
    assert all(s["status"] == "todo" for s in body["steps"])
    assert body["open_questions"][0]["id"] == "temperature"


def test_post_create_session_writes_a_file_under_the_session_dir(client):
    r = _create_session(client)
    session_id = r.json()["id"]
    assert (client.session_dir / f"{session_id}.json").exists()


def test_post_create_session_overrides_field_defaults(client):
    r = _create_session(client, fields={"operator": "bench operator"})
    assert r.json()["fields"]["operator"] == "bench operator"
    # An untouched field keeps its template default.
    assert r.json()["fields"]["adc_range"] == "Low"


def test_post_create_session_rejects_an_unknown_template(client):
    r = _create_session(client, template_id="does-not-exist")
    assert r.status_code == 400


def test_post_create_session_rejects_an_empty_title(client):
    r = _create_session(client, title="   ")
    assert r.status_code == 400


def test_post_create_session_rejects_an_oversized_title(client):
    r = _create_session(client, title="x" * (_SESSION_TITLE_MAX_LEN + 1))
    assert r.status_code == 400


def test_post_create_session_rejects_an_oversized_field_value(client):
    r = _create_session(client, fields={"operator": "x" * (_SESSION_FIELD_VALUE_MAX_LEN + 1)})
    assert r.status_code == 400


# ------------------------------------------------------------------
# GET /api/sessions/{id}, GET /api/sessions
# ------------------------------------------------------------------


def test_get_session_returns_the_full_record(client):
    session_id = _create_session(client).json()["id"]
    r = client.get(f"/api/sessions/{session_id}")
    assert r.status_code == 200
    assert r.json()["id"] == session_id


def test_get_session_unknown_id_is_404(client):
    r = client.get("/api/sessions/does-not-exist")
    assert r.status_code == 404


def test_get_session_rejects_an_id_with_disallowed_characters(client):
    r = client.get("/api/sessions/weird id")
    assert r.status_code == 400


def test_session_path_rejects_an_id_containing_a_slash(client):
    with pytest.raises(fastapi.HTTPException) as exc_info:
        _session_path("../secret")
    assert exc_info.value.status_code == 400


def test_get_sessions_lists_newest_first_with_progress_counts(client):
    first = _create_session(client, title="first").json()
    second = _create_session(client, title="second").json()
    # Two different titles always mint different ids (the slug differs),
    # even if both land in the same second.
    assert first["id"] != second["id"]

    r = client.get("/api/sessions")
    assert r.status_code == 200
    ids = [entry["id"] for entry in r.json()]
    assert ids == sorted(ids, reverse=True)
    for entry in r.json():
        assert entry.keys() == {
            "id",
            "title",
            "template_id",
            "setup",
            "created_at",
            "updated_at",
            "n_steps",
            "n_done",
            "n_failed",
        }
        assert entry["n_done"] == 0
        assert entry["n_failed"] == 0


def test_get_sessions_progress_counts_reflect_step_status(client):
    session_id = _create_session(client).json()["id"]
    client.patch(
        f"/api/sessions/{session_id}",
        json={
            "steps": [
                {"id": "po-held-power", "status": "done"},
                {"id": "firmware-config", "status": "failed"},
            ]
        },
    )
    entry = next(e for e in client.get("/api/sessions").json() if e["id"] == session_id)
    assert entry["n_done"] == 1
    assert entry["n_failed"] == 1


# ------------------------------------------------------------------
# PATCH /api/sessions/{id}
# ------------------------------------------------------------------


def test_patch_session_updates_title_and_fields(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}",
        json={"title": "Panel A, second pass", "fields": {"operator": "bench operator"}},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "Panel A, second pass"
    assert body["fields"]["operator"] == "bench operator"
    # Fields not named in the patch are untouched.
    assert body["fields"]["panel"] == "Luxen LN-10P, 10 W, 12 V"


def test_patch_session_updates_a_step_status_value_and_notes(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}",
        json={
            "steps": [
                {
                    "id": "po-held-power",
                    "status": "done",
                    "value": 12.5,
                    "notes": "held power against the curve MPP",
                }
            ]
        },
    )
    assert r.status_code == 200
    step = next(s for s in r.json()["steps"] if s["id"] == "po-held-power")
    assert step["status"] == "done"
    assert step["value"] == 12.5
    assert step["notes"] == "held power against the curve MPP"
    # Every other step is untouched.
    other = next(s for s in r.json()["steps"] if s["id"] == "firmware-config")
    assert other["status"] == "todo"


def test_patch_session_updates_an_open_question_answer(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}",
        json={"open_questions": [{"id": "temperature", "answer": "measured by hand"}]},
    )
    assert r.status_code == 200
    q = next(q for q in r.json()["open_questions"] if q["id"] == "temperature")
    assert q["answer"] == "measured by hand"


def test_patch_session_sets_updated_at_server_side(client):
    session_id = _create_session(client).json()["id"]
    created_at = client.get(f"/api/sessions/{session_id}").json()["updated_at"]
    r = client.patch(f"/api/sessions/{session_id}", json={"title": "renamed"})
    assert r.status_code == 200
    assert r.json()["updated_at"] >= created_at


def test_patch_session_ignores_a_client_supplied_updated_at(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}",
        json={"title": "renamed", "updated_at": "1999-01-01T00:00:00+00:00"},
    )
    assert r.status_code == 200
    assert r.json()["updated_at"] != "1999-01-01T00:00:00+00:00"


def test_patch_session_rejects_an_unknown_step_id(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}", json={"steps": [{"id": "does-not-exist", "status": "done"}]}
    )
    assert r.status_code == 400
    assert "does-not-exist" in r.json()["detail"]


def test_patch_session_rejects_an_unknown_open_question_id(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}",
        json={"open_questions": [{"id": "does-not-exist", "answer": "x"}]},
    )
    assert r.status_code == 400


@pytest.mark.parametrize("status", ["bogus", "", "DONE"])
def test_patch_session_rejects_an_invalid_status(client, status):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}", json={"steps": [{"id": "po-held-power", "status": status}]}
    )
    assert r.status_code == 400


def test_patch_session_rejects_an_oversized_notes_field(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}",
        json={"steps": [{"id": "po-held-power", "notes": "x" * (_SESSION_NOTES_MAX_LEN + 1)}]},
    )
    assert r.status_code == 400


def test_patch_session_rejects_an_oversized_field_value(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}",
        json={"fields": {"operator": "x" * (_SESSION_FIELD_VALUE_MAX_LEN + 1)}},
    )
    assert r.status_code == 400


def test_patch_session_rejects_an_oversized_title(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}", json={"title": "x" * (_SESSION_TITLE_MAX_LEN + 1)}
    )
    assert r.status_code == 400


def test_patch_session_writes_atomically_no_temp_file_left_behind(client):
    """A crash mid-write must never leave a half-written session - checked
    here by confirming a normal PATCH leaves no stray temp file in the
    session directory (mpp_sdk.sessions.library.update writes to a temp
    file in the same directory, then os.replace)."""
    session_id = _create_session(client).json()["id"]
    client.patch(f"/api/sessions/{session_id}", json={"title": "renamed"})
    names = {p.name for p in client.session_dir.iterdir()}
    assert names == {f"{session_id}.json"}


def test_patch_session_unknown_id_is_404(client):
    r = client.patch("/api/sessions/does-not-exist", json={"title": "x"})
    assert r.status_code == 404


def test_patch_session_rejects_an_id_with_disallowed_characters(client):
    r = client.patch("/api/sessions/weird id", json={"title": "x"})
    assert r.status_code == 400


# ------------------------------------------------------------------
# DELETE /api/sessions/{id}
# ------------------------------------------------------------------


def test_delete_session_removes_the_file(client):
    session_id = _create_session(client).json()["id"]
    r = client.delete(f"/api/sessions/{session_id}")
    assert r.status_code == 204
    assert not (client.session_dir / f"{session_id}.json").exists()
    assert client.get(f"/api/sessions/{session_id}").status_code == 404


def test_delete_session_unknown_id_is_404(client):
    r = client.delete("/api/sessions/does-not-exist")
    assert r.status_code == 404


def test_delete_session_rejects_an_id_with_disallowed_characters(client):
    r = client.delete("/api/sessions/weird id")
    assert r.status_code == 400


# ------------------------------------------------------------------
# Sessions work the same in --demo mode - no special-casing needed server
# side, since the frontend is what blocks writes there.
# ------------------------------------------------------------------


def test_sessions_routes_are_unaffected_by_demo_mode(demo_client):
    r = _create_session(demo_client)
    assert r.status_code == 200
    session_id = r.json()["id"]
    assert demo_client.get(f"/api/sessions/{session_id}").status_code == 200


# ------------------------------------------------------------------
# Sessions: review follow-ups
# ------------------------------------------------------------------


def test_get_sessions_lists_a_malformed_file_without_failing_the_whole_list(client):
    _create_session(client, title="good")
    client.session_dir.mkdir(parents=True, exist_ok=True)
    (client.session_dir / "bad.json").write_text("not json")
    r = client.get("/api/sessions")
    assert r.status_code == 200
    entries = r.json()
    assert any(e.get("title") == "good" for e in entries)
    assert any("error" in e for e in entries)


def test_patch_session_cannot_change_fixed_fields(client):
    created = _create_session(client).json()
    session_id = created["id"]
    step = next(s for s in created["steps"] if s["id"] == "baseline-curve")
    r = client.patch(
        f"/api/sessions/{session_id}",
        json={
            "id": "other-id",
            "template_id": "full-setup-characterization",
            "created_at": "1999-01-01T00:00:00+00:00",
            "steps": [{"id": "baseline-curve", "repeats": 1, "kind": "text", "title": "x"}],
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == session_id
    assert body["template_id"] == created["template_id"]
    assert body["created_at"] == created["created_at"]
    patched = next(s for s in body["steps"] if s["id"] == "baseline-curve")
    assert patched["repeats"] == step["repeats"] == 3
    assert patched["kind"] == "curve"
    assert patched["title"] == step["title"]


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_patch_session_rejects_a_non_finite_value(client, value):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}",
        content=f'{{"steps": [{{"id": "po-held-power", "value": {value}}}]}}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400
    # The file on disk stays strict JSON.
    text = (client.session_dir / f"{session_id}.json").read_text()
    assert "NaN" not in text and "Infinity" not in text


def test_post_create_session_rejects_a_field_the_template_does_not_define(client):
    r = _create_session(client, fields={"not-a-field": "x"})
    assert r.status_code == 400


def test_patch_session_rejects_a_field_the_session_does_not_have(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(f"/api/sessions/{session_id}", json={"fields": {"not-a-field": "x"}})
    assert r.status_code == 400


# ------------------------------------------------------------------
# Sessions: panel model snapshot fields are read-only server-side
# ------------------------------------------------------------------


def _session_file_text(client, session_id):
    return (client.session_dir / f"{session_id}.json").read_text()


@pytest.mark.parametrize(
    "key", ["panel_model_voc", "panel_model_isc", "panel_model_vmp", "panel_model_imp"]
)
def test_patch_session_rejects_a_change_to_a_snapshot_field(client, key):
    created = _create_session(client, fields={key: "1.5"}).json()
    before = _session_file_text(client, created["id"])
    r = client.patch(f"/api/sessions/{created['id']}", json={"fields": {key: "999999"}})
    assert r.status_code == 400
    assert key in r.json()["detail"]
    # Refused outright: nothing was written.
    assert _session_file_text(client, created["id"]) == before
    assert client.get(f"/api/sessions/{created['id']}").json()["fields"][key] == "1.5"


@pytest.mark.parametrize("prefix", ["panel_a_model", "panel_b_model"])
def test_patch_session_rejects_a_change_to_a_full_setup_snapshot_field(client, prefix):
    created = _create_session(client, template_id="full-setup-characterization").json()
    r = client.patch(f"/api/sessions/{created['id']}", json={"fields": {f"{prefix}_voc": "9"}})
    assert r.status_code == 400


def test_patch_session_rejects_a_mixed_patch_without_applying_the_editable_part(client):
    created = _create_session(client).json()
    r = client.patch(
        f"/api/sessions/{created['id']}",
        json={"fields": {"operator": "bench operator", "panel_model_voc": "999999"}},
    )
    assert r.status_code == 400
    assert client.get(f"/api/sessions/{created['id']}").json()["fields"]["operator"] == ""


def test_patch_session_still_allows_editing_a_non_snapshot_field(client):
    created = _create_session(client, fields={"panel_model_voc": "23.5"}).json()
    r = client.patch(
        f"/api/sessions/{created['id']}",
        json={"fields": {"operator": "bench operator", "panel": "Luxen LN-10P, 10 W"}},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["fields"]["operator"] == "bench operator"
    assert body["fields"]["panel"] == "Luxen LN-10P, 10 W"
    # The snapshot the session was created with is untouched.
    assert body["fields"]["panel_model_voc"] == "23.5"


def test_post_create_session_still_accepts_the_snapshot_values(client):
    # Creation is the one moment a snapshot field is written: the picker
    # sends the panel model's values here, so only PATCH is locked.
    r = _create_session(client, fields={"panel_model_voc": "23.5", "panel_model_isc": "0.57"})
    assert r.status_code == 200
    assert r.json()["fields"]["panel_model_voc"] == "23.5"


def test_patch_session_read_only_fields_come_from_the_template_not_a_key_pattern(
    client, monkeypatch
):
    """A snapshot field the server has never heard of is protected the
    moment a template declares it `readonly` - and a field whose name
    merely looks like a snapshot key is not, unless declared. The check
    reads the template's field_defs, not the key's shape."""
    real = get_template("single-panel-characterization")
    fake = replace(
        real,
        field_defs=real.field_defs
        + (
            FieldDef(key="irradiance_snapshot", label="Irradiance", readonly=True),
            FieldDef(key="notes_model_voc", label="Looks like a snapshot key, is not"),
        ),
    )
    monkeypatch.setattr(server_module, "get_session_template", lambda _id: fake)
    created = _create_session(client).json()

    locked = client.patch(
        f"/api/sessions/{created['id']}", json={"fields": {"irradiance_snapshot": "1"}}
    )
    assert locked.status_code == 400

    free = client.patch(f"/api/sessions/{created['id']}", json={"fields": {"notes_model_voc": "x"}})
    assert free.status_code == 200
    assert free.json()["fields"]["notes_model_voc"] == "x"


def test_patch_session_of_a_session_whose_template_is_gone_still_works(client, monkeypatch):
    created = _create_session(client).json()

    def gone(template_id):
        raise KeyError(template_id)

    monkeypatch.setattr(server_module, "get_session_template", gone)
    r = client.patch(f"/api/sessions/{created['id']}", json={"fields": {"operator": "someone"}})
    assert r.status_code == 200


def test_session_template_route_exposes_which_fields_are_read_only(client):
    body = client.get("/api/session-templates/single-panel-characterization").json()
    readonly = {fd["key"] for fd in body["field_defs"] if fd["readonly"]}
    assert readonly == {"panel_model_voc", "panel_model_isc", "panel_model_vmp", "panel_model_imp"}


def test_patch_session_rejects_a_duplicate_step_id(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}",
        json={"steps": [{"id": "po-run", "status": "done"}, {"id": "po-run", "status": "failed"}]},
    )
    assert r.status_code == 400


def test_patch_session_rejects_a_duplicate_open_question_id(client):
    session_id = _create_session(client).json()["id"]
    r = client.patch(
        f"/api/sessions/{session_id}",
        json={
            "open_questions": [
                {"id": "temperature", "answer": "a"},
                {"id": "temperature", "answer": "b"},
            ]
        },
    )
    assert r.status_code == 400


def test_get_pico_config_returns_defaults(client):
    r = client.get("/api/pico-config")
    assert r.status_code == 200
    data = r.json()
    assert data["config"]["vin_range"] == "low"
    assert data["config"]["vout_range"] == "low"
    assert data["config"]["ron_mohm"] == 6
    assert data["config"]["max31865"] is False
    assert data["config"]["i_max_ma"] == 1000
    assert data["config"]["v_max_mv"] == 45000
    assert data["config"]["psu_enabled"] is False
    assert data["config"]["psu_open_loop"] is False
    assert data["config"]["psu_vout_target_mv"] == 5000
    assert data["config"]["psu_fixed_duty"] == 0.5
    assert data["defaults"]["vin_range"] == "low"


def test_post_pico_config_enqueues_and_caches_only_after_apply(client):
    r = client.post(
        "/api/pico-config",
        json={
            "vin_range": "mid",
            "ron_mohm": 12,
            "max31865": True,
            "i_max_ma": 900,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "queued"
    pending = client.get("/api/pico-config", params={"request_id": body["request_id"]})
    assert pending.json()["request"] is None

    cmd = client.commands.get_nowait()
    assert isinstance(cmd, tuple)
    assert cmd[0] == "config"
    assert cmd[1]["vin_range"] == "mid"
    assert cmd[1]["i_max_ma"] == 900

    # Not applied to the board yet, so GET still shows the old value.
    assert client.get("/api/pico-config").json()["config"]["vin_range"] == "low"


class _ConfigSource:
    def __init__(self, fail: Exception | None = None):
        self.fail = fail
        self.calls: list[dict] = []

    def configure(self, **kwargs):
        if self.fail is not None:
            raise self.fail
        self.calls.append(kwargs)

    def reset_cutoff(self):
        self.calls.append({"reset_cutoff": True})


def test_apply_pico_config_updates_the_cache_after_the_board_takes_it():
    cache = _SweepCache()
    config = server_module._ConfigCache()
    src = _ConfigSource()
    server_module._apply_pico_config(src, cache, config, {"vin_range": "mid", "i_max_ma": 900})
    assert src.calls[0]["vin_range"] == "mid"
    snap = config.snapshot()["config"]
    assert snap["vin_range"] == "mid"
    assert snap["i_max_ma"] == 900


@pytest.mark.parametrize("exc", [ValueError("bad"), OSError("EIO"), RuntimeError("spi")])
def test_apply_pico_config_failure_keeps_the_cache_and_reports(exc):
    cache = _SweepCache()
    config = server_module._ConfigCache()
    server_module._apply_pico_config(_ConfigSource(fail=exc), cache, config, {"vin_range": "mid"})
    assert config.snapshot()["config"]["vin_range"] == "low"
    assert "config failed" in (cache.snapshot().command_error or "")


def test_post_pico_config_refuses_psu_mode_without_confirm(client):
    r = client.post("/api/pico-config", json={"psu_enabled": True})
    assert r.status_code == 400
    assert "panel" in r.json()["detail"]
    assert client.commands.empty()


def test_post_pico_config_passes_the_psu_confirm_to_the_board(client):
    r = client.post("/api/pico-config", json={"psu_enabled": True, "psu_confirm": True})
    assert r.status_code == 200
    _, payload, _ = client.commands.get_nowait()
    assert payload["psu_enabled"] is True
    assert payload["psu_confirm"] is True


def test_apply_pico_config_does_not_cache_the_confirm_flag():
    cache = _SweepCache()
    config = server_module._ConfigCache()
    src = _ConfigSource()
    server_module._apply_pico_config(src, cache, config, {"psu_enabled": True, "psu_confirm": True})
    assert src.calls[0]["psu_confirm"] is True
    assert "psu_confirm" not in config.snapshot()["config"]


def test_apply_pico_config_records_the_result_for_the_request():
    cache = _SweepCache()
    config = server_module._ConfigCache()
    server_module._apply_pico_config(_ConfigSource(), cache, config, {"ron_mohm": 9}, 1)
    assert config.result(1) == {"ok": True, "confirmed": True, "error": None}

    failing = _ConfigSource(fail=RuntimeError("no ack"))
    server_module._apply_pico_config(failing, cache, config, {"ron_mohm": 11}, 2)
    assert config.result(2) == {"ok": False, "confirmed": True, "error": "no ack"}
    assert config.snapshot()["config"]["ron_mohm"] == 9
    assert config.snapshot()["last_error"] == "no ack"


def test_apply_pico_config_old_firmware_is_not_shown_as_confirmed():
    class _Unconfirmed(_ConfigSource):
        def configure(self, **kwargs):
            return False

    config = server_module._ConfigCache()
    server_module._apply_pico_config(_Unconfirmed(), _SweepCache(), config, {"ron_mohm": 9}, 1)
    assert config.result(1)["confirmed"] is False
    assert "NOT confirmed" in config.snapshot()["last_warning"]


def test_apply_pico_config_lost_psu_off_stays_loud():
    class _LostOff(_ConfigSource):
        def configure(self, **kwargs):
            if kwargs.get("psu_enabled") is False:
                raise RuntimeError("PSU OFF NOT CONFIRMED")
            self.calls.append(kwargs)

    cache = _SweepCache()
    config = server_module._ConfigCache()
    server_module._apply_pico_config(
        _ConfigSource(), cache, config, {"psu_enabled": True, "psu_confirm": True}
    )
    src = _LostOff()
    server_module._apply_pico_config(src, cache, config, {"ron_mohm": 9, "psu_enabled": False})
    assert config.snapshot()["config"]["psu_enabled"] is True
    # Another command that works must not hide it, nor may a link restart.
    server_module._apply_pico_config(src, cache, config, {"ron_mohm": 8})
    config.reset_to_boot_defaults()
    assert config.snapshot()["psu_alert"] == "PSU OFF NOT CONFIRMED"
    assert config.snapshot()["config"]["psu_enabled"] is True

    server_module._apply_pico_config(_ConfigSource(), cache, config, {"psu_enabled": False})
    assert config.snapshot()["psu_alert"] is None
    assert config.snapshot()["config"]["psu_enabled"] is False


@pytest.mark.parametrize("may_be_on", [False, True])
def test_apply_pico_config_failed_psu_on(may_be_on):
    class _FailedOn(_ConfigSource):
        def configure(self, **kwargs):
            exc = RuntimeError("PSU not switched on")
            exc.psu_enabled = may_be_on
            raise exc

    config = server_module._ConfigCache()
    server_module._apply_pico_config(
        _FailedOn(), _SweepCache(), config, {"psu_enabled": True, "psu_confirm": True}
    )
    assert config.snapshot()["config"]["psu_enabled"] is may_be_on
    assert bool(config.snapshot()["psu_alert"]) is may_be_on


def test_apply_pico_config_never_turns_the_psu_on_after_a_failed_target():
    class _LostTarget(_ConfigSource):
        def configure(self, **kwargs):
            if "psu_vout_target_mv" in kwargs:
                raise RuntimeError("lost")
            self.calls.append(kwargs)

    src = _LostTarget()
    server_module._apply_pico_config(
        src,
        _SweepCache(),
        server_module._ConfigCache(),
        {"psu_vout_target_mv": 9000, "psu_enabled": True, "psu_confirm": True},
    )
    assert src.calls == []


def test_partial_sweep_is_flagged_and_cannot_be_saved(client):
    client.cache.set(SweepPoints([(20.0, 0.0), (10.0, 0.5)], partial=True), "ok")
    assert client.get("/api/data").json()["incomplete"] is True
    body = {"label": "x", "measurement": "baseline", "panels": [{"id": "A", "tilt_deg": 0}]}
    r = client.post("/api/save-curve", json=body)
    assert r.status_code == 409
    assert "safety abort" in r.json()["detail"]

    client.cache.set(SweepPoints([(20.0, 0.0), (10.0, 0.5)]), "ok")
    assert client.get("/api/data").json()["incomplete"] is False


@pytest.mark.parametrize(
    "body",
    [
        {"i_max_ma": 0},
        {"i_max_ma": 1500},
        {"v_max_mv": 99999},
        {"vin_range": "bogus"},
        {"psu_vout_target_mv": 30000},
        {"psu_fixed_duty": 1.0},
    ],
)
def test_post_pico_config_refuses_out_of_range_values(client, body):
    r = client.post("/api/pico-config", json=body)
    assert r.status_code == 422
    assert client.commands.empty()


def test_post_pico_reset_cutoff_enqueues(client):
    r = client.post("/api/pico-config/reset-cutoff")
    assert r.status_code == 200
    cmd = client.commands.get_nowait()
    assert isinstance(cmd, tuple)
    assert cmd[0] == "config"
    assert cmd[1] == {"reset_cutoff": True}


def test_post_pico_config_refuses_when_hardware_run_in_progress(client):
    client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)
    try:
        r = client.post("/api/pico-config", json={"vin_range": "mid"})
        assert r.status_code == 409
        r_reset = client.post("/api/pico-config/reset-cutoff")
        assert r_reset.status_code == 409
    finally:
        client.run_cache.finish(aborted=True, reason="test", saved_run_id=None)


# ------------------------------------------------------------------
# Sweep pending, poll thread faults, input bounds, bad library files
# ------------------------------------------------------------------


def test_start_run_refuses_after_the_sweep_command_left_the_queue(client):
    """The poll thread takes the command off the queue at once, but the
    sweep shows `active` only at its first point, one to three seconds
    later. A run accepted in that gap records duty the firmware never
    applies."""
    assert client.post("/api/start-sweep").status_code == 204
    client.commands.get_nowait()  # what the poll thread does
    r = client.post("/api/runs/start", json={"algorithm": "P&O"})
    assert r.status_code == 409
    assert client.run_requests.empty()


def test_start_run_is_allowed_once_the_pending_sweep_result_lands(client):
    client.post("/api/start-sweep")
    client.commands.get_nowait()
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    r = client.post("/api/runs/start", json={"algorithm": "P&O"})
    assert r.status_code == 200


def test_sweep_pending_ignores_a_stale_inactive_frame_before_the_sweep_starts():
    cache = _SweepCache()
    cache.mark_sweep_pending()
    cache.set_progress(_FakeProgress(19, 0.03, 0.12, active=False))
    assert cache.sweep_pending()
    cache.set_progress(_FakeProgress(0, 21.3, 0.006, active=True))
    assert cache.sweep_pending()
    cache.set_progress(_FakeProgress(19, 0.03, 0.12, active=False))
    assert not cache.sweep_pending()


def test_sweep_pending_times_out_when_the_sweep_never_starts(monkeypatch):
    """A dark-panel sweep aborts before its first point and never goes
    active, so only the timeout clears it."""
    now = [100.0]
    monkeypatch.setattr(server_module.time, "monotonic", lambda: now[0])
    cache = _SweepCache()
    cache.mark_sweep_pending()
    now[0] += _SWEEP_PENDING_TIMEOUT_S - 1
    assert cache.sweep_pending()
    now[0] += 2
    assert not cache.sweep_pending()


def test_poll_loop_keeps_running_after_an_oserror(monkeypatch):
    """spidev raises OSError, not RuntimeError. Before, one such error
    ended the only thread that may touch the board."""
    shutdown = threading.Event()
    calls = {"n": 0}

    class _FlakySource:
        consecutive_bad_frames = 0

        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def poll_sweep_progress(self):
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError("EIO")
            shutdown.set()
            return None

        def request_sweep(self):
            return None

    fake_module = types.ModuleType("mpp_sdk.io.spi_mcu")
    fake_module.SpiMcuSource = _FlakySource
    monkeypatch.setitem(sys.modules, "mpp_sdk.io.spi_mcu", fake_module)
    cache = _SweepCache()
    _poll_loop(cache, queue.Queue(), 0, 0, 200_000, 0.0, shutdown_event=shutdown)
    assert calls["n"] == 2
    assert cache.snapshot().link == "waiting for sweep"


def test_run_live_finishes_the_run_when_the_relay_release_fails(client):
    """Before, the exception left the run slot "running" for good, so every
    later start returned 409 until a server restart."""

    class _BrokenRelaySource(_FakeRunSource):
        def release_relay(self):
            raise OSError("SPI gone")

    request = _RunRequest(
        spec=_po_spec(), duration_s=0.02, v_max=40.0, i_max=0.9, curve_ref=None, label="bench"
    )
    assert client.run_cache.try_start(algorithm="P&O", label="bench", curve_ref=None)
    _run_live(_BrokenRelaySource(), client.cache, client.run_cache, request, client.stop_event)
    live = client.get("/api/runs/live").json()
    assert live["status"] == "done"
    assert live["aborted"] is True
    assert "relay release failed" in live["abort_reason"]


def test_save_curve_refuses_a_non_finite_tilt(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    r = client.post(
        "/api/save-curve",
        content='{"panels": [{"id": "A", "tilt_deg": NaN}]}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 400


def test_save_curve_refuses_an_oversized_label(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    r = client.post("/api/save-curve", json={"label": "x" * (_CURVE_LABEL_MAX_LEN + 1)})
    assert r.status_code == 400


def test_start_run_refuses_an_oversized_label(client):
    r = client.post(
        "/api/runs/start",
        json={"algorithm": "P&O", "simulated": True, "label": "x" * (_RUN_LABEL_MAX_LEN + 1)},
    )
    assert r.status_code == 400


def test_a_curve_file_that_is_not_an_object_shows_as_an_error_entry(client, tmp_path):
    """Before, one such file made GET /api/curves return 500 for the whole
    library."""
    _save(tmp_path, label="good")
    (tmp_path / "bad.json").write_text("[]")
    r = client.get("/api/curves")
    assert r.status_code == 200


def test_run_config_current_limit_is_below_the_sensor_maximum(client):
    assert client.get("/api/run-config").json()["default_i_max"] < 0.999


# ------------------------------------------------------------------
# Cross-site requests (Origin) and DNS rebinding (Host)
# ------------------------------------------------------------------


def test_a_state_changing_request_from_another_site_is_refused(client):
    r = client.post("/api/start-sweep", headers={"origin": "http://evil.example"})
    assert r.status_code == 403
    assert client.commands.empty()


def test_a_same_origin_request_is_allowed(client):
    r = client.post("/api/start-sweep", headers={"origin": "http://testserver"})
    assert r.status_code == 204


def test_a_request_without_origin_is_allowed(client):
    """curl, scripts and the tests send no Origin header."""
    assert client.post("/api/start-sweep").status_code == 204


def test_a_cross_site_read_is_not_blocked_by_the_origin_check(client):
    """The browser keeps a cross-site page from reading the answer; the
    Origin check only guards requests that change state."""
    r = client.get("/api/data", headers={"origin": "http://evil.example"})
    assert r.status_code == 200


def _client_with_allowed_hosts(monkeypatch, tmp_path, allowed):
    monkeypatch.setenv("MPP_SDK_CURVE_DIR", str(tmp_path))
    monkeypatch.setenv("MPP_SDK_PANEL_DIR", str(tmp_path / "panels"))
    app = create_app(_SweepCache(), queue.Queue(), allowed_hosts=frozenset(allowed))
    return TestClient(app)


@pytest.mark.parametrize(
    "host", ["bench-pi.local:8000", "localhost:8000", "10.0.0.5:8000", "[::1]:8000"]
)
def test_allowed_hosts_accepts_known_names_and_any_ip(monkeypatch, tmp_path, host):
    test_client = _client_with_allowed_hosts(monkeypatch, tmp_path, {"localhost", "bench-pi.local"})
    assert test_client.get("/api/data", headers={"host": host}).status_code == 200


def test_allowed_hosts_refuses_an_unknown_name(monkeypatch, tmp_path):
    """A DNS-rebinding page reaches the server under the attacker's name."""
    test_client = _client_with_allowed_hosts(monkeypatch, tmp_path, {"localhost"})
    r = test_client.get("/api/data", headers={"host": "rebind.evil.example:8000"})
    assert r.status_code == 403


def test_default_allowed_hosts_include_this_machine(monkeypatch):
    monkeypatch.setattr(server_module.socket, "gethostname", lambda: "Bench-Pi")
    hosts = server_module._default_allowed_hosts(["lab-host"])
    assert {"localhost", "bench-pi", "bench-pi.local", "lab-host"} <= hosts


def test_simulated_run_saves_settings_control_period_and_timing(client):
    r = client.post(
        "/api/runs/start",
        json={
            "algorithm": "P&O",
            "simulated": True,
            "duration_s": 0.1,
            "control_period_ms": 5,
        },
    )
    assert r.status_code == 200
    _wait_for_run_done(client)
    live = client.get("/api/runs/live").json()
    record = load_run(client.run_dir / f"{live['saved_run_id']}.json")
    assert record.settings["control_period_ms"] == 5
    assert "step_size" in record.settings["algorithm_params"]
    assert record.settings["firmware_commit"] is None
    assert record.step_period_mean_ms >= 5.0
    assert record.step_period_max_ms >= record.step_period_mean_ms
    assert record.bad_frames is None
    saved = client.get(f"/api/runs/{live['saved_run_id']}").json()
    assert saved["settings"]["control_period_ms"] == 5


def test_start_run_rejects_a_non_positive_control_period(client):
    r = client.post(
        "/api/runs/start",
        json={"algorithm": "P&O", "simulated": True, "control_period_ms": 0},
    )
    assert r.status_code == 400


@pytest.mark.parametrize("value", [1000.5, 1e9, 1e300, 0, -3, True, "5"])
def test_start_run_rejects_a_bad_control_period(client, value):
    r = client.post(
        "/api/runs/start",
        json={"algorithm": "P&O", "simulated": True, "control_period_ms": value},
    )
    assert r.status_code in (400, 422)


# ---------------------------------------------------------------------------
# GET /api/sessions/{id}/report.pdf
# ---------------------------------------------------------------------------


def test_session_report_unknown_session_is_404(client):
    assert client.get("/api/sessions/nope/report.pdf").status_code == 404


def test_session_report_invalid_id_is_400(client):
    assert client.get("/api/sessions/bad%20id/report.pdf").status_code == 400


def test_session_report_without_tex_is_503(client, monkeypatch):
    sid = _create_session(client).json()["id"]
    monkeypatch.setattr("mpp_sdk.reports.tex.shutil.which", lambda _name: None)
    r = client.get(f"/api/sessions/{sid}/report.pdf")
    assert r.status_code == 503
    assert "apt install" in r.json()["detail"]


def test_session_report_returns_pdf(client):
    import shutil

    if shutil.which("pdflatex") is None:
        pytest.skip("pdflatex not installed")
    sid = _create_session(client).json()["id"]
    r = client.get(f"/api/sessions/{sid}/report.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert f"{sid}_report.pdf" in r.headers["content-disposition"]
    assert r.content.startswith(b"%PDF")


def test_session_report_with_bench_data(client):
    import re
    import shutil
    import subprocess

    from mpp_sdk.reports import build_session_report, load_from_directory

    if shutil.which("pdflatex") is None or shutil.which("pdfinfo") is None:
        pytest.skip("pdflatex or pdfinfo not installed")
    bench = Path(__file__).resolve().parent.parent / "data" / "bench" / "two_panels_50R_20261017"
    curve_dir = Path(curve_library.default_dir())
    client.run_dir.mkdir(exist_ok=True)
    for f in bench.glob("*.json"):
        if f.name == "session.json":
            dest = client.session_dir
        elif f.name.startswith("curve_"):
            dest = curve_dir
        else:
            dest = client.run_dir
        dest.mkdir(exist_ok=True)
        (dest / f.name).write_text(f.read_text())
    r = client.get("/api/sessions/session/report.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")

    def pages(path):
        info = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True).stdout
        return int(re.search(r"Pages:\s+(\d+)", info).group(1))

    served = curve_dir.parent / "served.pdf"
    served.write_bytes(r.content)
    cli = build_session_report(*load_from_directory(bench), curve_dir.parent / "cli.pdf")
    assert pages(served) == pages(cli) > 1


def test_session_report_builds_never_overlap(client, monkeypatch):
    sid = _create_session(client).json()["id"]
    state = {"now": 0, "max": 0}
    guard = threading.Lock()

    def slow_build(session, curves, runs, out):
        with guard:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
        time.sleep(0.15)
        with guard:
            state["now"] -= 1
        Path(out).write_bytes(b"%PDF-1.4")
        return Path(out)

    monkeypatch.setattr("scripts.curve_tracer.routes_sessions.build_session_report", slow_build)
    codes = []
    threads = [
        threading.Thread(
            target=lambda: codes.append(client.get(f"/api/sessions/{sid}/report.pdf").status_code)
        )
        for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert codes == [200, 200]
    assert state["max"] == 1


def test_auto_time_scale_env_only_applies_in_demo(monkeypatch):
    monkeypatch.setenv("MPP_DEMO_TIME_SCALE", "0.05")
    assert server_module._auto_time_scale(True) == 0.05
    assert server_module._auto_time_scale(False) == 1.0
    monkeypatch.setenv("MPP_DEMO_TIME_SCALE", "50")
    assert server_module._auto_time_scale(True) == 1.0
    monkeypatch.setenv("MPP_DEMO_TIME_SCALE", "fast")
    assert server_module._auto_time_scale(True) == 1.0


# ---------------------------------------------------------------------------
# GET /api/sessions/{id}/bundle.zip
# ---------------------------------------------------------------------------


def test_session_bundle_unknown_session_is_404(client):
    assert client.get("/api/sessions/nope/bundle.zip").status_code == 404


def test_session_bundle_invalid_id_is_400(client):
    assert client.get("/api/sessions/bad%20id/bundle.zip").status_code == 400


def test_session_bundle_zip_is_scrubbed(client):
    import io
    import zipfile

    sid = _create_session(client).json()["id"]
    path = client.session_dir / f"{sid}.json"
    data = json.loads(path.read_text())
    data["fields"]["operator"] = "Jane Doe"
    data["steps"][0]["notes"] = "lab pc 192.168.1.23 in /home/jane/x"
    path.write_text(json.dumps(data))
    r = client.get(f"/api/sessions/{sid}/bundle.zip")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    assert 'filename="session_bundle.zip"' in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        names = zf.namelist()
        text = "\n".join(zf.read(n).decode() for n in names)
    assert sorted(n.split("/")[-1] for n in names) == [
        "README.md",
        "metrics.csv",
        "session.json",
        "stats.csv",
    ]
    for secret in ("Jane", "192.168", "/home/jane", sid):
        assert secret not in text


def test_session_bundle_names_do_not_use_the_session_title(client):
    import io
    import zipfile

    sid = _create_session(client, title="bench pi5 at 192.168.1.5 home fd").json()["id"]
    r = client.get(f"/api/sessions/{sid}/bundle.zip")
    assert r.status_code == 200
    header = r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        names = zf.namelist()
    assert all(n.startswith("session_bundle/") for n in names)
    for secret in ("pi5", "192", "home", "fd", sid):
        assert secret not in header
        assert not any(secret in n for n in names)


def test_session_bundle_scanner_failure_is_422_without_private_text(client, monkeypatch):
    from mpp_sdk.sessions import export as ex

    sid = _create_session(client).json()["id"]
    monkeypatch.setattr(ex, "_readme", lambda *a, **k: "wrote /home/jane/data\n")
    r = client.get(f"/api/sessions/{sid}/bundle.zip")
    assert r.status_code == 422
    assert "README.md: abs-path" in r.json()["detail"]
    assert "jane" not in r.json()["detail"]


def test_curve_and_run_lists_carry_the_title(client):
    from datetime import UTC, datetime

    from mpp_sdk.runs import RunRecord, RunSample
    from mpp_sdk.runs import save as save_run

    save(
        CurveRecord(
            captured_at=datetime(2026, 11, 29, 14, 23, tzinfo=UTC),
            label="s-sweep-before",
            measurement="baseline",
            panels=(PanelSetup(id="A", tilt_deg=90),),
            points=((0.0, 0.5), (10.0, 0.0)),
            title="Reference curve before the runs",
        ),
    )
    save_run(
        RunRecord(
            captured_at=datetime(2026, 11, 29, 14, 23, tzinfo=UTC),
            label="s-po-r1",
            algorithm="P&O",
            samples=(RunSample(t=0.0, voltage=1.0, current=0.1, duty=0.5),),
            curve_ref=None,
            aborted=False,
            notes="",
            title="Perturb & Observe, run 1 of 5",
        ),
        client.run_dir,
    )
    assert client.get("/api/curves").json()[0]["title"] == "Reference curve before the runs"
    assert client.get("/api/runs").json()[0]["title"] == "Perturb & Observe, run 1 of 5"


def test_a_failed_bulk_read_is_retried_and_a_lost_sweep_is_reported(monkeypatch):
    from scripts.curve_tracer import poll

    monkeypatch.setattr(poll, "_BULK_RETRY_DELAY_S", 0.0)

    def fetch_from(*outcomes):
        replies = iter(outcomes)

        def fetch(_src):
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply

        return fetch

    bad = RuntimeError("bulk-frame checksum mismatch")
    assert poll._fetch_with_retry(fetch_from(bad, [(1.0, 2.0)]), None) == [(1.0, 2.0)]
    # The firmware no longer holds it, or the read keeps failing.
    for outcomes in ((bad, None), (bad, bad, bad)):
        with pytest.raises(RuntimeError, match="checksum"):
            poll._fetch_with_retry(fetch_from(*outcomes), None)


def test_lost_sweep_error_survives_the_next_good_poll(monkeypatch):
    import scripts.curve_tracer_demo_source as demo_source
    from scripts.curve_tracer import poll

    monkeypatch.setattr(poll, "_BULK_RETRY_DELAY_S", 0.0)
    shutdown = threading.Event()
    replies = [RuntimeError("bad bulk-frame magic"), None, None]

    class Source(demo_source.DemoSweepSource):
        def request_sweep(self):
            reply = replies.pop(0)
            if not replies:
                shutdown.set()
            if isinstance(reply, Exception):
                raise reply
            return reply

    monkeypatch.setattr(demo_source, "DemoSweepSource", Source)
    cache = _SweepCache()
    poll._poll_loop(cache, queue.Queue(), 0, 0, 1, 0.0, demo=True, shutdown_event=shutdown)
    assert cache.snapshot().link == "demo"
    assert "bad bulk-frame magic" in cache.snapshot().command_error


@pytest.mark.parametrize(
    ("host", "demo", "expected"),
    [
        (None, True, "127.0.0.1"),
        (None, False, "0.0.0.0"),
        ("0.0.0.0", True, "0.0.0.0"),
        ("10.0.0.1", False, "10.0.0.1"),
    ],
)
def test_listen_host(host, demo, expected):
    assert server_module._listen_host(host, demo) == expected


def test_a_sweep_id_from_before_a_restart_is_refused(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    stale = _SweepCache().boot_id + 1
    r = client.post("/api/save-curve", json={"label": "x", "sweep_id": stale})
    assert r.status_code == 409


def test_a_lone_surrogate_is_refused_and_nothing_is_saved(client):
    client.cache.set([(21.3, 0.006), (18.0, 0.195)], "ok")
    c = TestClient(client.app, raise_server_exceptions=False)
    r = c.post(
        "/api/save-curve",
        content=b'{"label":"x","notes":"a\\ud800"}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 422
    assert client.get("/api/curves").json() == []


def test_a_too_long_step_value_is_refused(client):
    body = {"template_id": list_templates()[0].template_id, "title": "t"}
    session = client.post("/api/sessions", json=body).json()
    step = {"id": session["steps"][0]["id"], "value": "x" * (_SESSION_NOTES_MAX_LEN + 1)}
    r = client.patch(f"/api/sessions/{session['id']}", json={"steps": [step]})
    assert r.status_code == 400
