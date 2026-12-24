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

    def __init__(self, base: str, fetch=fetch_json) -> None:
        self.base = base.rstrip("/")
        self.fetch = fetch
        self.session_id: str | None = None
        self.seen: tuple | None = None

    def poll(self) -> tuple[str, str] | None:
        """(title, message) when a new state needs the operator, else None.
        Server and network errors give None; the next call tries again."""
        try:
            current = self.fetch(f"{self.base}/api/auto/current").get("session_id")
            sid = current or self.session_id
            if sid is None:
                return None
            quoted = urllib.parse.quote(sid, safe="")
            status = self.fetch(f"{self.base}/api/sessions/{quoted}/auto")
        except SERVER_ERRORS:
            return None
        self.session_id = sid
        state = status.get("state")
        # The item index tells two waits in a row apart.
        key = (sid, state, status.get("item_index"))
        if key == self.seen:
            return None
        self.seen = key
        if state not in TITLES:
            return None
        return TITLES[state], str(status.get("message") or "")


def notify(title: str, message: str) -> None:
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
