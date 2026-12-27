"""The on-screen session results must equal the numbers of the report."""

import pytest

pytest.importorskip("fastapi")

from mpp_sdk.reports import campaign as camp
from mpp_sdk.reports import plain
from scripts.curve_tracer.results_summary import results_summary
from tests.passes_session import build


def test_summary_matches_the_report():
    loaded = build("two-panel-static-passes")
    out = results_summary(*loaded)
    report = camp.analyse(*loaded)
    assert out["how_to_read"]
    assert [s["angle"] for s in out["scenarios"]] == [r.angle for r in report]
    for scenario, res in zip(out["scenarios"], report, strict=True):
        assert scenario["reference_w"] > 0
        energy = [a["energy_pct"]["median"] for a in scenario["algorithms"]]
        assert energy == sorted(energy, reverse=True)
        for a in scenario["algorithms"]:
            kept = res.summaries[camp.PRIMARY, a["algorithm"]].median
            assert a["kept_pct"]["median"] == pytest.approx(kept)
            assert a["counted"] == res.hits[a["algorithm"]][1]


def test_a_median_as_good_as_one_in_the_tie_ties_too():
    def row(name, median, high):
        return {"algorithm": name, "k": {"median": median, "min": median, "max": high}}

    rows = [row("AEE", 99.9, 100.0), row("PSO", 98.6, 99.5), row("Scan", 98.4, 100.0)]
    assert plain._best(rows, "k", high=True, margin=1.0) == ["AEE", "PSO", "Scan"]


def test_start_duties_that_never_reach_the_target_are_named():
    reached = {"median": 0.2, "min": 0.2, "max": 0.2, "n": 2}
    by_duty = [{"duty": 0.12, "time_s": reached}]
    by_duty += [{"duty": d, "time_s": None} for d in (0.35, 0.5, 0.7)]
    text = plain._duty_sentence([{"algorithm": "P&O", "by_duty": by_duty}])
    assert text.endswith("0.12 needs 0.2 s; it is never reached from 0.35, from 0.50, from 0.70.")


def test_a_time_range_does_not_leave_out_the_runs_that_never_reached():
    x = {"median": 2.7, "min": 1.9, "max": 2.7, "n": 4}
    assert plain.time_text(x, 7) == "2.7 (1.9 - never)"
    assert plain.time_text(x, 4) == "2.7 (1.9 - 2.7)"
