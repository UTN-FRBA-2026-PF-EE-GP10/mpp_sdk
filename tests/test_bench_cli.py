"""`scripts/bench.py`: with a fake HTTP transport, and against the real app in demo mode."""

import ast
import json
from pathlib import Path

import pytest

from scripts import bench


class Fake:
    """Transport: `routes` maps "METHOD /path" to a reply or a list of replies
    (the last one stays). A reply is a body, (status, body), or an exception."""

    def __init__(self, routes):
        self.routes = {k: list(v) if isinstance(v, list) else [v] for k, v in routes.items()}
        self.calls = []

    def __call__(self, method, url, body):
        path = url.removeprefix("http://x")
        self.calls.append((method, path, None if body is None else json.loads(body)))
        replies = (
            self.routes.get(f"{method} {path}") or self.routes[f"{method} {path.split('?')[0]}"]
        )
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if isinstance(reply, Exception):
            raise reply
        status, out = reply if isinstance(reply, tuple) else (200, reply)
        return status, json.dumps(out).encode()


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(bench.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(bench.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))


def run(fake, *argv):
    return bench.main(list(argv), api=bench.Api("http://x", fake))


LAMP = {"state": "off", "mains": True, "link_ok": True, "tripped": False, "error": None}
NONE = {"session_id": None, "state": None}
DATA = {"points": [], "active": False, "link": "ok", "seq": 3, "command_error": None}


def snap(state, **kw):
    counts = {"done": 2, "failed": 0, "skipped": 0, "pending": 5}
    return {"state": state, "counts": counts, "eta_s": 600, "message": "msg.", **kw}


def test_status(capsys):
    fake = Fake(
        {
            "GET /api/data": DATA,
            "GET /api/dimmer": LAMP,
            "GET /api/pico-config": {"config": {"vin_range": "mid", "vout_range": "low"}},
            "GET /api/auto/current": {"session_id": "s1", "state": "running"},
            "GET /api/sessions/s1/auto": snap("running"),
        }
    )
    assert run(fake, "status") == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 5
    assert "off, mains yes, link ok, tripped no" in out[1]
    assert "vin mid, vout low" in out[2]
    assert "done 2, failed 0, pending 5" in out[3]
    assert "ETA 10 min" in out[4]


def test_status_server_down(capsys):
    assert run(Fake({"GET /api/data": ConnectionRefusedError("refused")}), "status") == 1
    assert capsys.readouterr().out.startswith("error: server unreachable")


def test_power_peaks_two_and_noise():
    two = [(0, 0.5), (5, 0.5), (8, 0.5), (10, 0.2), (15, 0.19), (18, 0.15), (20, 0)]
    assert [v for v, _ in bench.power_peaks(two)] == [8, 15]
    noisy = [(1, 1.0), (2, 0.499), (3, 0.34), (4, 0.25), (5, 0.0)]
    assert len(bench.power_peaks(noisy)) == 1


def test_sweep_and_save(capsys):
    points = [{"x": v, "y": i} for v, i in ((0, 500), (10, 480), (18, 400), (21, 0))]
    fake = Fake(
        {
            "GET /api/data": [
                DATA,
                {**DATA, "active": True},
                {**DATA, "seq": 4, "points": points, "lamp_phase": "off"},
            ],
            "POST /api/start-sweep": (204, None),
            "POST /api/save-curve": {"id": "c1"},
        }
    )
    assert run(fake, "sweep", "--lamp", "0.59", "--save", "a") == 0
    assert capsys.readouterr().out == (
        "sweep: 4 points, Voc 21.00 V, Isc 0.500 A, Pmax 7.20 W at 18.00 V, "
        "peaks (18.00 V, 7.20 W), saved c1\n"
    )
    assert ("POST", "/api/start-sweep", {"lamp": {"power": 0.59}}) in fake.calls
    assert ("POST", "/api/save-curve", {"label": "a", "sweep_id": 4}) in fake.calls


@pytest.mark.parametrize(
    "after, text",
    [
        ({**DATA, "command_error": "the sweep result was lost"}, "sweep failed: the sweep result"),
        (DATA, "sweep lost: no result"),
    ],
)
def test_lost_sweep(capsys, after, text):
    fake = Fake({"GET /api/data": [DATA, after], "POST /api/start-sweep": (204, None)})
    assert run(fake, "sweep") == 1
    out = capsys.readouterr().out
    assert text in out and out.count("\n") == 1


def test_stale_error_is_ignored_during_the_lamp_warm_up(capsys, monkeypatch):
    monkeypatch.setattr(bench, "_STALE_ERROR_S", 0.0)
    old = {**DATA, "command_error": "lamp step: old"}
    fake = Fake(
        {
            "GET /api/data": [
                old,
                {**old, "lamp_phase": "warming"},
                {**DATA, "seq": 4, "points": [{"x": 18, "y": 400}]},
            ],
            "POST /api/start-sweep": (204, None),
        }
    )
    assert run(fake, "sweep", "--lamp", "0.59") == 0


@pytest.mark.parametrize(
    "state, code, text",
    [
        ("waiting_operator", bench.OPERATOR_NEEDED, "operator needed: msg."),
        ("paused", bench.PAUSED, "paused: msg."),
        ("done", bench.OK, "finished: done 2"),
        ("aborted", bench.STOPPED, "stopped: aborted"),
        ("idle", bench.STOPPED, "stopped: idle"),
    ],
)
def test_watch_exit_reasons(capsys, state, code, text):
    fake = Fake(
        {
            "GET /api/auto/current": {"session_id": "s1", "state": "running"},
            "GET /api/sessions/s1/auto": [snap("running"), snap("cooling"), snap(state)],
        }
    )
    assert run(fake, "watch") == code
    out = capsys.readouterr().out
    assert out.startswith(text) and len(out.splitlines()) <= 3


def test_watch_unreachable_and_short_outage(capsys):
    down = ConnectionRefusedError("refused")
    ok = Fake({"GET /api/sessions/s1/auto": [down, down, snap("done")]})
    assert run(ok, "watch", "--session", "s1") == 0
    fake = Fake({"GET /api/sessions/s1/auto": down})
    assert run(fake, "watch", "--session", "s1") == bench.UNREACHABLE
    assert len(fake.calls) > bench.UNREACHABLE_S / bench.POLL_S


def test_watch_every(capsys):
    replies = [snap("running")] * 61 + [snap("done")]
    fake = Fake({"GET /api/sessions/s1/auto": replies})
    assert run(fake, "watch", "--session", "s1", "--every", "1") == 0
    assert capsys.readouterr().out.count("running:") == 2


def campaign_routes(current=NONE):
    return {
        "GET /api/auto/current": current,
        "GET /api/dimmer": LAMP,
        "POST /api/pico-config": {"status": "queued", "request_id": 1},
        "GET /api/pico-config": [
            {"request": None},
            {"request": {"ok": True, "confirmed": True, "error": None}},
        ],
        "GET /api/protocols/two-panel-angles-passes/estimate": {"estimated_s": 7200},
        "POST /api/sessions/from-protocol": {"id": "s1"},
        "POST /api/sessions/s1/auto/start": snap("running"),
    }


def test_campaign_start_body(capsys):
    fake = Fake(campaign_routes())
    assert run(fake, "campaign", "start") == 0
    posts = {path: body for method, path, body in fake.calls if method == "POST"}
    assert posts["/api/pico-config"] == {"vin_range": "mid", "vout_range": "mid"}
    assert posts["/api/sessions/from-protocol"] == {
        "protocol_id": "two-panel-angles-passes",
        "lamp": {"power": 0.59},
        "b_angles": [90, 57],
        "passes": 10,
    }
    out = capsys.readouterr().out
    assert "session: s1 started" in out and "estimated: 120 min with cooling" in out


def test_campaign_refused_while_running(capsys):
    fake = Fake(campaign_routes({"session_id": "s0", "state": "running"}))
    assert run(fake, "campaign", "start") == 1
    assert all(method == "GET" for method, _, _ in fake.calls)


def test_action_error_and_lamp_off(capsys):
    fake = Fake({"POST /api/sessions/s1/auto/continue": (409, {"detail": "not waiting"})})
    assert run(fake, "continue", "--session", "s1") == 1
    assert "409 not waiting" in capsys.readouterr().out
    assert run(Fake({"POST /api/dimmer/off": LAMP}), "lamp-off") == 0
    bad = {**LAMP, "state": "unavailable", "error": "OFF unconfirmed"}
    assert run(Fake({"POST /api/dimmer/off": bad}), "lamp-off") == 1


def test_parses_on_an_older_python():
    # The Pi runs it with its system python3, older than the project's.
    source = Path(bench.__file__).read_text()
    ast.parse(source, feature_version=(3, 11))


def test_against_the_real_app(tmp_path, monkeypatch, capsys):
    """The bodies the CLI sends are the ones the server accepts."""
    pytest.importorskip("fastapi")
    from tests.test_curve_tracer_auto_session import Rig

    monkeypatch.undo()  # real clock: the server has threads
    rig = Rig(tmp_path, monkeypatch)

    def send(method, url, body):
        if "/api/pico-config?" in url:
            done = {"request": {"ok": True, "confirmed": True, "error": None}}
            return 200, json.dumps(done).encode()
        headers = {"Content-Type": "application/json"}
        r = rig.client.request(method, url, content=body, headers=headers)
        if url.endswith("/api/pico-config") and method == "POST" and r.status_code == 200:
            # No poll thread in the rig: take the queued command and check it.
            queued = rig.commands.get(timeout=1)[1]
            assert (queued["vin_range"], queued["vout_range"]) == ("mid", "mid")
        return r.status_code, r.content

    api = bench.Api("http://testserver", send)
    with rig.client:
        rig.lamp.refresh_once()
        assert bench.main(["campaign", "start", "--distance-cm", "45"], api=api) == 0, (
            capsys.readouterr().out
        )
        assert bench.main(["status"], api=api) == 0
        assert bench.main(["abort"], api=api) == 0
        assert bench.main(["lamp-off"], api=api) == 0
    rig.stop.set()
    assert "estimated:" in capsys.readouterr().out
