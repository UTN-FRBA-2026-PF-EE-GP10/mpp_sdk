import json
import re
from pathlib import Path

import pytest

from mpp_sdk.io.dimmer import alpha_for_power, lamp_power_fraction
from mpp_sdk.sessions import Plan, get_protocol, plan_session
from mpp_sdk.sessions import protocol as proto

ROOT = Path(__file__).resolve().parent.parent
DYN = get_protocol("two-panel-dynamic")
FULL = get_protocol("two-panel-full")
BASE = {"alpha_deg": 60}


def _runs(plan, block=None):
    return [i for i in plan.items if i.kind == "run" and (block is None or i.block == block)]


def test_counts_and_lamp_required():
    plan = plan_session(DYN, seed=1, lamp=BASE)
    assert plan.counts() == {"sweep": 6, "run": 15, "operator": 1}
    full = plan_session(FULL, seed=1, lamp=BASE)
    assert full.counts() == {"sweep": 10, "run": 120, "operator": 2}
    assert [len(_runs(full, b)) for b in ("b90", "dyn", "b45")] == [55, 15, 50]
    with pytest.raises(ValueError, match="needs a lamp"):
        plan_session(DYN, seed=1)
    with pytest.raises(ValueError, match="needs a lamp"):
        plan_session(FULL, seed=1)


def test_profile_values():
    run = _runs(plan_session(DYN, seed=1, lamp=BASE))[0]
    base_p = lamp_power_fraction(60)
    prof = run.lamp_profile
    assert [p["start_s"] for p in prof] == [0.0, 20.0, 40.0, 60.0]
    assert run.duration_s == 80.0 == sum(p["duration_s"] for p in prof)
    assert [round(p["power"] / base_p, 6) for p in prof] == [1.0, 0.6, 0.3, 1.0]
    assert prof[0]["alpha_deg"] == prof[3]["alpha_deg"] == 60
    assert prof[1]["alpha_deg"] == pytest.approx(alpha_for_power(0.6 * base_p))
    assert all(0 <= p["alpha_deg"] < 180 for p in prof)


def test_curve_refs_and_operator():
    plan = plan_session(DYN, seed=1, lamp={"power": 0.8})
    pos = {i.id: n for n, i in enumerate(plan.items)}
    for run in _runs(plan):
        assert run.initial_duty == 0.5
        assert run.curve_ref == run.lamp_profile[0]["curve_ref"]
        for p, tag in zip(run.lamp_profile, ("l100", "l060", "l030", "l100"), strict=True):
            sw = plan.items[pos[p["curve_ref"]]]
            assert sw.kind == "sweep" and pos[sw.id] < pos[run.id]
            assert sw.id.endswith(tag)
            assert sw.lamp["alpha_deg"] == p["alpha_deg"]
    assert [i.id for i in plan.items if i.kind == "operator"] == ["b90-operator"]
    full = plan_session(FULL, seed=1, lamp=BASE)
    assert [i.id for i in full.items if i.kind == "operator"] == [
        "b90-operator",
        "b45-operator",
    ]


def test_full_labels_safe_json_and_seed():
    plan = plan_session(FULL, seed=4, lamp=BASE)
    names = [i.name for i in plan.items]
    assert len(set(names)) == len(names)
    text = (ROOT / "scripts/curve_tracer/limits.py").read_text()
    pat = re.compile(re.search(r'_RUN_ID_RE = re.compile\(r"([^"]+)"', text).group(1))
    assert all(pat.match(n) for n in names)
    assert Plan.from_dict(json.loads(json.dumps(plan.to_dict()))) == plan
    assert plan == plan_session(FULL, seed=4, lamp=BASE)
    assert plan != plan_session(FULL, seed=5, lamp=BASE)


def _dyn(plateau):
    sc = proto.Scenario(
        "S3",
        "d",
        (proto.AlgoPlan("P&O", (0.5,), 1),),
        plateau * 4,
        proto.S3_FRACTIONS,
        plateau,
    )
    return proto.Protocol("d", "d", 1, (), (proto.Block(90, sc),))


def test_lamp_limit_boundary():
    # run on-time = 4 * plateau + 3 s warm-up + 5 s margin, limit 110 s
    assert plan_session(_dyn(25.5), seed=1, lamp=BASE).lamp_problems() == []
    assert plan_session(_dyn(25.6), seed=1, lamp=BASE).lamp_problems()
    assert plan_session(DYN, seed=1, lamp=BASE).lamp_problems() == []


def test_bad_inputs_and_constants():
    with pytest.raises(ValueError):
        plan_session(DYN, seed=1, lamp={"alpha_deg": 180})
    assert proto.S3_FRACTIONS == (1.0, 0.6, 0.3, 1.0)
    assert proto.S3_PLATEAU_S == 20.0 and proto.S3_REPEATS == 3
    with pytest.raises(ValueError):
        proto.Scenario("S", "s", (), 50.0, (1.0, 0.5), 20.0)
