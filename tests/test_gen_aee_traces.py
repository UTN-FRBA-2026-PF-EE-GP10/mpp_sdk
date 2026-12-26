"""The committed AEE fixtures must match what scripts/gen_aee_traces.py makes."""

from mpp_sdk.algorithms.explore_exploit import AntExploreExploit
from scripts.gen_aee_traces import BENCH_SETTINGS, FIXTURE_DIR, SCENARIOS, render, simulate


def test_fixtures_match_generator():
    for name, text in render().items():
        assert (FIXTURE_DIR / name).read_text() == text, f"{name} is stale: rerun the script"


class _Probe(AntExploreExploit):
    """Counts the paths that the simulated traces must reach."""

    restarts = recalls = accepted = tracking = 0

    def _begin_search(self, first_duty):
        self.restarts += first_duty is None
        super()._begin_search(first_duty)

    def _next_recall(self):
        had = self._accepted
        self.recalls += bool(self._recall)
        duty = super()._next_recall()
        self.accepted += self._accepted and not had
        return duty

    def step(self, voltage, current):
        self.tracking += not self.searching
        return super().step(voltage, current)


def test_simulated_traces_reach_search_recall_restart_and_tracking():
    total = _Probe(**BENCH_SETTINGS)
    for seed, scenario in enumerate(SCENARIOS.values()):
        probe = _Probe(**BENCH_SETTINGS)
        list(simulate(probe, scenario, (0.1, 0.9), seed))
        for name in ("restarts", "recalls", "accepted", "tracking"):
            setattr(total, name, getattr(total, name) + getattr(probe, name))
    assert total.restarts > 10
    assert total.recalls > 10
    assert 0 < total.accepted < total.recalls
    assert total.tracking > 500
