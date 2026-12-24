#!/usr/bin/env python3
"""Tell the operator when an automatic session needs them or ends.

Run it on any computer on the same network as the workbench:

    python scripts/notify_operator.py http://HOST:8000

It only reads the session state. Stdlib only.
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
import json
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request

POLL_S = 2.0
TIMEOUT_S = 5.0
REPEAT_S = 20.0
LOST_POLLS = 5  # unanswered polls in a row before the session counts as lost
WAITING = ("waiting_operator", "paused")
ACTIVE = ("running", "cooling", *WAITING)
ENDED = ("done", "failed", "aborted")
# A tuple, so that the script also parses on Python older than the SDK needs.
SERVER_ERRORS = (OSError, ValueError, http.client.HTTPException)
TITLES = {
    "waiting_operator": "The session needs you",
    "paused": "The session is paused",
    "done": "The session is done",
    "failed": "The session failed",
}


def fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=TIMEOUT_S) as r:
        return json.load(r)


class Watcher:
    """Remembers the watched session, so its end is seen after it leaves `current`."""

    def __init__(self, base: str, fetch=fetch_json, clock=time.monotonic) -> None:
        self.base = base.rstrip("/")
        self.fetch = fetch
        self.clock = clock
        self.session_id: str | None = None
        self.seen: tuple | None = None
        self.active = False  # the last answer showed a session that was not over
        self.misses = 0
        self.alerted_at = 0.0

    def _get(self, path: str) -> dict:
        reply = self.fetch(self.base + path)
        if not isinstance(reply, dict):
            raise ValueError("the server did not answer with a JSON object")
        return reply

    def _lost(self, why: str) -> tuple[str, str]:
        self.active = False
        self.seen = None  # a session that comes back alerts again
        return "Session lost", why

    def poll(self) -> tuple[str, str] | None:
        """(title, message) when the operator must be told, else None."""
        try:
            current = self._get("/api/auto/current").get("session_id")
            sid = str(current or self.session_id or "")
            if not sid:
                return None
            quoted = urllib.parse.quote(sid, safe="")
            status = self._get(f"/api/sessions/{quoted}/auto")
        except SERVER_ERRORS:
            self.misses += 1
            if self.active and self.misses >= LOST_POLLS:
                return self._lost("The server does not answer. Go and check the bench.")
            return None
        self.misses = 0
        self.session_id = sid
        state = str(status.get("state"))
        if self.active and not current and state not in ENDED:
            return self._lost("The server has no running session now. Go and check the bench.")
        self.active = bool(current) and state in ACTIVE
        # The item index tells two waits in a row apart.
        key = (sid, state, str(status.get("item_index")))
        repeat = state in WAITING and self.clock() - self.alerted_at >= REPEAT_S
        if key == self.seen and not repeat:
            return None
        self.seen = key
        if state not in TITLES:
            return None
        self.alerted_at = self.clock()
        return TITLES[state], str(status.get("message") or "")


def notify(title: str, message: str) -> None:
    message = message.replace("\0", "")  # not allowed in a program argument
    print(f"\a{time.strftime('%H:%M:%S')} {title}: {message}", flush=True)
    if sys.platform == "darwin" and shutil.which("osascript"):
        # The texts go in as arguments, never as script source.
        script = "on run a\ndisplay notification (item 2 of a) with title (item 1 of a)\nend run"
        command = ["osascript", "-e", script, title, message]
    elif shutil.which("notify-send"):
        command = ["notify-send", "--urgency=critical", "--", title, message]
    else:
        return
    # A failure is fine: the bell and the line above are already out.
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(command, check=False, timeout=TIMEOUT_S)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", help="workbench address, for example http://HOST:8000")
    parser.add_argument("--interval", type=float, default=POLL_S, help="seconds between polls")
    args = parser.parse_args(argv)
    watcher = Watcher(args.url)
    print(f"Watching {watcher.base}. Press Ctrl+C to stop.", flush=True)
    try:
        while True:
            if (event := watcher.poll()) is not None:
                notify(*event)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
