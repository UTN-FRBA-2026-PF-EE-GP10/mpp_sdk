"""Smoke test of `scripts/shade_sim.py`: the scenarios, the scores and a short, repeatable run."""

import numpy as np
import pytest

from mpp_sdk.models.base import PanelModel
from scripts import shade_sim as m


@pytest.fixture(scope="module")
def load():
    return m.fit_load()


def test_fitted_load_grows_with_duty(load):
    duties, ohms = load
    assert np.all(np.diff(duties) > 0)
    assert np.all(np.diff(ohms) > 0)
    assert np.interp(0.11, duties, ohms) == pytest.approx(11.5, abs=1.5)
    assert np.interp(0.33, duties, ohms) == pytest.approx(33.5, abs=2.0)


def test_scenarios_have_the_stated_best_peaks():
    changing, reverse, low = m.scenarios()
    assert [c for c, _ in reverse.segments] == ["B57", "B90", "B57", "B90"]
    assert [m.count_peaks(p) for _, p in changing.segments[:2]] == [1, 2]
    low_side, high_side = m.peaks(changing.segments[1][1])
    assert high_side[1] > low_side[1]
    low_side, high_side = m.peaks(low.segments[0][1])
    assert low_side[1] > 1.2 * high_side[1]
    assert m.on_best_peak(low.segments[0][1], 15.0) is True
    assert m.on_best_peak(low.segments[0][1], 34.0) is False
    assert min(low.local_starts) == 0.10


class _Linear(PanelModel):
    """I = 1 - V/10, so Pmax = 2.5 W at 5 V."""

    def current(self, voltage):
        return np.clip(1.0 - np.asarray(voltage, dtype=float) / 10.0, 0.0, None)

    @property
    def open_circuit_voltage(self) -> float:
        return 10.0

    @property
    def short_circuit_current(self) -> float:
        return 1.0


class _Half(_Linear):
    """Half the current: Pmax = 1.25 W."""

    def current(self, voltage):
        return 0.5 * super().current(voltage)

    @property
    def short_circuit_current(self) -> float:
        return 0.5


class _Hold:
    def step(self, v, i):
        return 0.5


def test_kept_and_energy_of_a_known_run():
    # At D = 0.5 the panel sees the load itself. 30 Ohm gives 7.5 V and 1.875 W: 75 %.
    # The half-current panel has Rmp = 20 Ohm: 30 Ohm gives 6 V and 1.2 W, 96 %.
    case = m.Scenario("known", "", [("lin", _Linear()), ("half", _Half())], 2.0)
    load = (np.array([0.1, 0.9]), np.array([30.0, 30.0]))
    result = m.run(case, _Hold(), 0.5, 0, load, noise_v=0.0, noise_i=0.0)
    assert result["kept"] == pytest.approx([0.75, 0.96], abs=1e-3)
    # (1.875 + 1.2) / (2.5 + 1.25), less the lag of the one change.
    assert result["energy"] == pytest.approx(0.82, abs=0.01)
    assert result["hits"] == [None, None]


def test_all_trackers_run_and_repeat(load):
    cases = [case._replace(segment_s=1.0) for case in m.scenarios()]
    rows = m.evaluate(cases, load, seeds=(0,))
    roster = {spec.label for spec in m.algorithm_specs(**m.BENCH_TUNING)}
    assert {r["algorithm"] for r in rows} == roster >= set(m.PUBLISHED)
    assert rows == m.evaluate(cases, load, seeds=(0,))
    assert len(m.table(cases[0], rows)) == 2 + len(roster)
