"""Mount positions of panel B: read and replace the list of this rig."""

from __future__ import annotations

import logging
import threading

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from mpp_sdk.sessions import positions as mount

_log = logging.getLogger(__name__)


class _Position(BaseModel):
    name: str
    angle: int


class _PositionsRequest(BaseModel):
    positions: list[_Position]


def register_position_routes(app: FastAPI, patch_lock: threading.Lock) -> None:
    @app.get("/api/positions")
    def get_positions() -> dict:
        items, error = mount.load_positions()
        if error:
            _log.warning(error)
        return {"positions": items, "error": error}

    @app.put("/api/positions")
    def put_positions(body: _PositionsRequest) -> dict:
        with patch_lock:
            try:
                items = mount.save_positions([p.model_dump() for p in body.positions])
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
            except OSError as e:
                raise HTTPException(status_code=500, detail=f"could not save: {e}") from e
        return {"positions": items, "error": None}
