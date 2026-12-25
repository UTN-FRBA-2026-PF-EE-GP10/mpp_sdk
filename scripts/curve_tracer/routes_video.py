"""Live video of the bench from an optional USB camera."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from scripts.curve_tracer.camera import (
    CameraBusy,
    CameraClient,
    CameraHub,
    CameraUnavailable,
    StreamSettings,
)

_BOUNDARY = "frame"
_NO_STORE = {"Cache-Control": "no-store"}
_FRAME_POLL_S = 0.05
_DISCONNECT_CHECK_S = 0.5
_SNAPSHOT_TIMEOUT_S = 8.0
# The first frames of a cold camera are dark: the exposure is not set yet.
_SNAPSHOT_SKIP = 3


class _CameraStream(StreamingResponse):
    """Releases the viewer however the response ends.

    An async generator that is cancelled in a send is not closed at once, so a
    `finally` inside it could leave the camera on."""

    def __init__(
        self, hub: CameraHub, client: CameraClient, request: Request, plain: bool = False
    ) -> None:
        # WebKit handles the multipart type itself and gives a `fetch` no data. The page
        # splits the parts itself, so it asks for the same bytes as a plain stream.
        super().__init__(
            _parts(hub, client, request),
            media_type="application/octet-stream"
            if plain
            else f"multipart/x-mixed-replace; boundary={_BOUNDARY}",
            headers={**_NO_STORE, "X-Content-Type-Options": "nosniff"},
        )
        self._release = lambda: hub.close_client(client)

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._release()


async def _parts(hub: CameraHub, client: CameraClient, request: Request) -> AsyncIterator[bytes]:
    next_check = 0.0
    while True:
        # With no frames there is no send that fails, so ask for the disconnect.
        if time.monotonic() >= next_check:
            if await request.is_disconnected():
                return
            next_check = time.monotonic() + _DISCONNECT_CHECK_S
        try:
            frame = hub.next_frame(client)
        except CameraUnavailable:
            return
        if frame is None:
            await asyncio.sleep(_FRAME_POLL_S)
            continue
        head = f"--{_BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(frame)}\r\n\r\n"
        yield head.encode() + frame + b"\r\n"


def _open(hub: CameraHub, request: Request, settings: StreamSettings) -> CameraClient:
    # Another web site must not be able to switch the camera on with an <img> tag.
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(status_code=403, detail="cross-site request refused")
    try:
        return hub.open_client(settings)
    except CameraUnavailable as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CameraBusy as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def register_video_routes(app: FastAPI, hub: CameraHub) -> None:
    default = StreamSettings()

    @app.get("/api/video/status")
    def get_video_status() -> dict:
        return hub.status()

    @app.get("/api/video/stream")
    def get_video_stream(
        request: Request,
        fps: int = default.fps,
        width: int = default.width,
        quality: int = default.quality,
        plain: bool = False,
    ) -> Response:
        """Multipart MJPEG. Out-of-range values are clamped."""
        client = _open(hub, request, StreamSettings.clamped(fps, width, quality))
        return _CameraStream(hub, client, request, plain)

    @app.get("/api/video/snapshot")
    def get_video_snapshot(request: Request, width: int = 480, quality: int = 12) -> Response:
        """One JPEG. A running stream gives its own frame and settings."""
        warm = hub.status()["streaming"]
        client = _open(hub, request, StreamSettings.clamped(5, width, quality))
        skip = 0 if warm else _SNAPSHOT_SKIP
        try:
            deadline = time.monotonic() + _SNAPSHOT_TIMEOUT_S
            while time.monotonic() < deadline:
                frame = hub.next_frame(client)
                if frame is None:
                    time.sleep(_FRAME_POLL_S)
                elif skip:
                    skip -= 1
                else:
                    return Response(frame, media_type="image/jpeg", headers=_NO_STORE)
        except CameraUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        finally:
            hub.close_client(client)
        raise HTTPException(status_code=504, detail="the camera sent no picture")
