"""The on-screen session results must equal the numbers of the report."""

import pytest

pytest.importorskip("fastapi")

from mpp_sdk.reports import campaign as camp
from scripts.curve_tracer.results_summary import results_summary
from tests.passes_session import build


def test_summary_matches_the_report():
    loaded = build("two-panel-static-passes")
    out = results_summary(*loaded)
    report = camp.analyse(*loaded)
    assert [a["angle"] for a in out["angles"]] == [r.angle for r in report]
    for angle, res in zip(out["angles"], report, strict=True):
        assert angle["reference_w"] > 0
        eff = [a["efficiency_pct"] for a in angle["algorithms"]]
        assert eff == sorted(eff, reverse=True)
        for a in angle["algorithms"]:
            assert a["efficiency_pct"] == res.summaries[camp.PRIMARY, a["algorithm"]].median
            assert a["n"] == res.hits[a["algorithm"]][1]
            assert a["never_settled"] == a["n"] - res.settled[a["algorithm"]]
