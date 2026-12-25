"""The plain-words summary, on simulated runs of the real algorithms."""

from __future__ import annotations

import json
from dataclasses import replace

import numpy as np
import pytest

from mpp_sdk.reports import campaign as camp
from mpp_sdk.reports import plain
from tests import dynamic_session, one_hour_session, passes_session

LOCAL = ("P&O", "InCond", "Fuzzy")
GLOBAL = ("Scan&Track", "PSO")


@pytest.fixture(scope="module")
def one_hour():
    return one_hour_session.build()


@pytest.fixture(scope="module")
def scenarios(one_hour):
    out = plain.summarise(*one_hour)
    json.dumps(out, allow_nan=False)  # it is an API answer
    return {s["title"]: s for s in out["scenarios"]}


def _rows(scenario):
    return {r["algorithm"]: r for r in scenario["algorithms"]}


def _scenario(scenarios, start):
    return next(s for title, s in scenarios.items() if title.startswith(start))


def test_two_peaks_give_a_reason_and_not_a_time(scenarios):
    s = _scenario(scenarios, "Panel B at 57")
    assert s["peaks"] == 2
    rows = _rows(s)
    for name in LOCAL:
        assert rows[name]["time_s"] is None and rows[name]["reached"] == 0
        assert rows[name]["outcomes"]["local peak"] == 3
        assert "stuck on a local peak near 13 V in 3 of 3 runs" in rows[name]["outcome_text"]
        assert rows[name]["kept_pct"]["max"] < 70
    for name in GLOBAL:
        assert rows[name]["reached"] == 3 and rows[name]["fastest"] and rows[name]["strongest"]
        assert rows[name]["time_s"]["median"] > 1.5  # the scan passes the peak before that
    assert "stopped on a lower peak" in s["headline"]


def test_time_is_split_by_start_duty(scenarios):
    s = _scenario(scenarios, "Panel B at 90")
    rows = _rows(s)
    for name in LOCAL:
        duty = rows[name]["by_duty"]
        assert [d["duty"] for d in duty] == [0.35, 0.5, 0.7]
        assert [d["counted"] for d in duty] == [1, 1, 1]
        times = [d["time_s"]["median"] for d in duty]
        assert times == sorted(times) and times[2] > 4 * times[0]
        # The luckiest start must not make a method "as fast as" the scans.
        assert not rows[name]["fastest"]
    for name in GLOBAL:
        assert rows[name]["by_duty"] == []
    assert "depend on the start duty" in s["headline"]


def test_changing_light_uses_the_level_of_each_plateau(scenarios):
    s = _scenario(scenarios, "Changing light")
    assert [x["change"] for x in s["steps"]] == ["start", "less light", "less light", "more light"]
    refs = [x["reference_w"] for x in s["steps"]]
    assert refs[0] == pytest.approx(refs[3]) and refs[0] > refs[1] > refs[2]
    for row in s["algorithms"]:
        assert row["counted"] == 2 and not row["strongest"]  # two runs name no winner
        assert 75 < row["energy_pct"]["median"] < 100
        for level in row["levels"]:
            assert level["recovered"] == 2 and 0 <= level["recovery_s"]["median"] < 6
            assert level["kept_pct"]["median"] > 98
    assert "Few runs" in s["headline"]


def test_no_number_needs_more_than_the_three_runs(scenarios):
    for s in scenarios.values():
        for row in s["algorithms"]:
            assert set(row["energy_pct"]) == {"median", "min", "max", "n"}
            assert row["energy_pct"]["n"] == row["counted"]


def _change(one_hour, block, algorithm, change):
    """The one-hour session with one run changed. Returns the row and the scenario."""
    session, curves, runs = one_hour
    item = next(
        i
        for i in session.plan["items"]
        if i["kind"] == "run" and i["block"] == block and i["algorithm"] == algorithm
    )
    rid = f"run_{item['name']}"
    out = plain.summarise(session, curves, {**runs, rid: change(runs[rid])})
    s = next(x for x in out["scenarios"] if x["title"].endswith(block[1:] + " degrees"))
    return _rows(s)[algorithm], s


def _scaled(run, start, stop, factor):
    samples = tuple(
        replace(s, voltage=s.voltage * factor, current=s.current * factor)
        if start <= s.t < stop
        else s
        for s in run.samples
    )
    return replace(run, samples=samples)


def test_a_dropout_leaves_the_run_out_with_the_reason(one_hour):
    row, s = _change(one_hour, "b90", "P&O", lambda r: _scaled(r, 10, 11, 0.3))
    assert (row["counted"], row["left_out"]) == (2, 1)
    assert s["left_out"][0]["reason"].startswith("dropout at 10 s")


def test_one_bad_sample_is_not_a_dropout(one_hour):
    row, _ = _change(one_hour, "b90", "P&O", lambda r: _scaled(r, 10, 10.15, 0.3))
    assert (row["counted"], row["left_out"]) == (3, 0)


def test_dark_and_aborted_runs_are_left_out(one_hour):
    row, s = _change(one_hour, "b90", "PSO", lambda r: _scaled(r, 0, 99, 0.01))
    assert row["left_out"] == 1 and "no light" in s["left_out"][0]["reason"]
    row, s = _change(
        one_hour, "b90", "PSO", lambda r: replace(r, aborted=True, samples=r.samples[:80])
    )
    assert row["left_out"] == 1 and "stopped early" in s["left_out"][0]["reason"]


def test_a_shifted_step_of_the_curve_is_not_a_dropout():
    model = one_hour_session.panel(1.0, 0.4)
    curve = one_hour_session.curve(model, "c")
    v = np.linspace(1, model.open_circuit_voltage - 1, 300)
    t = np.arange(v.size) * 0.1
    # The run sees the step 0.5 V lower than the sweep did.
    assert plain.bench_fault(t, v, np.asarray(model.current(v + 0.5)), curve, 1.3) is None


def test_overlapping_methods_have_no_winner():
    rows = [
        {"algorithm": "a", "x": {"median": 99.0, "min": 98.0, "max": 99.5}},
        {"algorithm": "b", "x": {"median": 97.0, "min": 96.0, "max": 99.2}},
        {"algorithm": "c", "x": {"median": 90.0, "min": 89.0, "max": 91.0}},
        {"algorithm": "d", "x": None},
    ]
    assert plain._best(rows, "x", high=True, margin=1.0) == ["a", "b"]


def test_median_time_counts_runs_that_never_got_there():
    assert plain._time_spread([2.0, None, 4.0])["median"] == 4.0
    assert plain._time_spread([2.0, None, None])["median"] is None
    assert plain._time_spread([None, None]) is None


@pytest.mark.parametrize("build", [passes_session.build, dynamic_session.build])
def test_other_protocols_have_a_headline_and_a_chart(build):
    out = plain.summarise(*build())
    assert out["scenarios"]
    for s in out["scenarios"]:
        assert s["headline"] and s["chart"]["series"] and s["chart"]["target"]


def test_short_dynamic_run_is_left_out():
    s = plain.summarise(*dynamic_session.build(short_run=True))["scenarios"][-1]
    assert [x["algorithm"] for x in s["left_out"]] == ["Scan&Track"]


def test_one_lucky_run_does_not_tie_a_much_worse_median():
    rows = [
        {"algorithm": "a", "x": {"median": 99.0, "min": 98.0, "max": 99.5}},
        {"algorithm": "b", "x": {"median": 60.0, "min": 59.0, "max": 99.4}},
    ]
    assert plain._best(rows, "x", high=True, margin=1.0) == ["a"]
    times = [
        {"algorithm": "a", "x": {"median": 2.0, "min": 1.9, "max": 2.1}},
        {"algorithm": "b", "x": {"median": 9.0, "min": 1.5, "max": 9.5}},
    ]
    assert plain._best(times, "x", high=False, margin=1.0) == ["a"]


def test_a_tracker_parked_at_voc_is_counted(one_hour):
    session, curves, _ = one_hour
    voc = max(v for v, _ in next(c for k, c in curves.items() if "90" in k).points)

    def park(run):
        samples = tuple(replace(s, voltage=voc, current=0.001) for s in run.samples)
        return replace(run, samples=samples)

    row, s = _change(one_hour, "b90", "PSO", park)
    assert (row["counted"], row["left_out"]) == (3, 0) and not s["left_out"]


def test_a_dropout_is_also_left_out_of_the_tables(one_hour):
    session, curves, runs = one_hour
    rid = next(r for r, x in runs.items() if x.algorithm == "P&O" and "90" in x.label)
    changed = {**runs, rid: _scaled(runs[rid], 10, 11, 0.3)}
    rows = camp.run_rows(session, curves, changed)
    assert next(r for r in rows if r.run_id == rid).status.startswith("dropout at 10 s")
    res = next(a for a in camp.analyse(session, curves, changed, rows) if a.angle == 90)
    assert sum(res.hits[t][1] for t in res.treatments if t.startswith("P&O")) == 2


def test_a_block_without_a_usable_run_is_still_shown(one_hour):
    session, curves, runs = one_hour
    stopped = {k: replace(r, aborted=True) for k, r in runs.items()}
    out = plain.summarise(session, curves, stopped)
    full = plain.summarise(session, curves, runs)
    assert [s["title"] for s in out["scenarios"]] == [s["title"] for s in full["scenarios"]]
    for s in out["scenarios"]:
        assert s["headline"] == "No run can be used." and not s["algorithms"]
        assert s["left_out"] and s["reference_w"] > 0
    empty = plain.summarise(replace(session, results={}), {}, {})
    assert {s["headline"] for s in empty["scenarios"]} == {"Not measured."}
    assert all(s["reference_w"] is None for s in empty["scenarios"])


def test_a_light_level_without_a_sweep_keeps_the_block(one_hour):
    session, curves, runs = one_hour
    results = {k: v for k, v in session.results.items() if not k.endswith("l042")}
    s = plain.summarise(replace(session, results=results), curves, runs)["scenarios"][-1]
    assert s["kind"] == "dynamic" and s["headline"] == "No run can be used."
    assert s["left_out"] and all(x["reason"] for x in s["left_out"])


def test_a_dropout_just_after_a_light_step_is_found(one_hour):
    session, curves, runs = one_hour
    full = plain.summarise(session, curves, runs)["scenarios"][-1]
    start = full["steps"][1]["start_s"]
    rid = next(r for r, x in runs.items() if x.algorithm == "P&O" and _changes_light(session, r))
    changed = {**runs, rid: _scaled_current(runs[rid], start + 1, start + 2, 0.02)}
    s = plain.summarise(session, curves, changed)["scenarios"][-1]
    assert any("just after a light step" in x["reason"] for x in s["left_out"])


def _changes_light(session, rid):
    return any(
        i.get("lamp_profile") and f"run_{i.get('name')}" == rid for i in session.plan["items"]
    )


def _scaled_current(run, start, stop, factor):
    samples = tuple(
        replace(s, current=s.current * factor) if start <= s.t < stop else s for s in run.samples
    )
    return replace(run, samples=samples)


def test_the_tail_window_text_has_the_real_run_length(one_hour):
    out = plain.summarise(*one_hour)
    length = round(out["scenarios"][0]["run_s"])
    assert any(f"{0.3 * length:g} s of a {length} s run" in x for x in out["how_to_read"])


@pytest.mark.parametrize(
    ("volts", "amps", "outcome"), [(16.8, 0.118, "local peak"), (34.7, 0.060, "reached")]
)
def test_a_lower_peak_above_95_percent_is_still_stuck(one_hour, volts, amps, outcome):
    """Peaks of the bench sweep with panel B at 57 degrees: 1.98 W and 2.08 W."""
    run = next(iter(one_hour[2].values()))
    iv = [
        (0.0, 0.127),
        (13.5, 0.121),
        (16.8, 0.118),
        (18.0, 0.097),
        (19.0, 0.065),
        (26.5, 0.062),
        (34.7, 0.060),
        (37.1, 0.056),
        (39.0, 0.035),
        (40.4, 0.0),
    ]
    curve = one_hour[1][next(iter(one_hour[1]))]
    curve = replace(curve, points=tuple(iv))
    sample = run.samples[0]
    samples = tuple(replace(sample, t=k / 10, voltage=volts, current=amps) for k in range(100))
    g = plain.grade(replace(run, samples=samples), curve, 34.7 * 0.060)
    assert g["outcome"] == outcome
    assert (g["time_s"] is None) == (outcome == "local peak")
