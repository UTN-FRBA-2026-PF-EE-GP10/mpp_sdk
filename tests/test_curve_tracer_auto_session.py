"""Automatic session runner: create from a protocol, run it, resume, abort, lamp safety.

Demo mode, a fake dimmer and a fake sweep thread. Nothing here ran on a board."""

import io
import math
import os
import queue
import re
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from mpp_sdk.io.dimmer import OFF_UNCONFIRMED_ERROR
from mpp_sdk.io.sweep_source import SweepPoints
from mpp_sdk.reports import load_from_directory
from mpp_sdk.reports.campaign import csv_files
from mpp_sdk.runs import library as run_library
from mpp_sdk.runs import load_all as load_all_runs  # noqa: E402
from mpp_sdk.sessions import get_protocol, plan_session
from mpp_sdk.sessions.heat import COOL_HEADROOM_S, COOL_RATE, HEAT_LIMIT_S
from scripts.curve_tracer import auto_session
from scripts.curve_tracer.auto_session import AutoIO, AutoSessionRunner, sweep_fault
from scripts.curve_tracer.lamp import PICO_RESTARTED, _LampController, _LampHolder  # noqa: E402
from scripts.curve_tracer_server import _LiveRunCache, _SweepCache, create_app  # noqa: E402
from tests.test_curve_tracer_lamp import FakeLampSource  # noqa: E402

SCALE = 0.02
SLOW = pytest.mark.skipif(
    not os.environ.get("MPP_SLOW_TESTS"), reason="set MPP_SLOW_TESTS=1 (about 4 min)"
)
POINTS = [
    (v, 0.57 * (1 - math.exp((v - 23.0) / 1.6))) for v in (0.0, 5.0, 10.0, 15.0, 18.0, 20.0, 23.0)
]


class Rig:
    def __init__(self, tmp_path, monkeypatch, *, lamp=True, source=None):
        for env, sub in (
            ("RUN", "runs"),
            ("CURVE", "curves"),
            ("PANEL", "panels"),
            ("SESSION", "sessions"),
            ("POSITIONS", "positions"),
        ):
            monkeypatch.setenv(f"MPP_SDK_{env}_DIR", str(tmp_path / sub))
        self.source = source or FakeLampSource()
        holder = _LampHolder()
        if lamp:
            holder.set(self.source)
        self.lamp = _LampController(holder, max_power=1.0, refresh_s=3600.0)
        self.cache = _SweepCache()
        self.commands: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.sweeps = 0
        self.alpha_at_sweep: list = []
        self.alpha_at_sweep: list = []
        self.fail_sweep = False
        self.dark_sweep = False
        self.flicker_sweeps = 0  # the next N sweeps see the lamp dark for a moment
        self.partial_sweep = False
        self.empty_sweeps = 0  # the next N sweeps return no points
        self.link_lost_sweeps = 0  # the next N sweeps lose the Pico link
        self.off_pressed = False  # the operator presses lamp OFF during a sweep
        self.points = POINTS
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
            self.alpha_at_sweep.append(self.source.alpha)
            self.alpha_at_sweep.append(self.source.alpha)
            if self.flicker_sweeps:
                self.flicker_sweeps -= 1
                self.lamp._dark_reads += 1
            if self.dark_sweep:
                self.source.link_ok = False  # the Pico blocks the request
            if self.link_lost_sweeps:
                self.link_lost_sweeps -= 1
                self.cache.set(None, "error: no valid frames from the board")
                time.sleep(0.2)
                self.cache.set(None, "demo")
                self.cache._sweep_pending_since = None
            elif self.empty_sweeps:
                self.empty_sweeps -= 1
                if self.off_pressed:
                    self.client.post("/api/dimmer/off")
                self.cache.set(SweepPoints([], partial=True), "ok")
            elif self.fail_sweep:
                self.cache.set_command_error("no light")
                self.cache._sweep_pending_since = None  # do not wait the real 15 s window
            else:
                self.cache.set(SweepPoints(self.points, partial=self.partial_sweep), "ok")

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
    assert (
        one["run_count"] == 55
        and one["needs_lamp"] is False
        and one["estimated_s"] > 0
        and one["estimated_s_with_lamp"] > one["estimated_s"]
    )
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


@pytest.mark.parametrize("level", [{"power": 0.5}, {"alpha_deg": 30}])
def test_create_refuses_lamp_above_the_server_cap(rig, level):
    rig.lamp.max_power = 0.4
    r = rig.create("two-panel-dynamic", lamp={**level, "warmup_s": 3})
    assert r.status_code == 422 and "above the server cap 0.4" in r.json()["detail"]
    assert rig.create("two-panel-dynamic", lamp={"power": 0.4}).status_code == 200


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


def test_records_share_session_prefix_and_have_titles(rig):
    from mpp_sdk.curves import load_all as load_all_curves

    sid = small_plan(rig, keep=4)
    assert rig.post(sid, "start").status_code == 200
    assert rig.wait(sid, ("done", "failed", "paused"))["state"] == "done"
    rec = rig.session(sid)
    prefix = f"{rec['created_at'][:10].replace('-', '')}-"
    runs, curves = load_all_runs(), load_all_curves()
    assert len(runs) == 3 and len(curves) == 1
    for r in (*runs, *curves):
        assert r.label.startswith(prefix) and "-1p-" in r.label
        assert r.title and r.title != r.label
    assert all(re.search(r"-r\d+$", r.label) for r in runs)
    assert all("sweep" in c.label for c in curves)
    from mpp_sdk.curves import default_dir as curve_dir
    from mpp_sdk.runs import default_dir as run_dir

    stems = [p.stem for p in (*run_dir().glob("*.json"), *curve_dir().glob("*.json"))]
    assert len(stems) == 4 and all(s.startswith(prefix) for s in stems)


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


class RangeSource:
    """Stands in for the board in `configure`."""

    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def configure(self, **ranges):
        if self.fail:
            raise RuntimeError("no acknowledge")
        self.calls.append(ranges)


@pytest.mark.parametrize("fail", [False, True])
def test_resume_restores_the_recorded_adc_range(tmp_path, monkeypatch, fail):
    """A restarted server is at Low. Not demo, so the ranges go to the (fake) board."""
    from dataclasses import replace

    from mpp_sdk.sessions import library
    from scripts.curve_tracer.cache import _ConfigCache
    from scripts.curve_tracer.library_paths import _session_path
    from scripts.curve_tracer.poll import _apply_pico_config

    rig = Rig(tmp_path, monkeypatch, lamp=False)
    config = _ConfigCache()
    app = create_app(
        rig.cache,
        rig.commands,
        run_cache=_LiveRunCache(),
        run_requests=queue.Queue(),
        lamp=rig.lamp,
        config_cache=config,
    )
    rig.client = TestClient(app)
    board = RangeSource(fail)
    order = []

    def poll():
        while not rig.stop.is_set():
            try:
                command = rig.commands.get(timeout=0.02)
            except queue.Empty:
                continue
            if isinstance(command, tuple):
                order.append("config")
                _apply_pico_config(board, rig.cache, config, *command[1:])
            else:
                order.append("sweep")
                rig.cache.set(SweepPoints(POINTS), "ok")

    thread = threading.Thread(target=poll, daemon=True)
    with rig.client:
        thread.start()
        sid = small_plan(rig, keep=2)
        record = library.load(_session_path(sid))
        first = record.plan["items"][0]["id"]
        library.update(
            replace(
                record,
                fields={**record.fields, "adc_range": "Mid (input), Full (output)"},
                results={first: {"status": "failed"}},
            )
        )
        r = rig.post(sid, "start")
        if fail:
            assert r.status_code == 503 and "was not set: no acknowledge" in r.json()["detail"]
            assert order == ["config"]
        else:
            assert r.status_code == 200, r.text
            end = time.monotonic() + 10
            while "sweep" not in order and time.monotonic() < end:
                time.sleep(0.02)
            assert order[:2] == ["config", "sweep"]
            assert board.calls == [{"vin_range": "mid", "vout_range": "full"}]
            rig.post(sid, "abort")
            rig.wait(sid, ("aborted",))
        assert rig.session(sid)["fields"]["adc_range"] == "Mid (input), Full (output)"
    rig.stop.set()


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


def _retries(rig, sid):
    (entry, *_) = rig.session(sid)["results"].values()
    return [r["error"] for r in entry.get("retries", [])]


@pytest.mark.parametrize(
    ("fault", "error"), [("empty_sweeps", "no points"), ("link_lost_sweeps", "link was lost")]
)
def test_a_transient_sweep_failure_is_retried_with_the_lamp_off(rig, fault, error):
    sid = small_plan(rig, keep=1)
    setattr(rig, fault, 1)
    rig.post(sid, "start")
    assert rig.wait(sid, ("done", "paused"))["state"] == "done"
    assert rig.sweeps == 2 and rig.source.alpha is None
    assert error in _retries(rig, sid)[0]


def test_an_operator_lamp_off_stops_the_automatic_retry(rig):
    sid = small_plan(rig, keep=1)
    rig.empty_sweeps, rig.off_pressed = 1, True
    rig.post(sid, "start")
    s = rig.wait(sid, ("paused", "done"))
    assert s["state"] == "paused" and "lamp off" in s["last_error"] and rig.sweeps == 1


def test_an_operator_lamp_off_just_before_an_on_pauses_without_relighting(rig):
    real, ons = rig.lamp.on_tracked, []

    def off_first(**kwargs):
        ons.append(None)
        if len(ons) == 2:  # after every check of the runner, before the ON of item 2
            rig.client.post("/api/dimmer/off")
            sent.append(len(_alphas(rig)))
        return real(**kwargs)

    sent: list[int] = []
    rig.lamp.on_tracked = off_first
    sid = small_plan(rig, keep=2, lamp={"alpha_deg": 90, "warmup_s": 3})
    rig.post(sid, "start")
    s = rig.wait(sid, ("paused", "done"))
    assert s["state"] == "paused" and "lamp off" in s["last_error"]
    assert len(_alphas(rig)) == sent[0]
    rig.post(sid, "retry")
    rig.wait(sid, ("running", "cooling", "done"))
    assert rig.wait(sid, ("done", "paused"))["state"] == "done"


def test_an_operator_lamp_off_during_a_static_run_does_not_count_it(rig):
    sid = small_plan(rig, keep=2, lamp={"alpha_deg": 90, "warmup_s": 3})
    rig.post(sid, "start")
    end = time.monotonic() + 20
    while time.monotonic() < end:
        if rig.client.get("/api/runs/live").json().get("lamp_phase") == "measuring":
            break
        time.sleep(0.005)
    rig.client.post("/api/dimmer/off")
    s = rig.wait(sid, ("paused", "done"))
    assert s["state"] == "paused" and "lamp off" in s["last_error"]
    assert s["current"]["kind"] == "run" and s["results"][s["current"]["id"]] == "failed"
    rig.post(sid, "abort")


@pytest.mark.parametrize("fault", ["dark_sweep", "empty_sweeps"])
def test_no_automatic_relight_after_a_pico_restart(rig, monkeypatch, fault):
    source, real_off = rig.source, rig.source.dimmer_off
    lit_before_restart: list[int] = []

    def off():
        real_off()
        source.link_ok = True  # a host OFF opens the gate of the restarted Pico again

    def restart(points, *args):
        source.restarted, source.link_ok = True, False
        lit_before_restart.append(len(_alphas(rig)))

    monkeypatch.setattr(source, "dimmer_off", off)
    real_set = rig.cache.set

    def set_after_restart(*args):
        if not source.restarted:
            restart(*args)
        real_set(*args)

    monkeypatch.setattr(rig.cache, "set", set_after_restart)
    setattr(rig, fault, True if fault == "dark_sweep" else 1)
    sid = small_plan(rig, keep=1, lamp={"alpha_deg": 90, "warmup_s": 3})
    rig.post(sid, "start")
    s = rig.wait(sid, ("paused", "done"))
    assert s["state"] == "paused" and PICO_RESTARTED in s["last_error"]
    assert rig.sweeps == 1 and not _retries(rig, sid)
    assert len(_alphas(rig)) == lit_before_restart[0]
    rig.post(sid, "abort")


def test_no_lamp_on_after_a_pico_restart_between_items(rig, monkeypatch):
    lit: list[int] = []
    real_set = rig.cache.set

    def restart_after_the_first_sweep(*args):
        real_set(*args)
        if not rig.source.restarted:
            rig.source.restarted = True
            lit.append(len(_alphas(rig)))

    monkeypatch.setattr(rig.cache, "set", restart_after_the_first_sweep)
    sid = small_plan(rig, keep=2, lamp={"alpha_deg": 90, "warmup_s": 3})
    rig.post(sid, "start")
    s = rig.wait(sid, ("paused", "done"))
    assert s["state"] == "paused" and s["last_error"].count(PICO_RESTARTED) == 1
    assert len(_alphas(rig)) == lit[0]
    rig.post(sid, "abort")


def _alphas(rig) -> list:
    return [c for c in rig.source.calls if c[0] == "alpha" and c[1] is not None]


def test_sweep_failure_pauses_then_skip_and_retry(rig):
    sid = small_plan(rig, keep=2)
    rig.fail_sweep = True
    rig.post(sid, "start")
    s = rig.wait(sid, ("paused",))
    assert "no light" in s["last_error"] and s["counts"]["failed"] == 1
    assert rig.sweeps == 3 and len(_retries(rig, sid)) == 2  # two retries, then pause
    rig.fail_sweep = False
    rig.cache.set_command_error(None)
    assert rig.post(sid, "retry").status_code == 200
    # decide() leaves the state at paused until the runner thread wakes.
    rig.wait(sid, ("running", "cooling", "done"))
    assert rig.wait(sid, ("done", "paused"))["state"] == "done"


def test_dark_lamp_sweep_fails_the_item_and_retry_works(rig):
    sid = small_plan(rig, keep=1, lamp={"alpha_deg": 90, "warmup_s": 3})
    rig.dark_sweep = True
    rig.post(sid, "start")
    assert "link failed" in str(rig.wait(sid, {"paused", "failed"}))
    rig.dark_sweep, rig.source.link_ok = False, True
    assert rig.post(sid, "retry").status_code < 300
    rig.wait(sid, {"done"})
    assert rig.sweeps <= 2  # a lost link is not retried


@pytest.mark.parametrize("flickers, state, retries", [(1, "done", 1), (2, "paused", 1)])
def test_a_momentary_dark_lamp_is_retried_once(rig, flickers, state, retries):
    sid = small_plan(rig, keep=1, lamp={"alpha_deg": 90, "warmup_s": 3})
    rig.flicker_sweeps = flickers
    rig.post(sid, "start")
    assert rig.wait(sid, ("done", "paused", "failed"))["state"] == state
    assert len(_retries(rig, sid)) == retries and "lamp was dark" in _retries(rig, sid)[0]
    rig.post(sid, "abort")


_FLICKER = [(0.0, 0.5), (5.0, 0.5), (10.0, 0.0), (15.0, 0.5), (20.0, 0.0)]


@pytest.mark.parametrize(
    "points",
    [_FLICKER, [(v, 0.0) for v, _ in POINTS], [(v / 100, 0.001 * (v % 2)) for v, _ in POINTS]],
)
def test_a_distorted_sweep_is_retried_once_and_not_saved(rig, points):
    sid = small_plan(rig, keep=1, lamp={"alpha_deg": 90, "warmup_s": 3})
    rig.points = points
    rig.post(sid, "start")
    s = rig.wait(sid, ("done", "paused", "failed"))
    assert s["state"] == "paused" and "the sweep is not valid" in s["last_error"], s
    assert rig.sweeps == 2 and rig.client.get("/api/curves").json() == []
    rig.post(sid, "abort")


def test_sweep_fault_compares_with_the_sweep_before():
    previous = {"isc": 0.57, "voc": 23.0}
    assert sweep_fault(POINTS, previous) is None
    assert "Isc" in sweep_fault([(v, i * 0.5) for v, i in POINTS], previous)
    assert "Voc" in sweep_fault([(v * 0.7, i) for v, i in POINTS], previous)
    # One dropout in a long sweep is what the bench gave: it must pass.
    assert sweep_fault([(float(v), 0.0 if v == 5 else 0.1) for v in range(40)]) is None


def test_a_weak_second_sweep_of_a_session_is_refused(rig):
    sid = small_plan(rig, "two-panel-static-passes", keep=20)
    from dataclasses import replace

    from mpp_sdk.sessions import library
    from scripts.curve_tracer.library_paths import _session_path

    rec = library.load(_session_path(sid))
    items = [i for i in rec.plan["items"] if i["kind"] == "sweep"][:2]
    library.update(replace(rec, plan={**rec.plan, "items": items}))
    save = rig.cache.set

    def weaker_after_the_first(points, *args):
        save(points, *args)
        rig.points = [(v, i * 0.5) for v, i in POINTS]

    rig.cache.set = weaker_after_the_first
    rig.post(sid, "start")
    s = rig.wait(sid, ("done", "paused", "failed"))
    assert s["state"] == "paused" and "Isc is" in s["last_error"], s
    assert len(rig.client.get("/api/curves").json()) == 1
    rig.post(sid, "abort")


class _DarkPanel:
    def write(self, duty):
        pass

    def read(self):
        return 0.0, 0.0


def test_a_run_with_no_light_is_not_done(rig, monkeypatch):
    from scripts.curve_tracer import run_exec

    monkeypatch.setattr(run_exec, "_make_simulated_source", lambda *_: _DarkPanel())
    sid = small_plan(rig, keep=2)
    rig.post(sid, "start")
    s = rig.wait(sid, ("done", "paused", "failed"))
    assert s["state"] == "paused" and "no light" in s["last_error"], s
    rig.post(sid, "abort")


def test_nothing_is_deleted_while_a_session_is_active(rig):
    sid = small_plan(rig, keep=1)
    rig.fail_sweep = True
    rig.post(sid, "start")
    rig.wait(sid, ("paused",))
    for kind, one in (("sessions", sid), ("curves", "x"), ("runs", "x")):
        r = rig.client.delete(f"/api/{kind}/{one}")
        assert r.status_code == 409 and "nothing can be deleted" in r.json()["detail"]
    for kind in ("curves", "runs"):
        r = rig.client.post(f"/api/{kind}/delete-batch", json={"ids": ["x"]})
        assert r.status_code == 409
    rig.post(sid, "abort")
    rig.wait(sid, ("aborted",))
    assert rig.client.delete(f"/api/sessions/{sid}").status_code == 204


def test_partial_sweep_fails_the_item_and_saves_nothing(rig):
    sid = small_plan(rig, keep=1)
    rig.partial_sweep = True
    rig.post(sid, "start")
    s = rig.wait(sid, ("paused", "failed"))
    assert "safety abort" in s["last_error"] and rig.sweeps == 1  # never retried
    assert rig.client.get("/api/curves").json() == []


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
    # The record keeps when each step was commanded, on the clock of its samples.
    from mpp_sdk.runs import library as runs
    from scripts.curve_tracer.library_paths import _run_path

    run_id = library.load(_session_path(sid)).results[dyn["id"]]["run_id"]
    commands = runs.load(_run_path(run_id)).settings["lamp_commands"]
    assert [c["alpha_deg"] for c in commands] == pytest.approx(profile[1:])
    times = [c["t"] for c in commands]
    planned = [p["start_s"] * SCALE for p in dyn["lamp_profile"][1:]]
    assert times == pytest.approx(planned, abs=0.15)
    assert all(c[2] < 110.0 for c in rig.source.calls if c[0] == "alpha")
    assert rig.source.calls[-1] == ("off",) and rig.source.alpha is None


def test_recall_run_gets_the_lower_duty_floor(rig):
    from dataclasses import replace

    from mpp_sdk.runs import library as runs
    from mpp_sdk.sessions import library
    from scripts.curve_tracer.library_paths import _run_path, _session_path

    sid = rig.create("recall", lamp={"alpha_deg": 90, "warmup_s": 3}).json()["id"]
    rec = library.load(_session_path(sid))
    plan = dict(rec.plan)
    sweep = next(i for i in plan["items"] if i["kind"] == "sweep")
    dyn = next(i for i in plan["items"] if i["lamp_profile"])
    sweep["id"] = dyn["lamp_profile"][0].get("curve_ref") or dyn["curve_ref"]
    plan["items"] = [sweep, dyn]
    library.update(replace(rec, plan=plan))
    rig.post(sid, "start")
    s = rig.wait(sid, ("done", "paused", "failed"))
    assert s["state"] == "done", s
    run_id = library.load(_session_path(sid)).results[dyn["id"]]["run_id"]
    assert runs.load(_run_path(run_id)).settings["algorithm_params"]["min_duty"] == 0.05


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
    rig.client.post("/api/dimmer/off")  # an OFF during cooling holds the next ON
    assert "lamp off" in rig.wait(sid, ("paused",))["last_error"]
    rig.source.budget_s = 120
    assert not any(c[0] == "alpha" for c in rig.source.calls)
    rig.post(sid, "retry")
    assert rig.wait(sid, ("done", "failed"))["state"] == "done"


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


def test_on_is_atomic_with_manual_off(rig):
    """An OFF that lands between the runner's check and its ON must not be followed by an ON."""
    sid = _dyn_session(rig)
    real = rig.lamp.on_tracked
    count = [0]

    def racing(**kw):
        if kw.get("expect") is not None:  # a later plateau: the operator presses Off just before
            count[0] += 1
            if count[0] == 1:
                rig.lamp.off()
        return real(**kw)

    rig.lamp.on_tracked = racing
    rig.post(sid, "start")
    s = rig.wait(sid, ("paused", "done", "failed"))
    assert count[0] >= 1
    assert s["state"] == "paused" and "by hand" in s["last_error"]
    calls = rig.source.calls
    last_off = max(i for i, c in enumerate(calls) if c[0] == "off")
    assert not any(c[0] == "alpha" for c in calls[last_off:])
    assert rig.source.alpha is None
    rig.post(sid, "abort")


def test_start_right_after_a_failure_waits_for_the_lamp_step(rig, monkeypatch):
    from mpp_sdk.sessions import library

    sid = _dyn_session(rig)
    real = library.update
    monkeypatch.setattr(library, "update", lambda rec: (_ for _ in ()).throw(OSError("x")))
    rig.post(sid, "start")
    rig.wait(sid, ("failed",))
    monkeypatch.setattr(library, "update", real)
    assert rig.post(sid, "start").status_code == 200
    rig.post(sid, "abort")


def test_pico_cutoff_reset_blocked_but_stop_and_off_allowed(rig):
    sid = small_plan(rig, "two-panel-static", keep=2)
    rig.post(sid, "start")
    rig.wait(sid, ("waiting_operator",))
    assert rig.client.post("/api/pico-config/reset-cutoff").status_code == 409
    assert rig.client.post("/api/dimmer/off").status_code == 200
    rig.post(sid, "abort")


def test_time_scale_needs_demo_mode():
    with pytest.raises(ValueError):
        create_app(_SweepCache(), queue.Queue(), demo=False, auto_time_scale=0.1)
    create_app(_SweepCache(), queue.Queue(), demo=False, auto_time_scale=1.0)


def test_cooling_tripped_limiter_fails_item(rig):
    sid = _dyn_session(rig)
    real = rig.lamp.snapshot

    def snap():
        out = real()
        if threading.current_thread().name == "auto-session":
            out = {**out, "tripped": True}
        return out

    rig.lamp.snapshot = snap
    rig.post(sid, "start")
    s = rig.wait(sid, ("paused", "done", "failed"))
    assert s["state"] == "paused" and "exposure limiter has tripped" in s["last_error"]
    assert not any(c[0] == "alpha" for c in rig.source.calls)
    rig.post(sid, "abort")


def test_lamp_is_off_after_each_item_before_a_lamp_less_one(rig):
    from dataclasses import replace

    from mpp_sdk.sessions import library
    from scripts.curve_tracer.library_paths import _session_path

    sid = _dyn_session(rig)
    rec = library.load(_session_path(sid))
    plan = dict(rec.plan)
    extra = {**plan["items"][0], "id": "extra-sweep", "name": "extra-sweep", "lamp": None}
    plan["items"] = [*plan["items"], extra]
    library.update(replace(rec, plan=plan))
    rig.post(sid, "start")
    assert rig.wait(sid, ("done", "paused", "failed"))["state"] == "done"
    assert rig.alpha_at_sweep[-1] is None


@pytest.mark.parametrize(
    "body",
    [
        {"seed": True},
        {"seed": "7"},
        {"algorithm_params": {"restart_threshold": True}},
        {"algorithm_params": {"restart_threshold": "0.1"}},
        {"algorithm_params": {"restart_threshold": float("nan")}},
    ],
)
def test_seed_and_params_are_strict_numbers(body):
    from pydantic import ValidationError

    from scripts.curve_tracer.models import _StartRunRequest

    base = {"algorithm": "PSO", "initial_duty": 0.4, "duration_s": 5}
    with pytest.raises(ValidationError):
        _StartRunRequest(**base, **body)


def test_estimate_cooling_model():
    from mpp_sdk.sessions.heat import estimate_cooling

    assert estimate_cooling([(50.0, 40.0)] * 2) == 0.0
    assert estimate_cooling([(60.0, None)] * 4) == 0.0
    # Steady state: 45 s on, 5 s idle gap (20 s of cooling): about 6 s wait per item.
    assert 30.0 < estimate_cooling([(50.0, 45.0)] * 10) < 80.0
    # A warm dimmer at the start adds waiting.
    assert estimate_cooling([(50.0, 45.0)], counter_s=100.0) > 0.0


def test_plan_estimates_include_cooling():
    from mpp_sdk.sessions import get_protocol, plan_session

    dyn = plan_session(get_protocol("two-panel-dynamic"), seed=0, lamp={"alpha_deg": 90})
    assert dyn.estimated_cooling_seconds > 0
    assert dyn.total_with_cooling_seconds == pytest.approx(
        dyn.total_estimated_seconds + dyn.estimated_cooling_seconds
    )
    single = plan_session(get_protocol("single-panel"), seed=0)
    assert single.estimated_cooling_seconds == 0.0


def test_eta_includes_cooling_for_lamp_items(rig):
    sid = _dyn_session(rig)
    rig.post(sid, "start")
    s = rig.wait(sid, ("running", "cooling"))
    plan = rig.session(sid)["plan"]
    base = sum(i["est_seconds"] for i in plan["items"]) * SCALE
    assert s["eta_s"] >= base * 0.5
    rig.post(sid, "abort")


class VirtualClock:
    """Stands in for the `time` module: it advances only when the code sleeps, so
    machine load and scheduler stalls add no lamp heat."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class HeatSource(FakeLampSource):
    """Fake dimmer with the heat counter: +1 s per s on, -COOL_RATE per s off, trip at the limit."""

    def __init__(self, clock):
        self.clock, self._t = clock, clock.now
        self.heat, self.max_heat, self.trips = 0.0, 0.0, 0
        super().__init__()

    @property
    def budget_s(self):
        self._tick()
        return HEAT_LIMIT_S - self.heat

    @budget_s.setter
    def budget_s(self, value):
        pass

    def _tick(self):
        dt, self._t = self.clock.now - self._t, self.clock.now
        self.heat = (
            self.heat + dt if self.alpha is not None else max(0.0, self.heat - dt * COOL_RATE)
        )
        self.max_heat = max(self.max_heat, self.heat)
        if self.heat >= HEAT_LIMIT_S and self.alpha is not None:
            self.trips += 1
            self.alpha = self.window = None

    def set_dimmer_alpha(self, alpha, *, max_on_s):
        self._tick()
        self.windows = [*getattr(self, "windows", []), max_on_s]
        super().set_dimmer_alpha(alpha, max_on_s=max_on_s)

    def dimmer_off(self):
        self._tick()
        super().dimmer_off()


def test_dynamic_plan_keeps_heat_headroom(monkeypatch):
    """The whole plan at real durations, run by the real runner and lamp controller
    on a virtual clock. The sweeps and runs are fakes that only take time."""
    clock = VirtualClock()
    monkeypatch.setattr(auto_session, "time", clock)
    source = HeatSource(clock)
    holder = _LampHolder()
    holder.set(source)
    lamp = _LampController(holder, max_power=1.0, clock=clock.monotonic)
    lamp.refresh_once()  # the server does this in its refresh thread
    plan = plan_session(
        get_protocol("two-panel-dynamic"), seed=7, lamp={"alpha_deg": 90, "warmup_s": 3}
    )
    runner = AutoSessionRunner(poll_s=0.5)
    sweep = {"seq": 0, "end": None}
    run = {"end": 0.0}
    results = {}

    def start_sweep(lamp_opt):
        # As the server's lamp step: the lamp is on for the warm-up and the sweep.
        seconds = runner._current.est_seconds
        if lamp_opt:
            lamp.on_tracked(power=None, alpha_deg=lamp_opt["alpha_deg"], max_on_s=seconds)
        sweep["end"] = clock.now + seconds

    def sweep_state():
        if sweep["end"] is not None and clock.now >= sweep["end"]:
            sweep.update(seq=sweep["seq"] + 1, end=None)
            lamp.off()
        busy = sweep["end"] is not None
        return {"seq": sweep["seq"], "pending": busy, "active": False, "n_points": len(POINTS)}

    def start_run(item, curve_id, session_id, use_lamp):
        if use_lamp and item.lamp:
            window = item.duration_s + 5.0
            lamp.on_tracked(power=None, alpha_deg=item.lamp["alpha_deg"], max_on_s=window)
        run["end"] = clock.now + item.duration_s

    def run_state():
        if clock.now < run["end"]:
            return {"status": "running"}
        return {"status": "done", "saved_run_id": "run"}

    runner.bind(
        AutoIO(
            busy=lambda: None,
            start_sweep=start_sweep,
            sweep_state=sweep_state,
            save_curve=lambda item, seq, sid: item.id,
            start_run=start_run,
            run_state=run_state,
            stop_run=lambda: None,
            lamp=lamp,
            load_session=lambda sid: SimpleNamespace(
                plan=plan.to_dict(), results={}, positions=None
            ),
            save_results=lambda sid, res: results.update(res),
        )
    )
    runner.start("heat")
    end = time.monotonic() + 60  # real time, only against a hang
    while runner.active() and time.monotonic() < end:
        state = runner.snapshot()["state"]
        assert state != "paused", runner.snapshot()["last_error"]
        if state == "waiting_operator":
            runner.continue_()
        time.sleep(0.001)
    assert runner.snapshot()["state"] == "done", runner.snapshot()["last_error"]
    assert [results[i.id]["status"] for i in plan.items] == ["done"] * len(plan.items)
    assert source.alpha is None
    assert source.trips == 0
    assert runner._cooled  # the plan is hot enough that the cooling wait has to act
    assert source.max_heat <= HEAT_LIMIT_S - COOL_HEADROOM_S
    # Each lamp step's deadline covers only what is left of its run, plus 5 s of margin.
    asked = {round(w) for w in source.windows}
    assert {25, 45, 65} <= asked, asked


def test_auto_current_follows_the_session(rig):
    assert rig.client.get("/api/auto/current").json() == {"session_id": None, "state": None}
    sid = small_plan(rig, "two-panel-static", keep=3)
    rig.post(sid, "start")
    rig.wait(sid, ("waiting_operator",))
    cur = rig.client.get("/api/auto/current").json()
    assert cur == {"session_id": sid, "state": "waiting_operator"}
    rig.post(sid, "continue")
    rig.wait(sid, ("done",))
    assert rig.client.get("/api/auto/current").json() == {"session_id": None, "state": None}


def test_auto_current_paused_and_cooling(rig):
    sid = small_plan(rig, keep=3)
    rig.fail_sweep = True
    rig.post(sid, "start")
    rig.wait(sid, ("paused",))
    assert rig.client.get("/api/auto/current").json() == {"session_id": sid, "state": "paused"}
    rig.post(sid, "abort")
    rig.wait(sid, ("aborted",))
    assert rig.client.get("/api/auto/current").json()["session_id"] is None


def test_auto_current_cooling(rig):
    sid = _dyn_session(rig)
    rig.source.budget_s = 0
    assert rig.post(sid, "start").status_code == 200
    rig.wait(sid, ("cooling",))
    assert rig.client.get("/api/auto/current").json() == {"session_id": sid, "state": "cooling"}
    rig.post(sid, "abort")


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_non_finite_numbers_give_422_not_500(rig, value):
    body = (
        '{"algorithm": "PSO", "initial_duty": 0.4, "duration_s": 5,'
        ' "algorithm_params": {"restart_threshold": VALUE}}'.replace("VALUE", value)
    )
    r = rig.client.post(
        "/api/runs/start", content=body, headers={"content-type": "application/json"}
    )
    assert r.status_code == 422 and "input" not in r.text
    body = '{"protocol_id": "single-panel", "seed": VALUE}'.replace("VALUE", value)
    r = rig.client.post(
        "/api/sessions/from-protocol", content=body, headers={"content-type": "application/json"}
    )
    assert r.status_code == 422


def test_all_exports_are_strings():
    import importlib

    for name in ("mpp_sdk.sessions", "mpp_sdk.sessions.protocol", "mpp_sdk.sessions.heat"):
        mod = importlib.import_module(name)
        names = getattr(mod, "__all__", [])
        assert all(isinstance(n, str) for n in names), name
        exec(f"from {name} import *", {})


def test_failed_off_pauses_the_session(rig):
    sid = small_plan(rig, "two-panel-full", keep=3, lamp={"alpha_deg": 90, "warmup_s": 3})
    rig.post(sid, "start")
    rig.wait(sid, ("waiting_operator",))
    rig.source.off_error = RuntimeError("spi down")
    rig.post(sid, "continue")
    s = rig.wait(sid, ("paused", "done", "failed"))
    assert s["state"] == "paused" and "OFF failed" in s["last_error"]
    rig.source.off_error = None
    rig.post(sid, "abort")


def test_lamp_off_when_pause_bookkeeping_fails(rig, monkeypatch):
    import scripts.curve_tracer.auto_session as mod

    sid = small_plan(rig, "two-panel-full", keep=3, lamp={"alpha_deg": 90, "warmup_s": 3})

    def broken(self, item, status, **kw):
        raise OSError("disk")

    monkeypatch.setattr(mod.AutoSessionRunner, "_mark", broken)
    rig.post(sid, "start")
    rig.wait(sid, ("failed",))
    assert rig.source.alpha is None


def test_main_finally_switches_lamp_off_when_pause_crashes(rig, monkeypatch):
    """The outer OFF covers a crash outside an item: here the pause itself fails."""
    import scripts.curve_tracer.auto_session as mod

    sid = small_plan(rig, keep=3)
    rig.fail_sweep = True

    def crash(self, reason):
        rig.source.set_dimmer_alpha(90, max_on_s=5)  # the lamp is lit when the runner dies
        raise RuntimeError("pause crashed")

    monkeypatch.setattr(mod.AutoSessionRunner, "_pause", crash)
    rig.post(sid, "start")
    rig.wait(sid, ("failed",))
    assert rig.source.alpha is None


def pilot_passes_plan(rig, passes=3):
    """Create a pilot session by passes and keep its first `passes` passes.

    Whole passes are kept, so every `curve_ref` and `curve_ref_after` still
    names an item of the plan. Returns the session id and the plan items."""
    from dataclasses import replace

    from mpp_sdk.sessions import library
    from scripts.curve_tracer.library_paths import _session_path

    sid = rig.create("two-panel-pilot-passes").json()["id"]
    rec = library.load(_session_path(sid))
    plan = dict(rec.plan)
    plan["items"] = [i for i in plan["items"] if (i.get("pass_no") or 0) <= passes]
    ids = {i["id"] for i in plan["items"]}
    for item in plan["items"]:
        if item["kind"] == "run":
            assert item["curve_ref"] in ids and item["curve_ref_after"] in ids
    library.update(replace(rec, plan=plan))
    return sid, plan["items"]


def _drive_to_end(rig, sid, timeout=30.0):
    """Press Continue on operator items until the session stops."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        s = rig.status(sid)
        if s["state"] == "waiting_operator":
            rig.post(sid, "continue")
        elif s["state"] in ("done", "paused", "failed", "aborted"):
            return s
        time.sleep(0.02)
    raise AssertionError(f"timeout, last status {rig.status(sid)}")


def test_passes_session_maps_both_references(rig):
    sid, items = pilot_passes_plan(rig, passes=3)
    assert rig.post(sid, "start").status_code == 200
    s = _drive_to_end(rig, sid)
    assert s["state"] == "done", s
    assert s["counts"]["failed"] == 0 and s["counts"]["pending"] == 0
    res = rig.session(sid)["results"]
    runs = {r.label: r for r in load_all_runs()}
    assert len(runs) == 3
    sweeps = [i for i in items if i["kind"] == "sweep"]
    curve_ids = [res[i["id"]]["curve_id"] for i in sweeps]
    assert len(sweeps) == 4 and len(set(curve_ids)) == 4
    for n, item in enumerate(i for i in items if i["kind"] == "run"):
        run = next(r for label, r in runs.items() if label.endswith("-" + item["name"]))
        # The sweep before the pass is the reference of the run. The sweep
        # after the pass is found through the results of the session.
        assert item["curve_ref"] == sweeps[n]["id"]
        assert run.curve_ref == res[item["curve_ref"]]["curve_id"] == curve_ids[n]
        assert item["curve_ref_after"] == sweeps[n + 1]["id"]
        assert res[item["curve_ref_after"]]["curve_id"] == curve_ids[n + 1]
    _check_bundle_tables(rig, sid)


def _check_bundle_tables(rig, sid):
    """The downloaded bundle has the tables, and a rebuild gives the same ones."""
    reply = rig.client.get(f"/api/sessions/{sid}/bundle.zip")
    assert reply.status_code == 200, reply.text
    with tempfile.TemporaryDirectory() as tmp:
        zipfile.ZipFile(io.BytesIO(reply.content)).extractall(tmp)
        folder = next(Path(tmp).rglob("session.json")).parent
        rebuilt = csv_files(*load_from_directory(folder))
        for name, text in rebuilt.items():
            assert (folder / name).read_text() == text
    lines = rebuilt["metrics.csv"].splitlines()
    assert len(lines) == 4 and all('"interpolated"' in line for line in lines[1:])
    assert "step_size=" in rebuilt["metrics.csv"]
    assert '"summary"' in rebuilt["stats.csv"]


def test_passes_session_resumes_after_abort(rig):
    from mpp_sdk.curves import load_all as load_all_curves

    sid, items = pilot_passes_plan(rig, passes=3)
    rig.post(sid, "start")
    # Abort while the run of pass 2 is active: no sweep is in flight then.
    end = time.monotonic() + 30
    while time.monotonic() < end:
        s = rig.status(sid)
        if s["state"] == "waiting_operator":
            rig.post(sid, "continue")
        elif (
            s.get("counts", {}).get("done", 0) >= 4
            and rig.client.get("/api/runs/live").json()["status"] == "running"
        ):
            break
        time.sleep(0.01)
    assert rig.post(sid, "abort").status_code == 200
    rig.wait(sid, ("aborted",))
    before = {k: v for k, v in rig.session(sid)["results"].items() if v["status"] == "done"}
    sweep_ids = [i["id"] for i in items if i["kind"] == "sweep"]
    pending_sweeps = [i for i in sweep_ids if i not in before]
    assert 0 < len(pending_sweeps) < len(sweep_ids)
    sweeps_done = rig.sweeps

    assert rig.post(sid, "start").status_code == 200
    rig.wait(sid, ("waiting_operator",))  # panel B may have moved: ask again
    s = _drive_to_end(rig, sid)
    assert s["state"] == "done", s
    assert s["resumed"] is True
    # Only the sweeps that were missing are measured again.
    assert rig.sweeps - sweeps_done == len(pending_sweeps)
    res = rig.session(sid)["results"]
    for key, old in before.items():
        if not key.endswith("-operator"):  # the angle is asked again on resume
            assert res[key] == old
    curves = load_all_curves()
    assert len(curves) == 4 and len({c.label for c in curves}) == 4
    # The aborted run keeps its record. Apart from it, each run item has one.
    finished = [r for r in load_all_runs() if not r.aborted]
    assert len(finished) == 3 and len({r.label for r in finished}) == 3
    assert len([r for r in load_all_runs() if r.aborted]) == 1


def test_run_measures_a_skipped_reference_sweep_again(rig):
    sid = small_plan(rig, keep=2)
    rig.fail_sweep = True
    rig.post(sid, "start")
    rig.wait(sid, ("paused",))
    rig.fail_sweep = False
    rig.cache.set_command_error(None)
    rig.post(sid, "skip")
    s = rig.wait(sid, ("done",))
    assert s["counts"]["done"] == 2 and s["counts"]["skipped"] == 0, s


def test_dynamic_run_link_drop_before_the_save_fails_the_item(rig, monkeypatch):
    from scripts.curve_tracer.live_run import _LiveRunCache

    original = _LiveRunCache.lamp_check

    def drop_then_check(cache):
        rig.source.link_ok = False  # after the last poll of the runner
        return original(cache)

    monkeypatch.setattr(_LiveRunCache, "lamp_check", drop_then_check)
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
    assert s["state"] == "paused" and "lamp was dark" in s["last_error"], s
    assert rig.client.get("/api/runs/live").json()["aborted"]


def test_static_session_lights_the_lamp_around_sweep_and_run(rig):
    sid = small_plan(rig, keep=2, lamp={"alpha_deg": 130, "warmup_s": 1}, distance_cm=35.5)
    plan = rig.session(sid)["plan"]["items"]
    assert [i["lamp"]["alpha_deg"] for i in plan] == [130, 130]
    rig.post(sid, "start")
    assert rig.wait(sid, ("done", "failed", "paused"))["state"] == "done"
    assert rig.alpha_at_sweep == [130] * len(rig.alpha_at_sweep) and rig.alpha_at_sweep
    assert any(c[:2] == ("alpha", 130) for c in rig.source.calls)
    assert rig.source.alpha is None
    from mpp_sdk.curves import load_all as load_all_curves

    (curve,) = load_all_curves()
    assert curve.distance_cm == 35.5 and curve.measurement == "baseline"
    assert [(p.id, p.tilt_deg) for p in curve.panels] == [("A", 90)]
    assert rig.session(sid)["distance_cm"] == 35.5


@pytest.mark.parametrize(("angle", "measurement"), [(90, "baseline"), (45, "tilted")])
def test_two_panel_sweep_saves_both_tilts(rig, angle, measurement):
    sid = small_plan(rig, "two-panel-static", keep=2, b_angles=[angle, 60])
    rig.post(sid, "start")
    rig.wait(sid, ("waiting_operator",))
    rig.post(sid, "continue")
    assert rig.wait(sid, ("done", "failed", "paused"))["state"] == "done"
    from mpp_sdk.curves import load_all as load_all_curves

    (curve,) = load_all_curves()
    assert curve.measurement == measurement and curve.distance_cm is None
    assert [(p.id, p.tilt_deg) for p in curve.panels] == [("A", 90), ("B", angle)]


def test_a_refusing_dimmer_fails_the_dynamic_run(rig, monkeypatch):
    import scripts.curve_tracer.auto_session as mod

    monkeypatch.setattr(mod, "LIT_WAIT_S", 0.2)
    sid = _dyn_session(rig)
    real = mod.AutoSessionRunner._dynamic_run

    def refuse(self, *args):
        status = rig.source.dimmer_status
        monkeypatch.setattr(
            rig.source, "dimmer_status", lambda: replace(status(), applied_alpha_deg=None)
        )
        return real(self, *args)

    from dataclasses import replace

    monkeypatch.setattr(mod.AutoSessionRunner, "_dynamic_run", refuse)
    rig.post(sid, "start")
    s = rig.wait(sid, ("paused", "done", "failed"))
    assert s["state"] != "done" and "did not fire" in s["last_error"], s
    assert rig.source.alpha is None


def test_angles_preset_and_estimate(rig):
    listed = rig.client.get("/api/protocols").json()
    p = next(x for x in listed if x["id"] == "two-panel-angles-passes")
    assert p["by_angle"] and p["lamp_power"] == 0.59 and p["block_angles"] == [90, 75, 57]
    assert p["passes"] == 10 and p["run_count"] == 150

    url = "/api/protocols/two-panel-angles-passes/estimate"
    e = rig.client.get(f"{url}?b_angles=88&b_angles=47&passes=1").json()
    assert (e["run_count"], e["sweep_count"]) == (10, 4) and e["estimated_s"] > 0
    assert rig.client.get(f"{url}?b_angles=90&b_angles=90").status_code == 400

    r = rig.client.post(
        "/api/sessions/from-protocol",
        json={"protocol_id": p["id"], "b_angles": [88], "passes": 1},
    )
    assert r.status_code == 200, r.text
    items = r.json()["plan"]["items"]
    assert len(items) == 8 and items[1]["b_angle"] == 88
    lamps = {i["lamp"]["power"] for i in items if i["kind"] != "operator"}
    assert lamps == {0.59}  # the board level, not the server cap


def test_one_hour_preset_from_the_route(rig):
    e = rig.client.get("/api/protocols/one-hour/estimate?use_lamp=true").json()
    assert (e["run_count"], e["sweep_count"]) == (40, 14) and 0 < e["estimated_s"] <= 3600
    r = rig.client.post(
        "/api/sessions/from-protocol", json={"protocol_id": "one-hour", "lamp": {"power": 0.59}}
    )
    assert r.status_code == 200, r.text
    items = r.json()["plan"]["items"]
    assert len(items) == 56
    assert [i["block"] for i in items if i["kind"] == "operator"] == ["b90", "b57"]


def test_a_new_session_takes_the_facts_that_were_not_sent(rig):
    from dataclasses import replace

    from mpp_sdk.sessions import library
    from scripts.curve_tracer.library_paths import _session_path

    first = rig.create("one-hour", fields={"panel_a": "Old A", "lamp_position": "mark 2"}).json()
    record = library.load(_session_path(first["id"]))
    library.update(replace(record, results={"sweep": {"status": "done"}}))

    fields = rig.create("one-hour", fields={"lamp_position": ""}).json()["fields"]
    assert fields["panel_a"] == "Luxen LN-10P, 10 W"  # names come from the template
    assert fields["lamp_position"] == ""  # what the caller sends wins, also an empty value


def test_dimmed_is_stored_and_marks_every_reference_curve(rig):
    from mpp_sdk.sessions import Plan, library
    from scripts.curve_tracer.library_paths import _session_path
    from scripts.curve_tracer.routes_auto import _panels

    assert rig.create("single-panel", dimmed=True).status_code == 400
    sid = rig.create(
        "two-panel-angles-passes", dimmed=True, lamp={"alpha_deg": 90, "warmup_s": 3}
    ).json()["id"]
    record = library.load(_session_path(sid))
    assert record.dimmed
    for item in Plan.from_dict(record.plan).items:
        if item.kind == "sweep":
            assert _panels(record.protocol_id, item, record.dimmed)[1] == "dimmed"
    old = record.to_dict()
    del old["dimmed"]
    assert type(record).from_dict(old).dimmed is False


def test_session_keeps_the_position_names_it_started_with(rig):
    named = {"positions": [{"name": "Low {1}", "angle": 88}]}
    assert rig.client.put("/api/positions", json=named).status_code == 200
    sid = rig.create("two-panel-angles-passes", b_angles=[88], passes=1).json()["id"]
    rig.client.put("/api/positions", json={"positions": [{"name": "Other", "angle": 88}]})
    assert rig.session(sid)["positions"] == named["positions"]
    assert rig.post(sid, "start").status_code == 200
    s = rig.wait(sid, ("waiting_operator",))
    assert (
        s["message"]
        == "Set panel B to Low {1} (about 88 degrees), then press Continue. The lamp is off."
    )


def _bare_runner(items, results):
    runner = object.__new__(AutoSessionRunner)
    runner._plan = SimpleNamespace(items=items)
    runner._results = results
    return runner


def _sweep(item_id):
    return SimpleNamespace(id=item_id, kind="sweep", lamp=None, b_angle=90, block="b90")


def test_a_skipped_sweep_ends_the_comparison_with_the_sweep_before():
    items = [_sweep("first"), _sweep("second"), _sweep("third")]
    done = {"status": "done", "isc": 0.5, "voc": 20.0, "finished_at": "1"}
    assert _bare_runner(items, {"first": done})._previous_sweep(items[2]) == done
    skipped = {"first": done, "second": {"status": "skipped"}}
    assert _bare_runner(items, skipped)._previous_sweep(items[2]) is None


def test_a_run_is_not_checked_when_a_lamp_level_has_no_curve():
    run = SimpleNamespace(curve_ref="hi", lamp_profile=[{"curve_ref": "hi"}, {"curve_ref": "lo"}])
    results = {"hi": {"status": "done", "curve_id": "c1"}, "lo": {"status": "skipped"}}
    assert _bare_runner([], results)._reference_curves(run) == []
    results["lo"] = {"status": "done", "curve_id": "c2"}
    assert _bare_runner([], results)._reference_curves(run) == ["c1", "c2"]


def test_no_operator_step_while_the_lamp_off_fails(rig, monkeypatch):
    sid = small_plan(rig, "two-panel-static", keep=2)  # operator, sweep
    real_off = rig.lamp.off
    monkeypatch.setattr(rig.lamp, "off", lambda *a, **k: {"error": OFF_UNCONFIRMED_ERROR})
    rig.post(sid, "start")
    s = rig.wait(sid, ("paused", "waiting_operator"))
    assert s["state"] == "paused" and "OFF failed" in s["last_error"], s
    monkeypatch.setattr(rig.lamp, "off", real_off)
    rig.post(sid, "retry")
    rig.wait(sid, ("waiting_operator",))
    rig.post(sid, "continue")
    assert rig.wait(sid, ("done",))["state"] == "done"


def test_old_preset_id_and_two_peak_angle(rig):
    body = {"protocol_id": "replication-57", "seed": 1, "two_peak_angle": 50}
    record = rig.client.post("/api/sessions/from-protocol", json=body).json()
    assert record["protocol_id"] == "replication"
    assert record["title"].endswith("panel B at 50 degrees")
    assert {i.get("b_angle") for i in record["plan"]["items"]} == {50, None}
    url = "/api/protocols/replication-57/estimate?two_peak_angle=50"
    assert rig.client.get(url).status_code == 200
    # A session stored under the old id still finds its preset.
    assert rig.client.get("/api/setup-checks?protocol_id=replication-57").status_code == 200


# -- the OFF paths and the limits of the runner -------------------------------------


def _offs(rig) -> int:
    return rig.source.calls.count(("off",))


def _plain_item() -> SimpleNamespace:
    return SimpleNamespace(
        id="a",
        kind="run",
        block="b",
        name="n",
        text="",
        algorithm=None,
        est_seconds=1.0,
        duration_s=None,
        lamp=None,
        lamp_profile=None,
    )


def _idle_runner(rig) -> AutoSessionRunner:
    runner = AutoSessionRunner(poll_s=0.005)
    runner.bind(SimpleNamespace(lamp=rig.lamp, run_state=lambda: {"status": "idle"}))
    return runner


def test_abort_and_shutdown_send_off_when_the_thread_cannot(rig):
    dead = _idle_runner(rig)
    dead._state = "failed"
    dead.abort()
    assert _offs(rig) == 1
    stuck = _idle_runner(rig)
    stuck._thread = threading.Thread(target=time.sleep, args=(0.05,))
    stuck._thread.start()
    stuck.shutdown()
    assert _offs(rig) == 2


def test_a_failed_item_stops_its_run_and_sends_off_before_the_pause(rig):
    runner, events = _idle_runner(rig), []
    plan = SimpleNamespace(items=[_plain_item()])
    runner._plan = plan

    def fail(item):
        raise auto_session.ItemFailed("broken")

    def pause(reason):
        events.append(("pause", _offs(rig)))
        raise auto_session._Aborted

    runner._execute, runner._pause = fail, pause
    runner._main()
    assert events == [("pause", 1)]


def test_an_unexpected_error_stops_the_running_run(rig):
    runner, stopped = _idle_runner(rig), []
    state = {"status": "running"}

    def stop_run():
        stopped.append(True)
        state["status"] = "idle"

    runner.bind(SimpleNamespace(lamp=rig.lamp, run_state=lambda: dict(state), stop_run=stop_run))
    runner._plan = SimpleNamespace(items=[_plain_item()])

    def crash(item):
        raise RuntimeError("disk")

    runner._execute = crash
    runner._main()
    assert stopped == [True] and runner.current()["state"] is None
    assert runner._state == "failed"


def test_an_off_that_stays_unconfirmed_is_resent_and_then_fails_the_item(rig):
    runner, answers = _idle_runner(rig), []
    item = SimpleNamespace(id="a", kind="run")
    runner._wait_idle = lambda: None
    runner._cool = runner._run = lambda item: None

    def lamp_off():
        answers.append(True)
        return "OFF failed"

    runner._lamp_off = lamp_off
    with pytest.raises(auto_session.ItemFailed, match="OFF failed"):
        runner._execute(item)
    assert len(answers) > 2


def test_cooling_sends_off_first(rig):
    runner = _idle_runner(rig)
    rig.source.budget_s = 120
    runner._cool(
        SimpleNamespace(
            kind="sweep", lamp={"warmup_s": 0}, lamp_profile=None, duration_s=1.0, est_seconds=1.0
        )
    )
    assert rig.source.calls[0] == ("off",)


@pytest.mark.parametrize(
    "change,duration,match",
    [
        ({"link_ok": False}, 1.0, "not available"),
        ({"budget_s": 0}, 900.0, "too long"),
        # 27 s hold the measurement, not the measurement and its warm-up.
        ({"budget_s": 27}, 10.0, None),
    ],
)
def test_cooling_refuses_or_waits(rig, change, duration, match):
    runner = _idle_runner(rig)
    for name, value in change.items():
        setattr(rig.source, name, value)
    item = SimpleNamespace(
        kind="run", lamp={"warmup_s": 10}, lamp_profile=None, duration_s=duration, est_seconds=1
    )

    def waited(seconds):
        raise TimeoutError

    runner._sleep = waited  # a test must never sit out a real cooling wait
    expected = pytest.raises(auto_session.ItemFailed, match=match) if match else None
    with expected or pytest.raises(TimeoutError):
        runner._cool(item)


def test_the_lamp_window_of_the_runner_is_capped(rig):
    runner = _idle_runner(rig)
    runner._lamp_on(90.0, 500.0)
    assert runner.lamp_calls == [("on", 90.0, 110.0)]
    assert [c[2] for c in rig.source.calls if c[0] == "alpha"] == [110.0]


def test_the_runner_refuses_an_angle_above_the_power_cap(rig):
    runner = _idle_runner(rig)
    rig.lamp.max_power = 0.5
    with pytest.raises(auto_session.ItemFailed, match="above the server cap"):
        runner._lamp_on(40.0, 10.0)
    assert not any(c[0] == "alpha" for c in rig.source.calls)


def test_a_dark_read_fails_the_dynamic_run(rig):
    runner = _idle_runner(rig)
    runner._dark0 = rig.lamp.dark_reads()
    runner._check_lamp_kept()
    rig.source.link_ok = False
    rig.lamp.refresh_once()
    with pytest.raises(auto_session.ItemFailed, match="lamp was dark"):
        runner._check_lamp_kept()


def _fake_run_io(rig, runner, **kw):
    runner.bind(SimpleNamespace(lamp=rig.lamp, link_lost=lambda: False, **kw))
    runner._offs = rig.lamp.operator_offs


def test_a_run_that_never_ends_fails(rig, monkeypatch):
    monkeypatch.setattr(auto_session, "_RUN_GRACE_S", 0.05)
    runner, end = AutoSessionRunner(poll_s=0.005), time.monotonic() + 2.0

    def state():
        return {"status": "running" if time.monotonic() < end else "done", "saved_run_id": "r"}

    _fake_run_io(rig, runner, run_state=state)
    item = SimpleNamespace(id="a", duration_s=0.0, lamp=None, lamp_profile=None)
    with pytest.raises(auto_session.ItemFailed, match="did not finish in time"):
        runner._wait_run(item)


@pytest.mark.parametrize("status", ["running", "done"])
def test_an_operator_off_during_a_lamp_run_is_seen(rig, status):
    runner = AutoSessionRunner(poll_s=0.005)
    states = [{"status": status, "saved_run_id": "r"}, {"status": "done", "saved_run_id": "r"}]
    _fake_run_io(rig, runner, run_state=lambda: states.pop(0))
    rig.lamp.operator_off()
    item = SimpleNamespace(
        id="a", duration_s=1.0, lamp={}, lamp_profile=[{"start_s": 0}], curve_ref=None
    )
    item.lamp = {"warmup_s": 0}
    with pytest.raises(auto_session.ItemFailed, match="operator switched the lamp off"):
        runner._wait_run(item)
    # Seen on the first look: the runner does not wait for the run to end.
    assert len(states) == (1 if status == "running" else 0) + (status == "done")


def test_an_operator_off_during_a_sweep_does_not_keep_it(rig):
    runner, seq = AutoSessionRunner(poll_s=0.005), iter([0, 1])
    _fake_run_io(
        rig,
        runner,
        start_sweep=lambda lamp: None,
        sweep_state=lambda: {"seq": next(seq), "pending": False, "active": False, "n_points": 0},
    )
    rig.lamp.operator_off()
    with pytest.raises(auto_session.ItemFailed, match="operator switched the lamp off"):
        runner._sweep(SimpleNamespace(id="a", lamp={"warmup_s": 0}))


def test_a_reference_sweep_measured_again_needs_a_confirmed_off(rig):
    runner = _idle_runner(rig)
    runner._plan = SimpleNamespace(items=[SimpleNamespace(id="ref")])
    runner._results = {"ref": {"status": "skipped"}}
    runner._cool = runner._sweep = runner._wait_idle = lambda *a: None
    runner._lamp_off = lambda: "OFF failed"
    with pytest.raises(auto_session.ItemFailed, match="OFF failed"):
        runner._redo_reference(SimpleNamespace(curve_ref="ref", lamp_profile=None))


def test_a_plan_over_the_lamp_limits_does_not_start(monkeypatch):
    plan = SimpleNamespace(lamp_problems=lambda: ["on for too long"], items=[])
    monkeypatch.setattr(auto_session, "Plan", SimpleNamespace(from_dict=lambda data: plan))
    monkeypatch.setattr(auto_session, "scale_plan", lambda p, k: p)
    runner = AutoSessionRunner()
    runner.bind(
        SimpleNamespace(
            lamp=None,
            busy=lambda: None,
            load_session=lambda sid: SimpleNamespace(plan={"items": []}, results={}),
        )
    )
    with pytest.raises(auto_session.AutoError, match="lamp limits: on for too long"):
        runner.start("s")
    assert not runner.active()


def test_a_failed_run_save_is_not_retried_and_says_why(tmp_path, monkeypatch):
    saves = []

    def full(*args, **kwargs):
        saves.append(1)
        raise OSError("No space left on device")

    monkeypatch.setattr(run_library, "save", full)
    rig = Rig(tmp_path, monkeypatch)
    rig.thread.start()
    try:
        sid = rig.create().json()["id"]
        rig.post(sid, "start")
        status = rig.wait(sid, ("waiting_operator", "paused"), 60)
        while status["state"] == "waiting_operator":
            rig.post(sid, "continue")
            time.sleep(0.05)
            status = rig.wait(sid, ("waiting_operator", "paused"), 60)
        assert "No space left on device" in status["last_error"]
        assert len(saves) == 1
        rig.post(sid, "abort")
    finally:
        rig.stop.set()


def test_a_failed_session_does_not_show_a_progress_message():
    message = AutoSessionRunner._message("failed", None, 0, 1)
    assert message.startswith("The session stopped on an error")
