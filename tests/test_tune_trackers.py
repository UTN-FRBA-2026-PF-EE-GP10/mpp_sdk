import random

from mpp_sdk import IdealSingleDiode, PvString
from scripts import tune_trackers as tune


def test_every_tracker_runs_with_drawn_and_nudged_settings():
    rng = random.Random(0)
    panel = IdealSingleDiode()
    case = tune.Case("one", [panel], [panel.mpp()[2]])
    for label, space in tune.SPACES.items():
        drawn = tune._draw(space, rng)
        nudged = tune._nudge(space, drawn, rng)
        for params in (drawn, nudged):
            if tune._valid(params):
                result = tune.run_energy(label, params, case, 0.5, 0.05, 0)
                assert all(0.0 <= value <= 1.05 for value in result)


def test_evaluate_reports_fractions_of_the_maximum():
    panel = IdealSingleDiode()
    case = tune.Case("one", [panel], [panel.mpp()[2]])
    score = tune.evaluate(("P&O", {"step_size": 0.01}, [case], 1))
    assert 0.0 < score["energy"] <= 1.05
    assert 0.0 <= score["worst_end"] <= score["end"] + 1e-9


def test_a_setting_that_stays_off_the_peak_loses_score():
    panel = IdealSingleDiode()
    case = tune.Case("one", [panel], [panel.mpp()[2]], single_peak=True)
    ripples = tune.evaluate(("P&O", {"step_size": 0.08}, [case], 1))
    assert ripples["steady"] < tune.STEADY_FLOOR
    assert ripples["score"] < ripples["energy"]


def test_count_peaks_sees_a_shaded_string():
    panel = IdealSingleDiode()
    assert tune.count_peaks(panel) == 1
    shaded = PvString([panel, tune._Scaled(panel, 0.4)])
    assert tune.count_peaks(shaded) == 2
