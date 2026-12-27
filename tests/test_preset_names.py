"""Presets named by condition: old ids, and the two-peak angle of another rig."""

import hashlib
import json
import re

import pytest

from mpp_sdk.sessions.protocol import (
    PROTOCOL_ALIASES,
    get_protocol,
    plan_session,
    session_title,
)
from scripts import bench

# Digest of each plan with seed 1, taken before the presets were renamed.
_BEFORE = {
    "one-hour": "38ed493ae36d8997",
    "one-hour-57": "9d895a61fe723855",
    "comparison": "8b8c3eb3b831b336",
    "comparison-57": "cb1dca12a56c46aa",
    "comparison-recall": "f55990aeb91cb315",
    "comparison-recall-57": "569df49628425957",
    "rehearsal-57": "f08311a9bc40ec8a",
    "recall": "580067327b970dc5",
    "recall-new-57": "843a9196dc1ab065",
    "replication-57": "08ba43d2fbad2923",
    "aee-v2-57": "da0b8018b4738717",
}
_KEYS = (
    "id",
    "name",
    "block",
    "b_angle",
    "algorithm",
    "initial_duty",
    "seed",
    "curve_ref",
    "text",
)


def _digest(plan) -> str:
    rows = [[i.to_dict().get(k) for k in _KEYS] for i in plan.items]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]


@pytest.mark.parametrize("old_id", _BEFORE)
def test_default_angle_keeps_the_old_plan(old_id):
    protocol = get_protocol(old_id)
    assert protocol.id == PROTOCOL_ALIASES.get(old_id, old_id)
    for angle in (None, 57):
        assert _digest(plan_session(protocol, seed=1, two_peak_angle=angle)) == _BEFORE[old_id]
        assert session_title(protocol, angle) == protocol.title


@pytest.mark.parametrize("old_id", _BEFORE)
def test_other_angle_is_in_ids_labels_and_title(old_id):
    protocol = get_protocol(old_id)
    plan = plan_session(protocol, seed=1, two_peak_angle=50)
    assert {i.b_angle for i in plan.items if i.kind != "operator"} <= {50, 90}
    old = re.compile(r"(b|dyn|rec|new)57|57 degrees")
    assert not any(old.search(f"{i.id} {i.name} {i.block} {i.text}") for i in plan.items)
    title = session_title(protocol, 50)
    assert "50 degrees" in title and "57" not in title


@pytest.mark.parametrize(
    ("protocol_id", "angle"),
    [("two-panel-static", 50), ("two-panel-angles-passes", 50), ("replication", 90)],
)
def test_two_peak_angle_is_refused(protocol_id, angle):
    with pytest.raises(ValueError):
        plan_session(get_protocol(protocol_id), seed=1, two_peak_angle=angle)


def test_bench_has_the_same_aliases():
    assert bench.PROTOCOL_ALIASES == PROTOCOL_ALIASES
