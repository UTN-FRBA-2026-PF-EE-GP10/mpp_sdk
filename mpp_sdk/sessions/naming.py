"""One naming scheme for the records of an automatic session.

Every curve and run of a session gets the same prefix (date, start time and
panel setup), then the plan item name. Records of one session then sort
together in any list and folder. A readable text for people goes in the
record's `title`, so the page never has to show the raw id.

Plain stdlib only. Pure functions, no I/O.
"""

from __future__ import annotations

import re
from datetime import datetime

from mpp_sdk.io.dimmer import lamp_power_fraction

from .protocol import Plan, PlanItem, algorithm_token

# `RecordStore.slug` cuts a label at 40 characters. A longer record label
# would lose its tail there, and two records could end up with the same stem.
LABEL_MAX_LEN = 40
_SAFE = re.compile(r"[a-z0-9][a-z0-9_-]*")
_REPEAT = re.compile(r"-r(\d+)$")

_SETUP = {"single-panel": "1p"}
_SETUP_DEFAULT = "2p"

_ALGORITHMS = {
    "P&O": "Perturb & Observe",
    "InCond": "Incremental Conductance",
    "Fuzzy": "Fuzzy logic",
    "Scan&Track": "Scan and Track",
    "PSO": "Particle Swarm",
    "Adaptive P&O": "Adaptive Perturb & Observe",
    "AEE": "Ant explore-exploit",
    "AEE no memory": "Ant explore-exploit without memory",
    "AEE v2": "Ant explore-exploit, version 2",
    "Probe&Track": "Probe and track",
}


def algorithm_tokens() -> list[str]:
    """Label tokens of every named tracker. The export scan allows only these."""
    return sorted({algorithm_token(name) for name in _ALGORITHMS})


def session_prefix(protocol_id: str, created_at: datetime) -> str:
    """For example `20261129-1423-2p`: date, start time, panel setup.
    The start time keeps two sessions of one day and setup apart."""
    setup = _SETUP.get(protocol_id, _SETUP_DEFAULT)
    return f"{created_at:%Y%m%d-%H%M}-{setup}"


def record_label(prefix: str, item: PlanItem) -> str:
    """Id-safe label of the record of one plan item, for example
    `20261129-1423-2p-po-b45-d035-r2`."""
    label = f"{prefix}-{item.name}"
    if not _SAFE.fullmatch(label):
        raise ValueError(f"unsafe record label {label!r}")
    if len(label) > LABEL_MAX_LEN:
        raise ValueError(f"record label {label!r} is longer than {LABEL_MAX_LEN} characters")
    return label


def _percent(alpha_deg: float) -> str:
    return f"{round(lamp_power_fraction(alpha_deg) * 100):d} %"


def _repeat_of(item: PlanItem) -> int | None:
    m = _REPEAT.search(item.name)
    return int(m.group(1)) if m else None


def readable_text(item: PlanItem, plan: Plan) -> str:
    """Plain words for one plan item, for example
    `Perturb & Observe, panel B at 45 degrees, start duty 0.35, run 2 of 5, lamp 60 %`."""
    parts: list[str] = []
    block = item.block
    same_block = (i for i in plan.items if i.kind == "run" and i.block == block)
    siblings = [i for i in same_block if i.algorithm == item.algorithm]
    if item.kind == "sweep":
        when = "before" if "-before" in item.name else "after"
        if when == "after" and item.pass_no is not None:
            parts.append(f"Reference curve after pass {item.pass_no}")
        else:
            parts.append(f"Reference curve {when} the runs")
    elif item.kind == "run":
        parts.append(_ALGORITHMS.get(item.algorithm or "", item.algorithm or "Run"))
    else:
        parts.append("Operator step")
    if block.startswith("b") and block[1:].isdigit():
        parts.append(f"panel B at {block[1:]} degrees")
    elif block.startswith("dyn"):
        if block != "dyn":
            parts.append(f"panel B at {block[3:]} degrees")
        parts.append("dynamic lamp")
    elif block.startswith("rec"):
        parts.append(f"panel B at {block[3:]} degrees")
        parts.append("recall test")
    elif block.startswith("new"):
        parts.append(f"panel B at {block[3:]} degrees")
        parts.append("new levels test")
    # One start duty is the same in every run of the algorithm, so it says
    # little. It is shown only when the plan uses more than one.
    if (
        item.kind == "run"
        and item.initial_duty is not None
        and len({i.initial_duty for i in siblings}) > 1
    ):
        parts.append(f"start duty {item.initial_duty:g}")
    repeat = _repeat_of(item)
    if item.kind == "run" and repeat is not None:
        total = max((_repeat_of(i) or 0 for i in siblings), default=repeat)
        parts.append(f"run {repeat} of {total}")
    if item.lamp_profile:
        levels = ", ".join(_percent(p["alpha_deg"]) for p in item.lamp_profile)
        parts.append(f"lamp {levels}")
    elif item.lamp and item.lamp.get("alpha_deg") is not None:
        parts.append(f"lamp {_percent(item.lamp['alpha_deg'])}")
    return ", ".join(parts)


__all__ = ["LABEL_MAX_LEN", "readable_text", "record_label", "session_prefix"]
