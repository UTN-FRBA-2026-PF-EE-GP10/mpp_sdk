import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts.notify_operator import Watcher


@pytest.fixture
def server():
    """A fake workbench. `state` is what it serves; None makes it answer 500."""
    state = {"current": None, "status": None}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = state["status"]
            if self.path == "/api/auto/current":
                body = {"session_id": state["current"]}
            self.send_response(200 if body is not None else 500)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", state
    httpd.shutdown()
    httpd.server_close()


def test_one_alert_per_change_and_errors_are_survived(server):
    url, state = server
    now = [0.0]
    watcher = Watcher(url, clock=lambda: now[0])
    assert watcher.poll() is None
    state["current"] = "s1"
    state["status"] = {"state": "waiting_operator", "item_index": 0, "message": "Set B to 90"}
    assert watcher.poll() == ("The session needs you", "Set B to 90")
    assert watcher.poll() is None
    now[0] = 20.0  # still waiting: remind
    assert watcher.poll() == ("The session needs you", "Set B to 90")
    state["status"] = None  # server error, for example while it restarts
    assert [watcher.poll() for _ in range(4)] == [None] * 4
    assert watcher.poll()[0] == "Session lost"
    state["status"] = []  # not an object
    assert watcher.poll() is None
    state["status"] = {"state": "running", "item_index": 1}
    assert watcher.poll() is None
    state["current"], state["status"] = None, {"state": "idle"}  # restarted server
    assert watcher.poll()[0] == "Session lost"
    state["current"], state["status"] = "s1", {"state": "running", "item_index": 1}
    assert watcher.poll() is None
    # The finished session is no longer current; the watcher still sees its end.
    state["current"] = None
    state["status"] = {"state": "done", "item_index": 3, "message": "Finished"}
    assert watcher.poll() == ("The session is done", "Finished")
