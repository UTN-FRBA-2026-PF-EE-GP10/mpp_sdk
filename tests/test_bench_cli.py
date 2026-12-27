"""`scripts/bench.py`: with a fake HTTP transport, and against the real app in demo mode."""

import ast
import json
from datetime import UTC, datetime, timedelta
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
            self.routes.get(f"{method} {path}")
            or self.routes.get(f"{method} {path.split('?')[0]}")
            or [(404, {"detail": "Not Found"})]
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


CHECKS = {
    "auto": [
        {
            "id": "adc-range",
            "title": "ADC range",
            "status": "ok",
            "value": "Mid",
            "source": "set",
            "note": None,
        }
    ],
    "operator": [{"id": "lamp_position", "kind": "fact", "text": "lamp position"}],
    "last": {"fields": {"lamp_position": "mark 2"}, "distance_cm": None},
}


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
            "GET /api/setup-checks": CHECKS,
        }
    )
    assert run(fake, "status") == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 7
    assert "off, mains yes, link ok, tripped no" in out[1]
    assert "vin mid, vout low" in out[2]
    assert "done 2, failed 0, pending 5" in out[3]
    assert "ETA 10 min" in out[4]
    assert out[5] == "auto ok: ADC range: Mid (set)"
    assert out[6] == "operator fact: lamp position (last session: mark 2)"


def test_status_with_a_server_without_checks(capsys):
    fake = Fake(
        {
            "GET /api/data": DATA,
            "GET /api/dimmer": LAMP,
            "GET /api/pico-config": {"config": {"vin_range": "mid", "vout_range": "low"}},
            "GET /api/auto/current": NONE,
            "GET /api/setup-checks": (404, {"detail": "Not Found"}),
        }
    )
    assert run(fake, "status") == 0
    assert capsys.readouterr().out.endswith("auto session: none\n")


def test_campaign_start_sends_only_the_given_facts():
    fake = Fake(campaign_routes())
    assert run(fake, "campaign", "start", "--cleaned", "--lamp-position", "mark 2") == 0
    (body,) = [b for m, p, b in fake.calls if p == "/api/sessions/from-protocol"]
    assert body["fields"] == {"lamp_position": "mark 2", "panels_cleaned": "yes"}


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
                {**DATA, "seq": 4, "sweep_id": 7004, "points": points, "lamp_phase": "off"},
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
    assert ("POST", "/api/save-curve", {"label": "a", "sweep_id": 7004}) in fake.calls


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
        "GET /api/sessions": [[]],
        "GET /api/dimmer": LAMP,
        "POST /api/pico-config": {"status": "queued", "request_id": 1},
        "GET /api/pico-config": [
            {"request": None},
            {"request": {"ok": True, "confirmed": True, "error": None}},
        ],
        "GET /api/protocols/two-panel-angles-passes/estimate": {"estimated_s": 7200},
        "POST /api/sessions/from-protocol": {"id": "s1"},
        "GET /api/setup-checks": CHECKS,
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


def test_campaign_start_one_hour():
    routes = campaign_routes()
    routes["GET /api/protocols/one-hour/estimate"] = {"estimated_s": 3199}
    fake = Fake(routes)
    assert run(fake, "campaign", "start", "--protocol", "one-hour") == 0
    posts = {path: body for method, path, body in fake.calls if method == "POST"}
    # The preset has its own angles and passes: the campaign defaults must not be sent.
    assert posts["/api/sessions/from-protocol"] == {
        "protocol_id": "one-hour",
        "lamp": {"power": 0.59},
    }


def test_campaign_start_shows_the_facts_from_the_last_session(capsys):
    routes = campaign_routes()
    routes["POST /api/sessions/from-protocol"] = {
        "id": "s1",
        "fields": {"panel_a": "Typed", "lamp_position": "mark 2"},
    }
    assert run(Fake(routes), "campaign", "start", "--panel-a", "Typed") == 0
    out = capsys.readouterr().out
    assert "from the last session: lamp_position = mark 2" in out
    assert "panel_a = Typed" not in out


def test_campaign_refused_while_running(capsys):
    fake = Fake(campaign_routes({"session_id": "s0", "state": "running"}))
    assert run(fake, "campaign", "start") == 1
    assert all(method == "GET" for method, _, _ in fake.calls)


def test_campaign_refused_without_lamp_mains(capsys):
    routes = campaign_routes()
    routes["GET /api/dimmer"] = {**LAMP, "mains": False}
    fake = Fake(routes)
    assert run(fake, "campaign", "start") == 1
    assert "no mains power" in capsys.readouterr().out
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


def stored(sid, status, protocol="two-panel-angles-passes", hours=1):
    """(summary, record) of a session with a two-item plan."""
    created = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
    results = {"a": {"status": "done"}, "b": {"status": status}} if status else {}
    record = {"protocol_id": protocol, "plan": {"items": [{"id": "a"}, {"id": "b"}]}}
    return {"id": sid, "created_at": created}, {**record, "results": results}


def library(*sessions):
    routes = {"GET /api/sessions": [[summary for summary, _ in sessions]]}
    routes.update({f"GET /api/sessions/{s['id']}": record for s, record in sessions})
    return routes


def test_campaign_resume_needs_the_session_name(capsys):
    fake = Fake(
        {
            "GET /api/auto/current": NONE,
            "GET /api/dimmer": LAMP,
            "POST /api/sessions/old/auto/start": snap("running"),
            **library(stored("new", None), stored("fin", "done"), stored("old", "running")),
        }
    )
    assert run(fake, "campaign", "resume") != 0
    assert "campaign resume --session old" in "".join(capsys.readouterr())
    assert not [p for m, p, _ in fake.calls if m == "POST"]
    assert run(fake, "campaign", "resume", "--session", "old") == 0
    assert [p for m, p, _ in fake.calls if m == "POST"] == ["/api/sessions/old/auto/start"]
    assert "session: old resumed" in capsys.readouterr().out


@pytest.mark.parametrize("command", ["continue", "retry", "watch"])
@pytest.mark.parametrize("extra", [[], ["--session", "old"]])
def test_messages_point_to_resume(capsys, command, extra):
    refusal = (409, {"detail": "no automatic session is running for this session"})
    fake = Fake(
        {
            "GET /api/auto/current": NONE,
            "GET /api/sessions/old/auto": {"state": "idle", "message": "Press Start to begin."},
            f"POST /api/sessions/old/auto/{command}": refusal,
            **library(stored("old", "failed")),
        }
    )
    assert run(fake, command, *extra) != 0
    out = capsys.readouterr().out
    assert "campaign resume --session old" in out and "Press Start" not in out


@pytest.mark.parametrize(
    "old, argv, code",
    [
        (stored("old", "failed"), [], 1),
        (stored("old", "failed"), ["--new-session"], 0),
        (stored("old", "failed", hours=13), [], 0),
        (stored("old", "failed", protocol="single-panel"), [], 0),
        (stored("old", "done"), [], 0),
        (stored("old", None), [], 0),
    ],
)
def test_campaign_start_does_not_repeat_an_unfinished_session(capsys, old, argv, code):
    fake = Fake({**campaign_routes(), **library(old)})
    assert run(fake, "campaign", "start", *argv) == code
    if code:
        assert all(method == "GET" for method, _, _ in fake.calls)
        assert "campaign resume --session old" in capsys.readouterr().out


def test_watch_prints_the_light_check_once(capsys):
    def at(done, state="running"):
        return snap(state, counts={"done": done, "failed": 0, "pending": 9})

    note = "Second power peak at 90 degrees: the light is not even."
    fake = Fake(
        {
            "GET /api/sessions/s1/auto": [at(1), at(2), at(3), at(4, "done")],
            "GET /api/sessions/s1/light-check": [
                {"status": "ok", "levels": [{"note": None}]},
                {"status": "warn", "levels": [{"note": note}]},
            ],
        }
    )
    assert run(fake, "watch", "--session", "s1") == 0
    assert capsys.readouterr().out.count(f"setup check warn: {note}") == 1
    assert all(method == "GET" for method, _, _ in fake.calls)


@pytest.mark.parametrize("command", ["continue", "retry"])
def test_action_prints_no_stale_state(capsys, command):
    fake = Fake({f"POST /api/sessions/s1/auto/{command}": snap("paused")})
    assert run(fake, command, "--session", "s1") == 0
    assert capsys.readouterr().out == f"{command}: ok\n"


def test_campaign_start_sends_the_two_peak_angle():
    routes = campaign_routes()
    routes["GET /api/protocols/replication/estimate"] = {"estimated_s": 1000}
    fake = Fake(routes)
    args = ("campaign", "start", "--protocol", "replication", "--two-peak-angle", "50")
    assert run(fake, *args) == 0
    posts = {path: body for method, path, body in fake.calls if method == "POST"}
    assert posts["/api/sessions/from-protocol"]["two_peak_angle"] == 50
    assert any("two_peak_angle=50" in path for _, path, _ in fake.calls)
