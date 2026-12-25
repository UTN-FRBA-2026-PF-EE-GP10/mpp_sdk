"""The bench camera: detection, the shared capture and the /api/video routes."""

from __future__ import annotations

import contextlib
import os
import queue
import socket
import subprocess
import threading
import time
import urllib.request

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from scripts.curve_tracer.cache import _SweepCache  # noqa: E402
from scripts.curve_tracer.camera import (  # noqa: E402
    MAX_CLIENTS,
    CameraBusy,
    CameraDevice,
    CameraHub,
    CameraUnavailable,
    FrameParser,
    StreamSettings,
    ffmpeg_command,
    find_camera,
)
from scripts.curve_tracer_server import create_app  # noqa: E402

DEVICE = CameraDevice("/dev/video0", "Web Cam")
JPEG = b"\xff\xd8 fake \r\n\r\n picture \xff\xd9"


def _part(jpeg: bytes = JPEG) -> bytes:
    head = f"--ffmpeg\r\nContent-type: image/jpeg\r\nContent-length: {len(jpeg)}\r\n\r\n"
    return head.encode() + jpeg + b"\r\n"


class FakeProcess:
    """Writes frames to a pipe until it is stopped. `frames=0` ends at once."""

    def __init__(self, frames: int | None = None) -> None:
        read_fd, self._write_fd = os.pipe()
        self.stdout = os.fdopen(read_fd, "rb", buffering=0)
        self._stop = threading.Event()
        self._frames = frames
        self._thread = threading.Thread(target=self._write, daemon=True)
        self._thread.start()

    def _write(self) -> None:
        sent = 0
        # The reader can close the pipe first, as when the camera drops a process.
        with contextlib.suppress(BrokenPipeError):
            while not self._stop.is_set() and (self._frames is None or sent < self._frames):
                os.write(self._write_fd, _part())
                sent += 1
                time.sleep(0.01)
        os.close(self._write_fd)

    @property
    def alive(self) -> bool:
        return not self._stop.is_set()

    def terminate(self) -> None:
        self._stop.set()

    kill = terminate

    def wait(self, timeout: float | None = None) -> int:
        self._thread.join(timeout)
        return 0


class Factory:
    def __init__(self, frames: int | None = None) -> None:
        self.frames = frames
        self.started: list[FakeProcess] = []
        self.calls: list[tuple[StreamSettings, bool]] = []

    def __call__(self, _device, settings, camera_jpeg) -> FakeProcess:
        self.calls.append((settings, camera_jpeg))
        self.started.append(FakeProcess(self.frames))
        return self.started[-1]

    @property
    def alive(self) -> int:
        return sum(p.alive for p in self.started)


def _until(condition, timeout: float = 5.0) -> None:
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


@pytest.fixture
def factory() -> Factory:
    return Factory()


@pytest.fixture
def hub(factory):
    hub = CameraHub(lambda: DEVICE, factory, linger_s=0.1, backoff_s=0.01)
    yield hub
    hub.shutdown()


# -- detection --------------------------------------------------------------


def _node(tmp_path, number: int, name: str, index: int = 0) -> None:
    node = tmp_path / "sys" / f"video{number}"
    node.mkdir(parents=True)
    (node / "name").write_text(name + "\n")
    (node / "index").write_text(f"{index}\n")
    (tmp_path / "dev").mkdir(exist_ok=True)
    (tmp_path / "dev" / f"video{number}").touch()


def _find(tmp_path, can_capture=lambda _path: None) -> CameraDevice | None:
    return find_camera(tmp_path / "sys", tmp_path / "dev", can_capture)


def test_finds_the_usb_camera_between_the_codec_nodes(tmp_path):
    _node(tmp_path, 10, "bcm2835-codec-decode")
    _node(tmp_path, 13, "bcm2835-isp-output0")
    _node(tmp_path, 19, "rpi-hevc-dec")
    _node(tmp_path, 21, "USB Web Cam", index=1)
    _node(tmp_path, 20, "USB Web Cam")
    found = _find(tmp_path)
    assert found == CameraDevice(str(tmp_path / "dev" / "video20"), "USB Web Cam")


def test_codec_nodes_alone_are_not_a_camera(tmp_path):
    _node(tmp_path, 10, "bcm2835-codec-decode")
    _node(tmp_path, 13, "bcm2835-isp-capture0")
    assert _find(tmp_path, lambda _path: True) is None


def test_the_reported_capability_wins_over_the_index(tmp_path):
    _node(tmp_path, 0, "Cam", index=0)
    _node(tmp_path, 1, "Cam", index=1)
    found = _find(tmp_path, lambda path: path.name == "video1")
    assert found is not None and found.path.endswith("video1")


def test_no_video_devices_and_a_missing_dev_node(tmp_path):
    assert _find(tmp_path) is None
    _node(tmp_path, 0, "Cam")
    (tmp_path / "dev" / "video0").unlink()
    assert _find(tmp_path) is None


# -- frames and settings ----------------------------------------------------


def test_parser_joins_split_chunks_and_keeps_blank_lines_in_a_picture():
    parser = FrameParser()
    data = _part() + _part(b"second")
    frames = [f for i in range(0, len(data), 7) for f in parser.feed(data[i : i + 7])]
    assert frames == [JPEG, b"second"]


def test_settings_are_clamped_and_reach_ffmpeg():
    assert StreamSettings.clamped(99, 5000, 1) == StreamSettings(10, 640, 5)
    assert StreamSettings.clamped(0, 0, 99) == StreamSettings(1, 160, 31)
    command = ffmpeg_command(DEVICE, StreamSettings(3, 320, 20))
    assert "fps=3,scale=320:-2" in command
    assert command[command.index("-i") + 1] == "/dev/video0"


# -- lifecycle --------------------------------------------------------------


def test_capture_runs_only_while_a_client_is_connected(hub, factory):
    assert factory.started == []
    first = hub.open_client(StreamSettings())
    second = hub.open_client(StreamSettings(fps=9))
    _until(lambda: hub.next_frame(first) == JPEG)
    _until(lambda: hub.next_frame(second) == JPEG)
    assert len(factory.started) == 1
    assert hub.status()["clients"] == 2
    assert hub.status()["fps"] == StreamSettings().fps

    hub.close_client(first)
    time.sleep(0.3)
    assert factory.alive == 1

    hub.close_client(second)
    _until(lambda: factory.alive == 0)
    _until(lambda: not hub.status()["streaming"])

    again = hub.open_client(StreamSettings())
    _until(lambda: hub.next_frame(again) == JPEG)
    assert len(factory.started) == 2


def test_a_quick_reconnect_keeps_the_process(factory):
    hub = CameraHub(lambda: DEVICE, factory, linger_s=5.0)
    first = hub.open_client(StreamSettings())
    _until(lambda: hub.next_frame(first))
    hub.close_client(first)
    second = hub.open_client(StreamSettings())
    _until(lambda: hub.next_frame(second))
    assert len(factory.started) == 1
    hub.shutdown()
    assert factory.alive == 0


def test_a_client_that_stops_reading_is_dropped(factory):
    hub = CameraHub(lambda: DEVICE, factory, linger_s=0.0, client_timeout_s=0.2)
    client = hub.open_client(StreamSettings())
    _until(lambda: factory.started and factory.alive == 0)
    with pytest.raises(CameraUnavailable):
        hub.next_frame(client)


def test_restarts_after_a_failure_then_gives_up():
    factory = Factory(frames=0)
    hub = CameraHub(lambda: DEVICE, factory, backoff_s=0.01, max_failures=3)
    client = hub.open_client(StreamSettings())
    _until(lambda: hub.status()["clients"] == 0)
    assert len(factory.started) == 3
    # The second try does not force the JPEG mode of the camera.
    assert [jpeg for _, jpeg in factory.calls] == [True, False, True]
    assert hub.status()["error"] == "ffmpeg stopped"
    with pytest.raises(CameraUnavailable):
        hub.next_frame(client)


def test_restarts_when_a_working_capture_ends():
    factory = Factory(frames=2)
    hub = CameraHub(lambda: DEVICE, factory, backoff_s=0.01, max_failures=2)
    client = hub.open_client(StreamSettings())
    _until(lambda: len(factory.started) >= 4)
    hub.next_frame(client)
    hub.shutdown()


def test_keeps_the_format_that_delivered_frames():
    plan = [0, 2, 2, 0]  # frames of each start; later starts give none
    calls: list[bool] = []

    def factory(_device, _settings, camera_jpeg):
        calls.append(camera_jpeg)
        return FakeProcess(plan[len(calls) - 1] if len(calls) <= len(plan) else 0)

    hub = CameraHub(lambda: DEVICE, factory, backoff_s=0.01, max_failures=3)
    hub.open_client(StreamSettings())
    _until(lambda: hub.status()["clients"] == 0)
    hub.shutdown()
    assert calls[:5] == [True, False, False, False, True]


class UnstoppableProcess(FakeProcess):
    def __init__(self) -> None:
        super().__init__()
        self.release = threading.Event()

    def terminate(self) -> None:
        pass

    kill = terminate

    def wait(self, timeout: float | None = None) -> int:
        if timeout is None:
            self.release.wait()
            return 0
        raise subprocess.TimeoutExpired("ffmpeg", timeout)


def test_a_process_that_does_not_die_frees_the_viewer_slots():
    proc = UnstoppableProcess()
    hub = CameraHub(lambda: DEVICE, lambda *_: proc, linger_s=0.0, client_timeout_s=0.1)
    hub.open_client(StreamSettings())
    try:
        _until(lambda: hub.status()["error"] == "ffmpeg does not stop", timeout=3.0)
        assert hub.status()["clients"] == 0
    finally:
        proc.release.set()
        proc._stop.set()
        hub.shutdown()


def test_a_process_with_no_frames_is_replaced():
    started = []

    def silent(*_args):
        proc = FakeProcess(0)
        proc.stdout.close()
        read_fd, write_fd = os.pipe()
        proc.stdout = os.fdopen(read_fd, "rb", buffering=0)
        started.append((proc, write_fd))
        return proc

    hub = CameraHub(lambda: DEVICE, silent, stall_s=0.1, backoff_s=0.01, max_failures=2)
    hub.open_client(StreamSettings())
    _until(lambda: hub.status()["error"] == "the camera sends no frames" and len(started) == 2)
    hub.shutdown()
    for _, fd in started:
        os.close(fd)


def test_limits_and_shutdown(hub, factory):
    for _ in range(MAX_CLIENTS):
        hub.open_client(StreamSettings())
    with pytest.raises(CameraBusy):
        hub.open_client(StreamSettings())
    hub.shutdown()
    assert factory.alive == 0
    with pytest.raises(CameraUnavailable):
        hub.open_client(StreamSettings())


# -- routes -----------------------------------------------------------------


def _app(hub: CameraHub | None = None, **kwargs):
    return create_app(_SweepCache(), queue.Queue(), camera=hub, **kwargs)


def test_routes_without_a_camera():
    client = TestClient(_app(CameraHub(lambda: None)))
    assert client.get("/api/video/status").json()["available"] is False
    assert client.get("/api/video/stream").status_code == 404
    assert client.get("/api/video/snapshot").status_code == 404


def test_demo_mode_never_uses_a_camera():
    client = TestClient(_app(demo=True))
    assert client.get("/api/video/status").json()["available"] is False


def test_snapshot_gives_one_picture_and_stops_the_camera(hub, factory):
    client = TestClient(_app(hub))
    response = client.get("/api/video/snapshot")
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content == JPEG
    _until(lambda: factory.alive == 0)


def test_another_site_cannot_start_the_camera(hub, factory):
    client = TestClient(_app(hub))
    response = client.get("/api/video/stream", headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403
    assert factory.started == []


@pytest.fixture
def served(hub):
    """A real server: a disconnect does not reach the app through TestClient."""
    uvicorn = pytest.importorskip("uvicorn")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(
        _app(hub), host="127.0.0.1", port=port, log_level="error", timeout_graceful_shutdown=1
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _until(lambda: server.started)
    yield f"http://127.0.0.1:{port}", server, thread
    server.should_exit = True
    thread.join(10)


def test_stream_over_http_stops_the_camera_on_disconnect(served, hub, factory):
    base, _, _ = served
    response = urllib.request.urlopen(f"{base}/api/video/stream?fps=2", timeout=5)
    assert "multipart/x-mixed-replace" in response.headers["content-type"]
    assert JPEG in response.read(400)
    assert hub.status()["clients"] == 1
    assert factory.calls[0][0].fps == 2
    response.close()
    _until(lambda: hub.status()["clients"] == 0)
    _until(lambda: factory.alive == 0)


def test_plain_stream_has_the_same_parts_without_the_multipart_type(served):
    base, *_ = served
    with urllib.request.urlopen(f"{base}/api/video/stream?plain=1", timeout=5) as response:
        assert response.headers["content-type"] == "application/octet-stream"
        assert response.read(7) == b"--frame"


def test_server_stops_with_an_open_stream(served, factory):
    base, server, thread = served
    response = urllib.request.urlopen(f"{base}/api/video/stream", timeout=5)
    response.read(100)
    server.should_exit = True
    thread.join(8)
    assert not thread.is_alive()
    assert factory.alive == 0
    response.close()
