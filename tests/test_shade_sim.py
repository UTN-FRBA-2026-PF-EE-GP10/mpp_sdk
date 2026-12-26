"""Smoke test of `scripts/shade_sim.py`: the fixed scenarios and a short, repeatable run."""

from scripts import shade_sim as m


def test_scenarios_have_the_stated_best_peaks():
    changing, low = m.scenarios()
    for _, panel in changing.segments[:2]:
        low_side, high_side = m.peaks(panel)
        assert high_side[1] > low_side[1]
    low_side, high_side = m.peaks(low.segments[0][1])
    assert low_side[1] > 1.2 * high_side[1]


def test_all_seven_trackers_run_and_repeat():
    cases = [case._replace(segment_s=1.0) for case in m.scenarios()]
    rows = m.evaluate(cases, seeds=(0,))
    assert len({r["algorithm"] for r in rows}) == 7
    assert rows == m.evaluate(cases, seeds=(0,))
    assert len(m.table(cases[0], rows)) == 2 + 7
