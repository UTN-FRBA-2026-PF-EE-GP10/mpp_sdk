#!/usr/bin/env python3
"""Small command line for the workbench HTTP API, with short plain-text output.

It is for an assistant (or a person) that runs a bench session and should not
read pages of JSON. It uses the standard library only, so it runs with the plain
`python3` of the Raspberry Pi, without the project environment.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

DEFAULT_URL = "http://localhost:8000"
CAMPAIGN_PROTOCOL = "two-panel-angles-passes"
# Copied from mpp_sdk/sessions/protocol.py (PROTOCOL_ALIASES): this script runs without
# the project environment. A test compares the two.
PROTOCOL_ALIASES = {
    "one-hour-57": "one-hour-two-peaks-first",
    "comparison-57": "comparison-two-peaks-first",
    "comparison-recall-57": "comparison-recall-two-peaks-first",
    "rehearsal-57": "rehearsal-two-peaks",
    "recall-new-57": "recall-new-levels",
    "replication-57": "replication",
    "aee-v2-57": "aee-v2",
}

# Exit codes. 2 is left to argparse (bad command line).
OK = 0
ERROR = 1
OPERATOR_NEEDED = 10
PAUSED = 11
STOPPED = 12  # aborted, failed, or no longer running in the server
UNREACHABLE = 13

POLL_S = 2.0
UNREACHABLE_S = 60.0
_CONFIG_WAIT_S = 10.0
# A sweep that gets no result ends on the server after 30 s; add warm-up and margin.
_SWEEP_WAIT_S = 45.0
# Without the lamp option the server keeps an older command error until the poll
# thread takes the new command.
_STALE_ERROR_S = 2.0
# A power maximum counts when the curve drops this fraction of Pmax on both sides,
# so that noise is not reported as partial shading.
_PEAK_DROP = 0.03
# `campaign start` refuses to repeat a session that is this young and not finished.
_REPEAT_GUARD = timedelta(hours=12)


class BenchError(Exception):
    """A one-line failure. `status` is the HTTP status, None when nobody answered."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def http_send(method: str, url: str, body: bytes | None) -> tuple[int, bytes]:
    # No proxy: the server is local, and a proxy setting of the shell must not apply.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with opener.open(req, timeout=30) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class Api:
    def __init__(self, url: str, send=http_send) -> None:
        self.url = url.rstrip("/")
        self.send = send

    def __call__(self, method: str, path: str, body: dict | None = None):
        data = None if body is None else json.dumps(body).encode()
        try:
            status, raw = self.send(method, self.url + path, data)
        except OSError as exc:
            reason = getattr(exc, "reason", exc)
            raise BenchError(f"server unreachable at {self.url}: {reason}") from exc
        try:
            out = json.loads(raw) if raw else None
        except ValueError:
            out = None
        if status >= 400:
            detail = out.get("detail") if isinstance(out, dict) else None
            text = " ".join(str(detail or raw.decode(errors="replace")).split())[:200]
            raise BenchError(f"{method} {path}: {status} {text}", status)
        return out


def _quote(session_id: str) -> str:
    return urllib.parse.quote(session_id, safe="")


def _yes(value) -> str:
    return "unknown" if value is None else "yes" if value else "no"


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.0f} min"


def _current_id(api: Api) -> str | None:
    return api("GET", "/api/auto/current")["session_id"]


def _unfinished(record: dict) -> bool:
    """It started (it has results) and some plan item is still open."""
    results = record.get("results") or {}
    items = (record.get("plan") or {}).get("items") or []
    closed = ("done", "skipped")
    return bool(results) and any(
        results.get(i["id"], {}).get("status") not in closed for i in items
    )


def _record(api: Api, session_id: str) -> dict | None:
    try:
        return api("GET", f"/api/sessions/{_quote(session_id)}")
    except BenchError as exc:
        if exc.status is None:
            raise
        return None  # deleted or damaged


def _canonical(protocol: str | None) -> str | None:
    return PROTOCOL_ALIASES.get(protocol, protocol)


def _find_unfinished(api: Api, protocol: str | None = None, max_age=None) -> str | None:
    """Id of the newest unfinished session. The server lists newest first."""
    for summary in api("GET", "/api/sessions"):
        if max_age is not None:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(summary["created_at"])  # noqa: UP017
            if age > max_age:
                continue
        record = _record(api, summary["id"])
        if (
            record
            and _unfinished(record)
            and protocol in (None, _canonical(record.get("protocol_id")))
        ):
            return summary["id"]
    return None


def _lost_after_restart(api: Api, session_id: str) -> bool:
    """The server does not run it, and it can be resumed. Never raises."""
    try:
        record = _current_id(api) != session_id and _record(api, session_id)
    except BenchError:
        return False
    return bool(record) and _unfinished(record)


def _resume_hint(session_id: str) -> str:
    return f"bench.py campaign resume --session {session_id}"


def _session_id(api: Api, args) -> str:
    sid = args.session or _current_id(api)
    if sid:
        return sid
    old = _find_unfinished(api)
    if old:
        raise BenchError(
            f"no automatic session is running. Session {old} is not finished: "
            f"run: {_resume_hint(old)}"
        )
    raise BenchError("no automatic session is running (use --session ID)")


def _snapshot(api: Api, session_id: str) -> dict:
    return api("GET", f"/api/sessions/{_quote(session_id)}/auto")


def _counts(snap: dict) -> str:
    c = snap.get("counts") or {}
    text = ", ".join(f"{k} {c.get(k, 0)}" for k in ("done", "failed", "pending"))
    return text + (f", skipped {c['skipped']}" if c.get("skipped") else "")


def print_checks(api: Api, query: str) -> None:
    """What the server read by itself, then what only the operator can tell."""
    try:
        checks = api("GET", f"/api/setup-checks?{query}")
    except BenchError as exc:
        if exc.status == 404:  # an older server, or a session without a protocol
            return
        raise
    for c in checks["auto"]:
        note = f" - {c['note']}" if c["note"] else ""
        print(f"auto {c['status']}: {c['title']}: {c['value']} ({c['source']}){note}")
    last = checks["last"] or {"fields": {}, "distance_cm": None}
    old = {**last["fields"], "distance": last["distance_cm"] and f"{last['distance_cm']:g} cm"}
    for item in checks["operator"]:
        before = f" (last session: {old[item['id']]})" if old.get(item["id"]) else ""
        print(f"operator {item['kind']}: {item['text']}{before}")


# -- commands ------------------------------------------------------------------


def cmd_status(api: Api, args) -> int:
    data = api("GET", "/api/data")
    print(f"server: ok, board link: {data['link']}")
    lamp = api("GET", "/api/dimmer")
    line = (
        f"lamp: {lamp['state']}, mains {_yes(lamp['mains'])}, "
        f"link {'ok' if lamp['link_ok'] else 'down'}, tripped {_yes(lamp['tripped'])}"
    )
    if lamp.get("error"):
        line += f" ({lamp['error']})"
    print(line)
    config = api("GET", "/api/pico-config")["config"]
    print(f"ADC ranges: vin {config['vin_range']}, vout {config['vout_range']}")
    sid = _current_id(api)
    if not sid:
        print("auto session: none")
        print_checks(api, f"protocol_id={CAMPAIGN_PROTOCOL}")
        return OK
    snap = _snapshot(api, sid)
    print(f"auto session: {sid} {snap['state']}, {_counts(snap)}")
    print(f"now: {snap.get('message', '')} ETA {_minutes(snap.get('eta_s', 0.0))}")
    print_checks(api, f"session_id={_quote(sid)}")
    return OK


def set_ranges(api: Api, vin: str, vout: str) -> None:
    reply = api("POST", "/api/pico-config", {"vin_range": vin, "vout_range": vout})
    request_id = reply.get("request_id")
    end = time.monotonic() + _CONFIG_WAIT_S
    while True:
        result = api("GET", f"/api/pico-config?request_id={request_id}")["request"]
        if result is not None:
            break
        if time.monotonic() > end:
            raise BenchError("ADC ranges: the board did not answer in time")
        time.sleep(0.2)
    if not result["ok"]:
        raise BenchError(f"ADC ranges not set: {result['error']}")
    note = "" if result["confirmed"] else " (sent, NOT confirmed by the board)"
    print(f"ADC ranges: vin {vin}, vout {vout}{note}")


def cmd_config(api: Api, args) -> int:
    set_ranges(api, args.vin, args.vout)
    return OK


def power_peaks(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """(V, W) of each local power maximum of a curve of (volts, amps) points."""
    curve = sorted((v, v * i) for v, i in points)
    if not curve:
        return []
    drop = _PEAK_DROP * max(p for _, p in curve)
    peaks = []
    best = curve[0]
    low = curve[0][1]
    rising = True
    for v, p in curve:
        if rising:
            if p > best[1]:
                best = (v, p)
            elif best[1] - p > drop:
                peaks.append(best)
                rising, low = False, p
        elif p < low:
            low = p
        elif p - low > drop:
            rising, best = True, (v, p)
    if rising:
        peaks.append(best)
    return peaks


def cmd_sweep(api: Api, args) -> int:
    before = api("GET", "/api/data")
    body = None if args.lamp is None else {"lamp": {"power": args.lamp}}
    api("POST", "/api/start-sweep", body)
    start = time.monotonic()
    while True:
        time.sleep(0.5)
        data = api("GET", "/api/data")
        busy = data["active"] or data.get("lamp_phase") in ("warming", "measuring")
        error = data.get("command_error")
        elapsed = time.monotonic() - start
        # A lamp sweep clears the old error only after the warm-up.
        stale = elapsed > _STALE_ERROR_S and not busy
        if error and (error != before.get("command_error") or stale):
            raise BenchError(f"sweep failed: {error}")
        if data["seq"] > before["seq"] and not busy:
            break
        if elapsed > _SWEEP_WAIT_S:
            raise BenchError(f"sweep lost: no result after {elapsed:.0f} s, link {data['link']}")
    if data.get("incomplete"):
        raise BenchError("sweep failed: a safety abort cut it short")
    points = [(p["x"], p["y"] / 1000.0) for p in data["points"]]
    if not points:
        raise BenchError(f"sweep lost: no points, link {data['link']}")
    v_mpp, i_mpp = max(points, key=lambda p: p[0] * p[1])
    peaks = " ".join(f"({v:.2f} V, {p:.2f} W)" for v, p in power_peaks(points))
    line = (
        f"sweep: {len(points)} points, Voc {max(v for v, _ in points):.2f} V, "
        f"Isc {max(i for _, i in points):.3f} A, Pmax {v_mpp * i_mpp:.2f} W "
        f"at {v_mpp:.2f} V, peaks {peaks}"
    )
    if args.save:
        saved = api(
            "POST", "/api/save-curve", {"label": args.save, "sweep_id": data.get("sweep_id")}
        )
        line += f", saved {saved['id']}"
    print(line)
    return OK


def _check_can_start(api: Api) -> None:
    running = _current_id(api)
    if running:
        raise BenchError(f"an automatic session is already running: {running}")
    if api("GET", "/api/dimmer")["mains"] is False:
        raise BenchError("the lamp dimmer has no mains power")


def cmd_campaign_resume(api: Api, args) -> int:
    _check_can_start(api)
    sid = args.session
    if not sid:
        # Resume lights the lamp: an old campaign must not start by accident.
        found = _find_unfinished(api)
        if not found:
            raise BenchError("no unfinished session to resume")
        raise BenchError(f"name the session. Run: {_resume_hint(found)}")
    record = api("GET", f"/api/sessions/{_quote(sid)}")
    if not _unfinished(record):
        raise BenchError(f"session {sid} is not an unfinished session")
    snap = api("POST", f"/api/sessions/{_quote(sid)}/auto/start")
    print(f"session: {sid} resumed, {_counts(snap)}")
    return OK


def cmd_campaign_start(api: Api, args) -> int:
    _check_can_start(api)
    if not args.new_session:
        old = _find_unfinished(api, _canonical(args.protocol), _REPEAT_GUARD)
        if old:
            raise BenchError(
                f"session {old} of this protocol is not finished. "
                f"Run: {_resume_hint(old)} (or add --new-session to start again)"
            )
    angles, passes = args.angles, args.passes
    # Only the angle campaign takes an angle list and passes by default.
    if args.protocol == CAMPAIGN_PROTOCOL:
        angles = angles or [90, 57]
        passes = passes or 10
    query = [("b_angles", a) for a in angles or []]
    if passes:
        query.append(("passes", passes))
    if args.two_peak_angle is not None:
        query.append(("two_peak_angle", args.two_peak_angle))
    query.append(("use_lamp", "true"))
    set_ranges(api, "mid", "mid")
    estimate = api(
        "GET",
        f"/api/protocols/{_quote(args.protocol)}/estimate?{urllib.parse.urlencode(query)}",
    )
    body = {"protocol_id": args.protocol, "lamp": {"power": args.lamp}}
    optional = {
        "b_angles": angles,
        "passes": passes,
        "two_peak_angle": args.two_peak_angle,
        "title": args.title,
        "operator": args.operator,
        "distance_cm": args.distance_cm,
        "fields": {
            k: v
            for k, v in (
                ("panel_a", args.panel_a),
                ("panel_b", args.panel_b),
                ("lamp_position", args.lamp_position),
                ("panels_cleaned", "yes" if args.cleaned else None),
            )
            if v
        }
        or None,
    }
    body.update({k: v for k, v in optional.items() if v is not None})
    session = api("POST", "/api/sessions/from-protocol", body)
    sid = session["id"]
    # The operator did not type these, so show them to be corrected.
    for key, source in (
        ("panel_a", "from the template"),
        ("panel_b", "from the template"),
        ("lamp_position", "from the last session"),
    ):
        value = session.get("fields", {}).get(key)
        if value and key not in (body.get("fields") or {}):
            print(f"{source}: {key} = {value}")
    print_checks(api, f"session_id={_quote(sid)}")
    try:
        api("POST", f"/api/sessions/{_quote(sid)}/auto/start")
    except BenchError as exc:
        raise BenchError(f"session {sid} created but not started: {exc}", exc.status) from exc
    print(f"session: {sid} started")
    print(f"estimated: {_minutes(estimate['estimated_s'])} with cooling")
    return OK


def _report(api: Api, session_id: str, snap: dict) -> int | None:
    """Print why `watch` stops and return its exit code, None while it runs."""
    state = snap["state"]
    message = snap.get("message", "")
    if state == "waiting_operator":
        print(f"operator needed: {message}")
        print("do: finish the step, then run: bench.py continue")
        return OPERATOR_NEEDED
    if state == "paused":
        print(f"paused: {message}")
        print(f"error: {snap.get('last_error')}")
        print("do: fix the cause, then run: bench.py retry (or skip, or abort)")
        return PAUSED
    if state == "done":
        print(f"finished: {_counts(snap)}")
        return OK
    if state in ("running", "cooling"):
        return None
    record = _record(api, session_id)
    resume = record is not None and _unfinished(record)
    # The idle text of the server is for the web page ("Press Start").
    detail = snap.get("last_error") or ("" if resume else message)
    print(f"stopped: {state}. {detail}".rstrip())
    if resume:
        print(f"do: check the server log, then run: {_resume_hint(session_id)}")
    else:
        print("do: run: bench.py status, and check the server log")
    return STOPPED


def print_light_check(api: Api, session_id: str, seen: set[str]) -> None:
    """Warn once per note. The session goes on: the operator decides."""
    try:
        check = api("GET", f"/api/sessions/{_quote(session_id)}/light-check")
    except BenchError:
        return  # a warning only: it must never end `watch`
    if check["status"] != "warn":
        return
    for row in check["levels"]:
        note = row.get("note")
        if note and note not in seen:
            seen.add(note)
            print(f"setup check warn: {note}", flush=True)


def cmd_watch(api: Api, args) -> int:
    sid = args.session
    down_since = None
    last_line = time.monotonic()
    checked = 0  # finished items at the last light check
    seen: set[str] = set()
    while True:
        try:
            sid = sid or _session_id(api, args)
            snap = _snapshot(api, sid)
        except BenchError as exc:
            if exc.status is not None and exc.status < 500:
                raise
            if not exc.status and str(exc).startswith("no automatic session"):
                raise
            down_since = down_since or time.monotonic()
            if time.monotonic() - down_since > UNREACHABLE_S:
                print(f"server unreachable for more than {UNREACHABLE_S:.0f} s: {exc}")
                print("do: check the lamp is off, the Pi and the server, then run watch again")
                return UNREACHABLE
        else:
            down_since = None
            counts = snap.get("counts") or {}
            finished = counts.get("done", 0) + counts.get("failed", 0)
            if finished != checked:
                checked = finished
                print_light_check(api, sid, seen)
            code = _report(api, sid, snap)
            if code is not None:
                return code
            if args.every and time.monotonic() - last_line >= args.every * 60:
                last_line = time.monotonic()
                print(
                    f"{snap['state']}: {_counts(snap)}, ETA {_minutes(snap.get('eta_s', 0))}",
                    flush=True,
                )
        time.sleep(POLL_S)


def cmd_action(api: Api, args) -> int:
    sid = _session_id(api, args)
    try:
        api("POST", f"/api/sessions/{_quote(sid)}/auto/{args.command}")
    except BenchError as exc:
        if exc.status != 409 or not _lost_after_restart(api, sid):
            raise
        raise BenchError(f"{exc}. Run: {_resume_hint(sid)}", exc.status) from exc
    # No state: the reply is taken before the runner thread has acted.
    print(f"{args.command}: ok")
    return OK


def cmd_lamp_off(api: Api, args) -> int:
    lamp = api("POST", "/api/dimmer/off")
    if lamp["state"] != "off":
        raise BenchError(
            f"lamp OFF NOT confirmed ({lamp.get('error') or lamp['state']}): "
            "unplug the floodlight at the mains"
        )
    print("lamp: off")
    return OK


# -- command line --------------------------------------------------------------


def _angles(text: str) -> list[int]:
    return [int(a) for a in text.split(",")]


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bench.py", description="Workbench command line.")
    p.add_argument("--url", default=DEFAULT_URL)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("status").set_defaults(run=cmd_status)

    config = sub.add_parser("config", help="set the ADC ranges")
    config.add_argument("vin", choices=("low", "mid", "full"))
    config.add_argument("vout", choices=("low", "mid", "full"))
    config.set_defaults(run=cmd_config)

    sweep = sub.add_parser("sweep")
    sweep.add_argument("--lamp", type=float, help="lamp power 0 to 1, for this sweep only")
    sweep.add_argument("--save", metavar="LABEL")
    sweep.set_defaults(run=cmd_sweep)

    campaign = sub.add_parser("campaign").add_subparsers(dest="action", required=True)
    start = campaign.add_parser("start")
    start.add_argument("--angles", type=_angles, help="panel B angles, default 90,57")
    start.add_argument("--passes", type=int, help="default 10")
    start.add_argument(
        "--two-peak-angle",
        type=int,
        help="tilt of panel B for the two-peak blocks of a preset, default 57",
    )
    start.add_argument("--lamp", type=float, default=0.59)
    start.add_argument("--title")
    start.add_argument("--operator")
    start.add_argument("--distance-cm", type=float)
    start.add_argument("--lamp-position", help="place or height of the lamp")
    start.add_argument("--cleaned", action="store_true", help="the panels were cleaned today")
    start.add_argument("--panel-a", help="model, only when it is not the usual one")
    start.add_argument("--panel-b", help="model, only when it is not the usual one")
    start.add_argument(
        "--protocol",
        default=CAMPAIGN_PROTOCOL,
        help="preset id, for example one-hour (fixed angles and passes)",
    )
    start.add_argument(
        "--new-session",
        action="store_true",
        help="start again although an unfinished session of this protocol exists",
    )
    start.set_defaults(run=cmd_campaign_start)
    resume = campaign.add_parser("resume", help="go on with an unfinished session")
    resume.add_argument("--session", help="without it, the newest unfinished one is only printed")
    resume.set_defaults(run=cmd_campaign_resume)

    watch = sub.add_parser("watch", help="wait until a person is needed or the session ends")
    watch.add_argument("--every", type=float, metavar="N", help="progress line every N minutes")
    watch.add_argument("--session")
    watch.set_defaults(run=cmd_watch)

    for name in ("continue", "retry", "skip", "abort"):
        action = sub.add_parser(name)
        action.add_argument("--session")
        action.set_defaults(run=cmd_action)

    sub.add_parser("lamp-off").set_defaults(run=cmd_lamp_off)
    return p


def main(argv: list[str] | None = None, api: Api | None = None) -> int:
    args = parser().parse_args(argv)
    api = api or Api(args.url)
    try:
        return args.run(api, args)
    except BenchError as exc:
        print(f"error: {exc}")
        return ERROR
    except KeyboardInterrupt:
        return ERROR


if __name__ == "__main__":
    sys.exit(main())
