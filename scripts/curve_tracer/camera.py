"""The optional USB camera: detection, and one shared ffmpeg capture.

ffmpeg runs only while a client wants frames. All clients share one process,
and each client gets the newest frame, so a slow link drops frames and does not
build up a delay.
"""

from __future__ import annotations

import logging
import os
import re
import select
import shutil
import struct
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

_log = logging.getLogger(__name__)

FPS_RANGE = (1, 10)
WIDTH_RANGE = (160, 640)
# The ffmpeg JPEG scale: 2 is the best picture, 31 is the smallest file.
QUALITY_RANGE = (5, 31)
MAX_CLIENTS = 4

_SYSFS = Path("/sys/class/video4linux")
_DEV = Path("/dev")
# The Pi exposes its video codec and image processor as video nodes too.
_NOT_A_CAMERA = re.compile(r"codec|isp|hevc", re.IGNORECASE)

_VIDIOC_QUERYCAP = 0x80685600
_CAP_VIDEO_CAPTURE = 0x00000001
_CAP_DEVICE_CAPS = 0x80000000


@dataclass(frozen=True)
class CameraDevice:
    path: str
    name: str


@dataclass(frozen=True)
class StreamSettings:
    fps: int = 4
    width: int = 480
    quality: int = 24

    @classmethod
    def clamped(cls, fps: int, width: int, quality: int) -> StreamSettings:
        def clamp(value: int, limits: tuple[int, int]) -> int:
            return max(limits[0], min(limits[1], value))

        return cls(clamp(fps, FPS_RANGE), clamp(width, WIDTH_RANGE), clamp(quality, QUALITY_RANGE))


def _can_capture(path: Path) -> bool | None:
    """Whether the node gives video frames, or None when it does not say."""
    try:
        import fcntl

        fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    except ImportError, OSError:
        return None
    try:
        buf = bytearray(104)
        fcntl.ioctl(fd, _VIDIOC_QUERYCAP, buf)
    except OSError:
        return None
    finally:
        os.close(fd)
    caps, device_caps = struct.unpack_from("<II", buf, 84)
    return bool((device_caps if caps & _CAP_DEVICE_CAPS else caps) & _CAP_VIDEO_CAPTURE)


def find_camera(
    sysfs: Path = _SYSFS,
    dev: Path = _DEV,
    can_capture: Callable[[Path], bool | None] = _can_capture,
) -> CameraDevice | None:
    """The first real camera, or None. Never raises."""
    try:
        nodes = sorted(sysfs.glob("video[0-9]*"), key=lambda p: int(p.name[5:]))
    except OSError, ValueError:
        return None
    for node in nodes:
        try:
            name = (node / "name").read_text().strip()
            index = (node / "index").read_text().strip()
        except OSError:
            continue
        path = dev / node.name
        if _NOT_A_CAMERA.search(name) or not path.exists():
            continue
        capture = can_capture(path)
        # A USB camera also has a metadata node, with the same name and index 1.
        if capture or (capture is None and index == "0"):
            return CameraDevice(str(path), name)
    return None


def find_usable_camera() -> CameraDevice | None:
    return find_camera() if shutil.which("ffmpeg") else None


def ffmpeg_command(
    device: CameraDevice, settings: StreamSettings, *, camera_jpeg: bool = True
) -> list[str]:
    return [
        *(["nice", "-n", "15"] if shutil.which("nice") else []),
        *("ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-f", "v4l2"),
        *(["-input_format", "mjpeg"] if camera_jpeg else []),
        *("-video_size", "640x480", "-i", device.path, "-an"),
        *("-vf", f"fps={settings.fps},scale={settings.width}:-2"),
        *("-q:v", str(settings.quality), "-f", "mpjpeg", "-flush_packets", "1", "pipe:1"),
    ]


def _start_ffmpeg(
    device: CameraDevice, settings: StreamSettings, camera_jpeg: bool
) -> subprocess.Popen:
    return subprocess.Popen(  # noqa: S603 - fixed arguments and clamped integers
        ffmpeg_command(device, settings, camera_jpeg=camera_jpeg),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    )


class FrameParser:
    """Splits the ffmpeg `mpjpeg` output into JPEG frames."""

    _MAX_BUFFER = 4_000_000

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, chunk: bytes) -> list[bytes]:
        self._buf += chunk
        frames = []
        while (end := self._buf.find(b"\r\n\r\n")) >= 0:
            match = re.search(rb"content-length:\s*(\d+)", bytes(self._buf[:end]), re.IGNORECASE)
            start = end + 4
            if match is None:
                del self._buf[:start]
                continue
            stop = start + int(match[1])
            if len(self._buf) < stop:
                break
            frames.append(bytes(self._buf[start:stop]))
            del self._buf[:stop]
        if len(self._buf) > self._MAX_BUFFER:
            self._buf.clear()
        return frames


class CameraUnavailable(RuntimeError):
    pass


class CameraBusy(RuntimeError):
    pass


class CameraClient:
    """One viewer. Close it with `CameraHub.close_client`."""

    def __init__(self, seq: int, now: float) -> None:
        self.seq = seq
        self.last_pull = now


class CameraHub:
    def __init__(
        self,
        find: Callable[[], CameraDevice | None] = find_usable_camera,
        start_process: Callable[
            [CameraDevice, StreamSettings, bool], subprocess.Popen
        ] = _start_ffmpeg,
        *,
        linger_s: float = 2.0,
        client_timeout_s: float = 15.0,
        stall_s: float = 10.0,
        backoff_s: float = 1.0,
        max_failures: int = 4,
    ) -> None:
        self._find = find
        self._start_process = start_process
        self._linger_s = linger_s
        self._client_timeout_s = client_timeout_s
        self._stall_s = stall_s
        self._backoff_s = backoff_s
        self._max_failures = max_failures
        self._lock = threading.Lock()
        self._clients: set[CameraClient] = set()
        self._linger_until = 0.0
        self._settings = StreamSettings()
        self._frame = b""
        self._seq = 0
        self._capturing = False
        self._error: str | None = None
        self._camera_jpeg = True
        self._thread: threading.Thread | None = None
        self._stopping = False

    def device(self) -> CameraDevice | None:
        return self._find()

    def status(self) -> dict:
        device = self._find()
        with self._lock:
            return {
                "available": device is not None,
                "device": device.name if device else None,
                "streaming": self._capturing,
                "clients": len(self._clients),
                "fps": self._settings.fps,
                "width": self._settings.width,
                "quality": self._settings.quality,
                "error": self._error,
            }

    def open_client(self, settings: StreamSettings) -> CameraClient:
        """Register a viewer and start the capture when it is the first one.

        A later viewer gets the settings of the running stream."""
        if self._find() is None:
            raise CameraUnavailable("no camera found")
        with self._lock:
            if self._stopping:
                raise CameraUnavailable("the server is stopping")
            if len(self._clients) >= MAX_CLIENTS:
                raise CameraBusy(f"the camera already has {MAX_CLIENTS} viewers")
            if not self._clients:
                self._settings = settings
                self._error = None
            client = CameraClient(self._seq, time.monotonic())
            self._clients.add(client)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="camera", daemon=True)
                self._thread.start()
            return client

    def close_client(self, client: CameraClient) -> None:
        with self._lock:
            self._drop(client)

    def next_frame(self, client: CameraClient) -> bytes | None:
        """The newest frame the client has not seen, or None when there is none yet.

        Raises CameraUnavailable when the hub has closed the client."""
        with self._lock:
            if client not in self._clients:
                raise CameraUnavailable(self._error or "the stream has ended")
            client.last_pull = time.monotonic()
            if client.seq == self._seq:
                return None
            client.seq = self._seq
            return self._frame

    def shutdown(self) -> None:
        with self._lock:
            self._stopping = True
            self._clients.clear()
            thread = self._thread
        if thread is not None:
            thread.join(timeout=5.0)

    def _drop(self, client: CameraClient) -> None:
        if client in self._clients:
            self._clients.remove(client)
            if not self._clients:
                # A page reload reconnects at once: do not restart the camera for it.
                self._linger_until = time.monotonic() + self._linger_s

    def _wanted(self) -> bool:
        """Call with the lock held."""
        now = time.monotonic()
        for client in [c for c in self._clients if now - c.last_pull > self._client_timeout_s]:
            self._drop(client)
        return not self._stopping and (bool(self._clients) or now < self._linger_until)

    def _run(self) -> None:
        failures = 0
        while True:
            with self._lock:
                if not self._wanted():
                    self._thread = None
                    return
                settings = self._settings
            try:
                error, got_frames = self._capture(settings)
            except subprocess.TimeoutExpired:
                # The process may still hold the camera, so a retry is useless.
                _log.warning("camera capture does not stop")
                with self._lock:
                    self._error = "ffmpeg does not stop"
                    self._clients.clear()
                    self._linger_until = 0.0
                continue
            except Exception as exc:  # noqa: BLE001 - a dead thread would hold the slot
                error, got_frames = str(exc), False
            if error is None:
                continue
            failures = 1 if got_frames else failures + 1
            # Some cameras have no JPEG mode: try the other format after a start with no
            # frames. None means that no process started.
            if got_frames is False:
                self._camera_jpeg = not self._camera_jpeg
            _log.warning("camera capture stopped: %s", error)
            with self._lock:
                self._error = error
                if failures >= self._max_failures:
                    self._clients.clear()
                    self._linger_until = 0.0
                    continue
            self._back_off(self._backoff_s * 2 ** (failures - 1))

    def _back_off(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            with self._lock:
                if not self._wanted():
                    return
            time.sleep(0.05)

    def _capture(self, settings: StreamSettings) -> tuple[str | None, bool | None]:
        """Run one process until nobody wants it. Returns (error, got a frame)."""
        device = self._find()
        if device is None:
            return "the camera is not connected", None
        proc = self._start_process(device, settings, self._camera_jpeg)
        parser = FrameParser()
        got_frames = False
        last_frame = time.monotonic()
        try:
            fd = proc.stdout.fileno()
            while True:
                with self._lock:
                    if not self._wanted() or self._settings != settings:
                        return None, got_frames
                if time.monotonic() - last_frame > self._stall_s:
                    return "the camera sends no frames", got_frames
                if not select.select([fd], [], [], 0.2)[0]:
                    continue
                chunk = os.read(fd, 65536)
                if not chunk:
                    return "ffmpeg stopped", got_frames
                for frame in parser.feed(chunk):
                    got_frames = True
                    last_frame = time.monotonic()
                    with self._lock:
                        self._frame = frame
                        self._seq += 1
                        self._capturing = True
                        self._error = None
        finally:
            with self._lock:
                self._capturing = False
            _stop_process(proc)


def _stop_process(proc: subprocess.Popen) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2.0)
    finally:
        proc.stdout.close()
