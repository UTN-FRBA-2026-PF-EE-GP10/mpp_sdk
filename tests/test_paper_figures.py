"""`scripts/paper_figures.py`: the tables and the figures come from the committed data."""

import json
from statistics import median

import matplotlib.pyplot as plt
import pytest

from scripts import paper_figures as m


@pytest.mark.parametrize("session", ["comparison", "replication"])
def test_medians_match_the_session_results(session):
    results = json.loads((m.SESSIONS[session] / "results.json").read_text(encoding="utf-8"))
    rows = m.static_rows(session)
    checked = 0
    for scenario in results["scenarios"]:
        if scenario["kind"] != "static":
            continue
        for entry in scenario["algorithms"]:
            runs = [
                r
                for r in rows
                if r["algorithm"] == entry["algorithm"] and float(r["b_angle"]) == scenario["angle"]
            ]
            assert len(runs) == entry["energy_pct"]["n"]
            energy = median(r["eta_run_pct"] for r in runs)
            assert energy == pytest.approx(entry["energy_pct"]["median"], abs=0.06)
            checked += 1
    assert checked


def test_committed_tables_are_current():
    committed = m.ROOT / "docs" / "results" / "paper" / "tables.md"
    assert committed.read_text(encoding="utf-8") == m.tables()


def test_readme_names_the_example_runs():
    readme = (m.ROOT / "docs" / "results" / "paper" / "README.md").read_text(encoding="utf-8")
    for row in m.example_runs(m.static_rows("comparison"), "b57").values():
        assert row["run_id"] in readme


@pytest.mark.parametrize("name", m.FIGURES)
def test_figures_build(name):
    fig = m.FIGURES[name]()
    assert fig.axes
    bottom = [ax for ax in fig.axes if ax.get_subplotspec().is_last_row()]
    assert any(ax.get_xlabel() for ax in bottom)
    if name.endswith("static"):
        assert all(ax.get_xlabel() for ax in bottom)
    plt.close(fig)
