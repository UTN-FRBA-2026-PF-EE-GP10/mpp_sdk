"""Mount positions of panel B: a name plus an approximate angle, set per rig.

The angle stays the data key (plan blocks, stored curves and sessions). The
name is only what people see.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping
from pathlib import Path

from mpp_sdk._store import _REPO_ROOT

ENV_VAR = "MPP_SDK_POSITIONS_DIR"
MAX_POSITIONS = 12
NAME_MAX_LEN = 30
DEFAULT_POSITIONS: tuple[dict, ...] = (
    {"name": "Perpendicular", "angle": 90},
    {"name": "Medium", "angle": 75},
    {"name": "Full tilt", "angle": 57},
)


def positions_path() -> Path:
    directory = os.environ.get(ENV_VAR) or _REPO_ROOT / "data" / "positions"
    return Path(directory) / "positions.json"


def validate_positions(items: object) -> list[dict]:
    """Return a clean copy of `items`, or raise ValueError."""
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_POSITIONS:
        raise ValueError(f"give 1 to {MAX_POSITIONS} positions")
    out: list[dict] = []
    for item in items:
        if not isinstance(item, Mapping):
            raise ValueError("each position needs a name and an angle")
        name, angle = item.get("name"), item.get("angle")
        name = name.strip() if isinstance(name, str) else ""
        if not name or len(name) > NAME_MAX_LEN or not name.isprintable():
            raise ValueError(f"each name must have 1 to {NAME_MAX_LEN} characters")
        if type(angle) is not int or not 0 <= angle <= 90:
            raise ValueError("each angle must be a whole number from 0 to 90")
        if any(p["name"].casefold() == name.casefold() for p in out):
            raise ValueError(f"the name {name!r} is used twice")
        if any(p["angle"] == angle for p in out):
            raise ValueError(f"the angle {angle} is used twice")
        out.append({"name": name, "angle": angle})
    return out


def load_positions() -> tuple[list[dict], str | None]:
    """The saved positions and None, or the defaults and why the file is not used."""
    path = positions_path()
    try:
        return validate_positions(json.loads(path.read_text(encoding="utf-8"))), None
    except FileNotFoundError:
        error = None
    except (OSError, ValueError, RecursionError) as e:
        error = f"The saved mount positions cannot be read, the defaults are used: {e}"
    return [dict(p) for p in DEFAULT_POSITIONS], error


def save_positions(items: object) -> list[dict]:
    clean = validate_positions(items)
    path = positions_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(clean, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return clean


def position_name(angle: int | None, positions: Iterable[Mapping] | None) -> str | None:
    return next((p["name"] for p in positions or () if p["angle"] == angle), None)


def angle_text(angle: int, positions: Iterable[Mapping] | None) -> str:
    """`Medium (about 75 degrees)`, or `75 degrees` for an angle with no name."""
    name = position_name(angle, positions)
    return f"{name} (about {angle} degrees)" if name else f"{angle} degrees"
