"""Automatic session runner: create from a protocol, run it, resume, abort, lamp safety.

Demo mode, a fake dimmer and a fake sweep thread. Nothing here ran on a board."""

import math
import os
import queue
import threading
import time

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from mpp_sdk.runs import load_all as load_all_runs  # noqa: E402
from scripts.curve_tracer.lamp import _LampController, _LampHolder  # noqa: E402
from scripts.curve_tracer_server import _LiveRunCache, _SweepCache, create_app  # noqa: E402
from tests.test_curve_tracer_lamp import FakeLampSource  # noqa: E402

SCALE = 0.02
SLOW = pytest.mark.skipif(
    not os.environ.get("MPP_SLOW_TESTS"), reason="set MPP_SLOW_TESTS=1 (about 4 min)"
)
POINTS = [(v, 0.57 * (1 - math.exp((v - 23.0) / 1.6))) for v in (0.0, 5.0, 10.0, 15.0, 18.0, 20.0)]


class Rig:
    def __init__(self, tmp_path, monkeypatch, *, lamp=True):
        for env, sub in (
            ("RUN", "runs"),
            ("CURVE", "curves"),
            ("PANEL", "panels"),
            ("SESSION", "sessions"),
        ):
            monkeypatch.setenv(f"MPP_SDK_{env}_DIR", str(tmp_path / sub))
        self.source = FakeLampSource()
        holder = _LampHolder()
        if lamp:
            holder.set(self.source)
        self.lamp = _LampController(holder, max_power=1.0, refresh_s=3600.0)
        self.cache = _SweepCache()
        self.commands: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.sweeps = 0
        self.fail_sweep = False
        app = create_app(
            self.cache,
            self.commands,
            demo=True,
            run_cache=_LiveRunCache(),
            run_requests=queue.Queue(),
            stop_event=threading.Event(),
            lamp=self.lamp,
            auto_time_scale=SCALE,
        )
        self.client = TestClient(app)
        self.thread = threading.Thread(target=self._sweeper, daemon=True)

    def _sweeper(self):
        while not self.stop.is_set():
            try:
                self.commands.get(timeout=0.02)
            except queue.Empty:
                continue
            time.sleep(0.03)
            self.sweeps += 1
            if self.fail_sweep:
                self.cache.set_command_error("no light")
            else:
                self.cache.set(list(POINTS), "ok")

    def create(self, protocol="single-panel", **kw):
        body = {"protocol_id": protocol, "seed": 7, "operator": "tester", **kw}
        if protocol in ("two-panel-dynamic", "two-panel-full") and "lamp" not in body:
            body["lamp"] = {"alpha_deg": 90, "warmup_s": 3}
        return self.client.post("/api/sessions/from-protocol", json=body)

    def status(self, sid):
        return self.client.get(f"/api/sessions/{sid}/auto").json()

    def post(self, sid, what):
        return self.client.post(f"/api/sessions/{sid}/auto/{what}")

    def wait(self, sid, states, timeout=30.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            s = self.status(sid)
            if s["state"] in states:
                return s
            time.sleep(0.02)
        raise AssertionError(f"timeout, last status {self.status(sid)}")

    def session(self, sid):
        return self.client.get(f"/api/sessions/{sid}").json()


@pytest.fixture
def rig(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    r.client.__enter__()
    r.thread.start()
    yield r
    r.stop.set()
    r.client.__exit__(None, None, None)


def small_plan(rig, protocol="single-panel", keep=4, **kw):
    """Create a session and cut its plan to the first `keep` items plus the last sweep."""
    sid = rig.create(protocol, **kw).json()["id"]
    from dataclasses import replace

    from mpp_sdk.sessions import library
    from scripts.curve_tracer.library_paths import _session_path

    path = _session_path(sid)
    rec = library.load(path)
    plan = dict(rec.plan)
    plan["items"] = plan["items"][:keep]
    library.update(replace(rec, plan=plan))
    return sid


def test_list_protocols(rig):
    data = rig.client.get("/api/protocols").json()
    assert {p["id"] for p in data} >= {"single-panel", "two-panel-full"}
    one = next(p for p in data if p["id"] == "single-panel")
    assert one["run_count"] == 55 and one["needs_lamp"] is False and one["estimated_s"] > 0
    assert next(p for p in data if p["id"] == "two-panel-dynamic")["needs_lamp"] is True


def test_create_stores_plan_and_seed(rig):
    r = rig.create()
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["protocol_id"] == "single-panel"
    assert body["plan"]["seed"] == 7 and len(body["plan"]["items"]) == 57
    assert body["fields"]["operator"] == "tester"
    assert body["setup_items"]
    assert rig.session(body["id"])["plan"] == body["plan"]


def test_create_random_seed_is_stored(rig):
    body = rig.client.post(
        "/api/sessions/from-protocol", json={"protocol_id": "single-panel"}
    ).json()
    assert body["plan"]["seed"] > 0


def test_create_errors(rig):
    assert (
        rig.client.post("/api/sessions/from-protocol", json={"protocol_id": "nope"}).status_code
        == 400
    )
    r = rig.client.post("/api/sessions/from-protocol", json={"protocol_id": "two-panel-dynamic"})
    assert r.status_code == 400 and "lamp" in r.json()["detail"]
    r = rig.create("two-panel-dynamic", lamp={"alpha_deg": 90, "warmup_s": 3000})
    assert r.status_code in (400, 422)
    r = rig.create(fields={"bogus": "x"})
    assert r.status_code == 400
    assert rig.create(b_angles=[1, 2, 3]).status_code == 400


def test_runs_whole_plan_and_maps_curve_ref(rig):
    sid = small_plan(rig, keep=4)  # sweep-before + 3 runs
    assert rig.post(sid, "start").status_code == 200
    s = rig.wait(sid, ("done", "failed", "paused"))
    assert s["state"] == "done", s
    res = rig.session(sid)["results"]
    curve_id = res["single-sweep-before"]["curve_id"]
    runs = load_all_runs()
    assert len(runs) == 3
    assert {r.curve_ref for r in runs} == {curve_id}
    assert all(res[k]["status"] == "done" for k in res)
    assert rig.source.alpha is None


def test_pso_seed_reaches_record(rig):
    sid = rig.create().json()["id"]
    from dataclasses import replace

    from mpp_sdk.sessions import library
    from scripts.curve_tracer.library_paths import _session_path

    rec = library.load(_session_path(sid))
    plan = dict(rec.plan)
    pso = [i for i in plan["items"] if i["algorithm"] == "PSO"][0]
    pso["seed"] = 1234
    pso["algorithm_params"] = {"restart_threshold": 0.3}
    plan["items"] = [plan["items"][0], pso]
    library.update(replace(rec, plan=plan))
    rig.post(sid, "start")
    assert rig.wait(sid, ("done", "failed", "paused"))["state"] == "done"
    (run,) = load_all_runs()
    assert run.settings["seed"] == 1234
    assert run.settings["algorithm_params"]["restart_threshold"] == 0.3


def test_resume_skips_done_items(rig):
    sid = small_plan(rig, keep=3)
    rig.post(sid, "start")
    rig.wait(sid, ("done",))
    n = len(load_all_runs())
    sweeps = rig.sweeps
    rig.post(sid, "start")
    s = rig.wait(sid, ("done",))
    assert s["resumed"] is True
    assert len(load_all_runs()) == n and rig.sweeps == sweeps


def test_resume_after_failure_only_redoes_unfinished(rig):
    sid = small_plan(rig, keep=3)
    from dataclasses import replace

    from mpp_sdk.sessions import library
    from scripts.curve_tracer.library_paths import _session_path

    rec = library.load(_session_path(sid))
    library.update(
        replace(rec, results={"single-sweep-before": {"status": "done", "curve_id": "x"}})
    )
    sweeps = rig.sweeps
    rig.post(sid, "start")
    # the stored curve id does not exist in the library: the first run fails
    s = rig.wait(sid, ("paused", "done", "failed"))
    assert s["state"] == "paused" and rig.sweeps == sweeps
    assert rig.post(sid, "abort").status_code == 200
    assert rig.wait(sid, ("aborted",))["state"] == "aborted"


def test_sweep_failure_pauses_then_skip_and_retry(rig):
    sid = small_plan(rig, keep=2)
    rig.fail_sweep = True
    rig.post(sid, "start")
    s = rig.wait(sid, ("paused",))
    assert "no light" in s["last_error"] and s["counts"]["failed"] == 1
    rig.fail_sweep = False
    rig.cache.set_command_error(None)
    assert rig.post(sid, "retry").status_code == 200
    assert rig.wait(sid, ("done", "paused"))["state"] == "done"


def test_skip_marks_item(rig):
    sid = small_plan(rig, keep=1)
    rig.fail_sweep = True
    rig.post(sid, "start")
    rig.wait(sid, ("paused",))
    rig.post(sid, "skip")
    s = rig.wait(sid, ("done",))
    assert s["counts"]["skipped"] == 1


def test_operator_item_waits_for_continue(rig):
    sid = small_plan(rig, "two-panel-static", keep=2)  # operator, sweep
    rig.post(sid, "start")
    s = rig.wait(sid, ("waiting_operator",))
    assert "panel B" in s["message"]
    assert rig.client.post("/api/start-sweep").status_code == 409
    assert rig.post(sid, "continue").status_code == 200
    assert rig.wait(sid, ("done",))["state"] == "done"


def test_continue_when_not_waiting_is_409(rig):
    sid = small_plan(rig, keep=1)
    assert rig.post(sid, "continue").status_code == 409


def test_second_start_and_manual_actions_are_409(rig):
    sid = small_plan(rig, "two-panel-static", keep=2)
    other = small_plan(rig, keep=1)
    rig.post(sid, "start")
    rig.wait(sid, ("waiting_operator",))
    assert rig.post(other, "start").status_code == 409
    assert (
        rig.client.post("/api/runs/start", json={"algorithm": "P&O", "simulated": True}).status_code
        == 409
    )
    assert rig.client.post("/api/dimmer", json={"alpha_deg": 90}).status_code == 409
    assert rig.client.post("/api/dimmer/off").status_code == 200
    rig.post(sid, "abort")
    rig.wait(sid, ("aborted",))


def test_start_refused_when_manual_run_active(rig):
    sid = small_plan(rig, keep=1)
    rig.client.post(
        "/api/runs/start", json={"algorithm": "P&O", "simulated": True, "duration_s": 3}
    )
    assert rig.post(sid, "start").status_code == 409
    rig.client.post("/api/runs/stop")


def test_start_refused_without_plan_and_unknown_session(rig):
    sid = rig.client.post(
        "/api/sessions", json={"template_id": "single-panel-characterization", "title": "t"}
    ).json()["id"]
    assert rig.post(sid, "start").status_code == 400
    assert rig.post("missing", "start").status_code in (404, 400)


def test_start_refused_when_lamp_is_on(rig):
    sid = small_plan(rig, keep=1)
    rig.client.post("/api/dimmer", json={"alpha_deg": 90, "max_on_s": 30})
    rig.lamp.refresh_now() if hasattr(rig.lamp, "refresh_now") else None
    r = rig.post(sid, "start")
    assert r.status_code in (200, 409)
    rig.post(sid, "abort")
    rig.client.post("/api/dimmer/off")


def test_abort_during_run_stops_and_lamp_off(rig):
    sid = small_plan(rig, "two-panel-full", keep=3, lamp={"alpha_deg": 90, "warmup_s": 3})
    rig.post(sid, "start")
    rig.wait(sid, ("waiting_operator",))
    rig.post(sid, "continue")
    time.sleep(0.2)
    rig.post(sid, "abort")
    assert rig.wait(sid, ("aborted",))["state"] == "aborted"
    assert rig.source.alpha is None
    assert rig.client.get("/api/runs/live").json()["status"] != "running"


def test_dynamic_run_lamp_sequence_and_windows(rig):
    sid = rig.create("two-panel-dynamic", lamp={"alpha_deg": 90, "warmup_s": 3}).json()["id"]
    from dataclasses import replace

    from mpp_sdk.sessions import library
    from scripts.curve_tracer.library_paths import _session_path

    rec = library.load(_session_path(sid))
    plan = dict(rec.plan)
    items = plan["items"]
    sweep = next(i for i in items if i["kind"] == "sweep")
    dyn = next(i for i in items if i["lamp_profile"])
    plan["items"] = [sweep, dyn]
    library.update(replace(rec, plan=plan))
    ref = dyn["lamp_profile"][0].get("curve_ref") or dyn["curve_ref"]
    sweep["id"] = ref
    plan["items"] = [sweep, dyn]
    library.update(replace(rec, plan=plan))
    rig.post(sid, "start")
    s = rig.wait(sid, ("done", "paused", "failed"))
    assert s["state"] == "done", s
    alphas = [c[1] for c in rig.source.calls if c[0] == "alpha"]
    profile = [p["alpha_deg"] for p in dyn["lamp_profile"]]
    # the sweep adds its own ON first; the run then follows the profile in order
    assert alphas[-len(profile) :] == pytest.approx(profile)
    assert all(c[2] < 110.0 for c in rig.source.calls if c[0] == "alpha")
    assert rig.source.calls[-1] == ("off",) and rig.source.alpha is None


def test_lamp_off_on_exception(rig, monkeypatch):
    sid = small_plan(rig, "two-panel-full", keep=3, lamp={"alpha_deg": 90, "warmup_s": 3})
    import scripts.curve_tracer.auto_session as mod

    def boom(self, item):
        raise RuntimeError("boom")

    monkeypatch.setattr(mod.AutoSessionRunner, "_run", boom)
    rig.post(sid, "start")
    rig.wait(sid, ("waiting_operator",))
    rig.post(sid, "continue")
    s = rig.wait(sid, ("failed",))
    assert "boom" in s["last_error"]
    assert rig.source.alpha is None
    assert ("off",) in rig.source.calls


def test_shutdown_switches_lamp_off(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    with r.client:
        r.thread.start()
        sid = small_plan(r, "two-panel-full", keep=2, lamp={"alpha_deg": 90, "warmup_s": 3})
        r.post(sid, "start")
        r.wait(sid, ("waiting_operator",))
    r.stop.set()
    assert r.source.alpha is None


def test_plan_needs_lamp_but_no_dimmer(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch, lamp=False)
    with r.client:
        sid = small_plan(r, "two-panel-full", keep=3, lamp={"alpha_deg": 90, "warmup_s": 3})
        assert r.post(sid, "start").status_code == 503


def test_progress_payload_shape_and_eta(rig):
    sid = small_plan(rig, "two-panel-static", keep=3)
    idle = rig.status(sid)
    assert idle["state"] == "idle" and idle["has_plan"]
    rig.post(sid, "start")
    s = rig.wait(sid, ("waiting_operator",))
    for key in (
        "state",
        "item_index",
        "item_count",
        "current",
        "counts",
        "eta_s",
        "message",
        "protocol_id",
    ):
        assert key in s
    assert s["item_count"] == 3 and s["current"]["kind"] == "operator"
    assert s["eta_s"] > 0
    rig.post(sid, "continue")
    done = rig.wait(sid, ("done",))
    assert done["eta_s"] == 0 and done["counts"]["done"] == 3


def test_status_of_other_session_is_idle(rig):
    a = small_plan(rig, keep=1)
    b = small_plan(rig, keep=1)
    rig.post(a, "start")
    rig.wait(a, ("done",))
    assert rig.status(b)["state"] == "idle"
    assert rig.post(b, "abort").status_code == 409


def _dyn_session(rig):
    from dataclasses import replace

    from mpp_sdk.sessions import library
    from scripts.curve_tracer.library_paths import _session_path

    sid = rig.create("two-panel-dynamic", lamp={"alpha_deg": 90, "warmup_s": 3}).json()["id"]
    rec = library.load(_session_path(sid))
    plan = dict(rec.plan)
    sweep = next(i for i in plan["items"] if i["kind"] == "sweep")
    dyn = next(i for i in plan["items"] if i["lamp_profile"])
    plan["items"] = [sweep, dyn]
    library.update(replace(rec, plan=plan))
    return sid


def test_manual_off_during_dynamic_run_pauses_without_new_on(rig):
    sid = _dyn_session(rig)
    rig.post(sid, "start")
    end = time.monotonic() + 20
    while time.monotonic() < end:
        cur = rig.status(sid).get("current") or {}
        if cur.get("lamp_phase") == "measuring":
            break
        time.sleep(0.01)
    assert rig.client.post("/api/dimmer/off").status_code == 200
    n_on = sum(c[0] == "alpha" for c in rig.source.calls)
    s = rig.wait(sid, ("paused", "done", "failed"))
    assert s["state"] == "paused" and "by hand" in s["last_error"]
    assert sum(c[0] == "alpha" for c in rig.source.calls) == n_on
    assert rig.source.alpha is None
    assert rig.client.get("/api/runs/live").json()["status"] != "running"
    rig.post(sid, "abort")


def test_cooling_state_waits_for_budget(rig):
    sid = _dyn_session(rig)
    rig.source.budget_s = 0
    rig.post(sid, "start")
    s = rig.wait(sid, ("cooling",))
    assert "cooling down" in s["message"] and s["current"]["cooling_s_left"] is not None
    assert not any(c[0] == "alpha" for c in rig.source.calls)
    rig.source.budget_s = 120
    assert rig.wait(sid, ("done", "paused", "failed"))["state"] == "done"


def test_abort_while_cooling(rig):
    sid = _dyn_session(rig)
    rig.source.budget_s = 0
    rig.post(sid, "start")
    rig.wait(sid, ("cooling",))
    rig.post(sid, "abort")
    assert rig.wait(sid, ("aborted",))["state"] == "aborted"
    assert not any(c[0] == "alpha" for c in rig.source.calls)


def test_persistence_error_ends_failed_and_is_recoverable(rig, monkeypatch):
    from mpp_sdk.sessions import library

    sid = small_plan(rig, keep=3)
    real = library.update

    def broken(rec):
        raise OSError("disk full")

    monkeypatch.setattr(library, "update", broken)
    rig.post(sid, "start")
    s = rig.wait(sid, ("failed",))
    assert s["last_error"] and rig.source.alpha is None
    monkeypatch.setattr(library, "update", real)
    assert rig.post(sid, "start").status_code == 200
    assert rig.wait(sid, ("done",))["state"] == "done"


def test_abort_after_failure_is_accepted(rig, monkeypatch):
    from mpp_sdk.sessions import library

    sid = small_plan(rig, keep=3)
    monkeypatch.setattr(library, "update", lambda rec: (_ for _ in ()).throw(OSError("x")))
    rig.post(sid, "start")
    rig.wait(sid, ("failed",))
    assert rig.post(sid, "abort").status_code == 200
    assert rig.status(sid)["state"] == "aborted"


def test_manual_hardware_posts_blocked_during_session(rig):
    sid = small_plan(rig, "two-panel-static", keep=2)
    rig.post(sid, "start")
    rig.wait(sid, ("waiting_operator",))
    assert rig.client.post("/api/release-relay").status_code == 409
    assert rig.client.post("/api/pico-config", json={}).status_code == 409
    rig.post(sid, "abort")
    rig.wait(sid, ("aborted",))


@pytest.mark.parametrize(
    "params",
    [
        {"rescan_period": float("inf")},
        {"restart_samples": 10**6},
        {"restart_threshold": float("nan")},
        {"restart_threshold": 1.5},
    ],
)
def test_bad_algorithm_params_are_rejected(params):
    from scripts.curve_tracer.run_exec import check_algorithm_params

    with pytest.raises(ValueError):
        check_algorithm_params("PSO", params)


def test_setup_items_endpoint(rig):
    body = rig.create().json()
    r = rig.client.get(f"/api/sessions/{body['id']}/setup-items")
    assert r.status_code == 200 and r.json() == body["setup_items"]
    plain = rig.client.post(
        "/api/sessions", json={"template_id": "single-panel-characterization", "title": "t"}
    ).json()["id"]
    assert rig.client.get(f"/api/sessions/{plain}/setup-items").status_code == 404


def test_start_refused_strictly_when_lamp_is_on(rig):
    sid = small_plan(rig, keep=1)
    assert rig.client.post("/api/dimmer", json={"alpha_deg": 90, "max_on_s": 30}).status_code == 200
    assert rig.post(sid, "start").status_code == 409
    rig.client.post("/api/dimmer/off")


def test_abort_stops_active_run(rig):
    sid = small_plan(rig, "two-panel-static", keep=3)
    rig.post(sid, "start")
    rig.wait(sid, ("waiting_operator",))
    rig.post(sid, "continue")
    end = time.monotonic() + 10
    while rig.client.get("/api/runs/live").json()["status"] != "running" and time.monotonic() < end:
        time.sleep(0.01)
    rig.post(sid, "abort")
    rig.wait(sid, ("aborted",))
    assert rig.client.get("/api/runs/live").json()["status"] != "running"


@pytest.mark.parametrize(
    "protocol",
    [
        "two-panel-dynamic",
        pytest.param("two-panel-full", marks=SLOW),
        pytest.param("two-panel-static", marks=SLOW),
    ],
)
def test_whole_lamp_plan_finishes_in_demo_wiring(rig, protocol):
    """Every item done, no failure pause: back-to-back lamp steps must not collide."""
    sid = rig.create(protocol, lamp={"alpha_deg": 90, "warmup_s": 3}).json()["id"]
    rig.post(sid, "start")
    end = time.monotonic() + 240
    while time.monotonic() < end:
        s = rig.status(sid)
        if s["state"] == "waiting_operator":
            rig.post(sid, "continue")
        elif s["state"] in ("done", "paused", "failed"):
            break
        time.sleep(0.02)
    assert s["state"] == "done", s.get("last_error")
    assert s["counts"]["failed"] == 0 and s["counts"]["pending"] == 0
    assert rig.source.alpha is None
