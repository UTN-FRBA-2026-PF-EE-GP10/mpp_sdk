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
