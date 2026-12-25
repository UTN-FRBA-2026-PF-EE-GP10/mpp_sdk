"""Mount positions of panel B: storage, API and the names that people see."""

from __future__ import annotations

import queue
from datetime import UTC, datetime

import pytest

from mpp_sdk.reports import passes as ps
from mpp_sdk.sessions import get_protocol, plan_session, positions
from mpp_sdk.sessions.record import SessionRecord


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv(positions.ENV_VAR, str(tmp_path))
    return tmp_path


def test_defaults_when_the_file_is_missing():
    items, error = positions.load_positions()
    assert error is None
    assert [(p["name"], p["angle"]) for p in items] == [
        ("Perpendicular", 90),
        ("Medium", 75),
        ("Full tilt", 57),
    ]


def test_saved_positions_are_read_back():
    positions.save_positions([{"name": " Low ", "angle": 33}])
    assert positions.load_positions() == ([{"name": "Low", "angle": 33}], None)


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"name": f"p{i}", "angle": i} for i in range(13)],
        [{"name": " ", "angle": 1}],
        [{"name": "x" * 31, "angle": 1}],
        [{"name": "a", "angle": 91}],
        [{"name": "a", "angle": 1.5}],
        [{"name": "a", "angle": 1}, {"name": "A", "angle": 2}],
        [{"name": "a", "angle": 1}, {"name": "b", "angle": 1}],
    ],
)
def test_bad_lists_are_refused(items):
    with pytest.raises(ValueError):
        positions.save_positions(items)


@pytest.mark.parametrize("text", ["{", '{"a": 1}', "[1]", "[" * 100000])
def test_a_corrupt_file_gives_the_defaults_and_says_so(data_dir, text):
    (data_dir / "positions.json").write_text(text)
    items, error = positions.load_positions()
    assert len(items) == 3 and error


def test_names_in_the_operator_step_and_the_report():
    rig = [{"name": "Medium", "angle": 75}]
    plan = plan_session(
        get_protocol("two-panel-angles-passes"), seed=1, b_angles=(75, 40), positions=rig
    )
    texts = [i.text for i in plan.items if i.kind == "operator"]
    assert texts == [
        "Set panel B to Medium (about 75 degrees), then press Continue. The lamp is off.",
        "Set panel B to 40 degrees, then press Continue. The lamp is off.",
    ]
    assert ps.block_title("b75", rig) == "panel B at Medium (about 75 degrees)"
    assert ps.block_title("b40", rig) == "panel B at 40 degrees"


def test_session_record_keeps_the_names_and_old_records_load():
    now = datetime.now(UTC)
    record = SessionRecord("i", "t", "x", 1, "full", now, now, {}, ())
    assert SessionRecord.from_dict(record.to_dict()).positions is None
    named = [{"name": "Low", "angle": 33}]
    record = SessionRecord("i", "t", "x", 1, "full", now, now, {}, (), positions=named)
    assert SessionRecord.from_dict(record.to_dict()).positions == named


def test_api(data_dir):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from scripts.curve_tracer_server import _ConfigCache, _SweepCache, create_app

    app = create_app(_SweepCache(), queue.Queue(), config_cache=_ConfigCache())
    client = TestClient(app)
    assert client.get("/api/positions").json()["positions"][0]["name"] == "Perpendicular"
    body = {"positions": [{"name": "Low", "angle": 33}]}
    assert client.put("/api/positions", json=body).status_code == 200
    assert client.get("/api/positions").json() == {**body, "error": None}
    bad = {"positions": [{"name": "Low", "angle": 99}]}
    assert client.put("/api/positions", json=bad).status_code == 400
    (data_dir / "positions.json").write_text("{")
    assert client.get("/api/positions").json()["error"]
