"""Replay the Quint traces of ``quint/mppt`` on the real tracker classes.

The traces are committed, so this needs no Quint. Regenerate them with
``uv run python scripts/quint_mppt.py traces``.

Model units: duty in u16 counts (65536 is 1.0), V in mV, I in mA. The trackers
only use ratios and differences, so the replay feeds them the integers.
"""

import pytest

from mpp_sdk.algorithms import (
    AdaptivePerturbAndObserve,
    AntExploreExploit,
    IncrementalConductance,
    ParticleSwarm,
    PerturbAndObserve,
    ProbeAndTrack,
    ScanAndTrack,
)
from scripts.quint_mppt import (
    FIRMWARE_DIR,
    PROBE_DIR,
    TRACE_DIR,
    TRACES,
    firmware_csv,
    load_trace,
    model_hash,
    probe_csv,
)

ONE = 65536


def _names(prefix):
    return [n for n in TRACES if n.startswith(prefix)]


def _ticks(states):
    """``(previous, state)`` for each step of the tracker."""
    for before, after in zip(states, states[1:], strict=False):
        if after["mbt::actionTaken"] == "tick":
            yield before, after


def _limits(c):
    return {"min_duty": c["min_duty"] / ONE, "max_duty": c["max_duty"] / ONE}


def _restart_args(c):
    return {"restart_threshold": c["th"] / 1000, "restart_samples": c["samples"]}


def test_traces_are_not_older_than_the_models():
    assert sorted(p.name for p in TRACE_DIR.glob("*.itf.json")) == sorted(
        f"{n}.itf.json" for n in TRACES
    )
    current = model_hash()
    for name in TRACES:
        head = (TRACE_DIR / f"{name}.itf.json").read_text()[:200]
        assert current in head, f"{name} is stale: run scripts/quint_mppt.py traces"


@pytest.mark.parametrize("name", _names("local_"))
def test_local_trackers(name):
    states = load_trace(name)
    p = states[0]["params"]
    d0 = p["initial_duty"] / ONE
    fixed = {"initial_duty": d0, "step_size": p["step"] / ONE, **_limits(p)}
    po = PerturbAndObserve(**fixed)
    ic = IncrementalConductance(**fixed)
    ap = AdaptivePerturbAndObserve(
        initial_duty=d0,
        min_step=p["min_step"] / ONE,
        max_step=p["max_step"] / ONE,
        gain=p["gain_milli"] / 1000,
        **_limits(p),
    )
    for k, (_, after) in enumerate(_ticks(states)):
        obs = after["obs"]
        for algo, key in ((po, "po"), (ic, "ic")):
            assert algo.step(obs[key]["v"], obs[key]["i"]) * ONE == obs[key]["duty"], (key, k)
        # The adaptive step is a real number here and whole counts in the model:
        # compare one step, then take the model state.
        want = obs["ap"]
        assert ap.step(want["v"], want["i"]) * ONE == pytest.approx(want["duty"], abs=1), k
        assert ap.last_step * ONE == pytest.approx(want["last_step"], abs=1), k
        ap._duty = want["duty"] / ONE
        ap._last_step = want["last_step"] / ONE


@pytest.mark.parametrize("name", _names("scan_"))
def test_scan_and_track(name):
    states = load_trace(name)
    c = states[0]["cfg"]
    algo = ScanAndTrack(
        scan_step=c["scan_step"] / ONE,
        track_step=c["track_step"] / ONE,
        **_limits(c),
        **_restart_args(c),
    )
    assert algo.duty * ONE == states[0]["s"]["duty"]
    for k, (_, after) in enumerate(_ticks(states)):
        got = algo.step(after["obs"]["v"], after["obs"]["i"])
        assert got * ONE == after["s"]["duty"], k
        assert algo.scanning == after["s"]["scanning"], k


@pytest.mark.parametrize("name", _names("pso_"))
def test_particle_swarm(name):
    states = load_trace(name)
    c = states[0]["cfg"]
    algo = ParticleSwarm(
        n_particles=c["n"],
        max_iterations=c["max_iter"],
        track_step=c["track_step"] / ONE,
        **_limits(c),
        **_restart_args(c),
    )
    assert [x * ONE for x in algo._x] == states[0]["s"]["x"]
    for k, (_, after) in enumerate(_ticks(states)):
        want = after["s"]

        # The velocity update is random float maths: the trace gives the
        # positions, and only the control around them is compared.
        def move(positions=want["x"]):
            algo._x = [x / ONE for x in positions]

        algo._update_swarm = move
        got = algo.step(after["obs"]["v"], after["obs"]["i"])
        assert got * ONE == want["duty"], k
        assert algo.optimizing == want["optimizing"], k
        if algo.optimizing:
            assert algo._iteration == want["iteration"], k
        assert algo._gbest_x * ONE == want["gbest_x"], k
        assert [x * ONE for x in algo._pbest_x] == want["pbest_x"], k


# Counts. The model truncates interpolated duties and midpoints.
_AEE_TOL = 4


def _make_aee(states):
    c = states[0]["cfg"]
    return AntExploreExploit(
        initial_duty=states[0]["s"]["duty"] / ONE,
        track_step=c["track_step"] / ONE,
        memory_size=c["memory_size"],
        evaporation=c["evap"] / 1000,
        margin=c["margin"] / 1000,
        min_gap=c["gap"] / 1000,
        accept=c["accept"] / 1000,
        **_limits(c),
        **_restart_args(c),
    )


@pytest.mark.parametrize("name", _names("aee_"))
def test_ant_explore_exploit(name):
    states = load_trace(name)
    algo = _make_aee(states)
    for k, (_, after) in enumerate(_ticks(states)):
        want = after["s"]
        got = algo.step(after["obs"]["v"], after["obs"]["i"])
        assert got * ONE == pytest.approx(want["duty"], abs=_AEE_TOL), k
        assert algo.searching == want["searching"], k
        assert len(algo._points) == len(want["points"]), k
        if algo.searching:
            assert algo._accepted == want["accepted"], k
        memory = algo.memory
        assert [v for v, _, _ in memory] == [e["v"] for e in want["memory"]], k
        for (_, duty, score), entry in zip(memory, want["memory"], strict=True):
            assert duty * ONE == pytest.approx(entry["duty"], abs=_AEE_TOL), k
            assert score == pytest.approx(entry["score"] / 1e6, abs=1e-5), k


@pytest.mark.parametrize("name", _names("probe_"))
def test_probe_and_track(name):
    states = load_trace(name)
    c = states[0]["cfg"]
    algo = ProbeAndTrack(
        initial_duty=states[0]["s"]["duty"] / ONE,
        probe_duties=tuple(d / ONE for d in c["probes"]),
        track_step=c["track_step"] / ONE,
        **_limits(c),
        **_restart_args(c),
    )
    for k, (_, after) in enumerate(_ticks(states)):
        want = after["s"]
        got = algo.step(after["obs"]["v"], after["obs"]["i"])
        assert got * ONE == want["duty"], k
        assert algo.searching == want["searching"], k


def test_the_traces_reach_the_interesting_branches():
    seen = set()
    for name in _names("aee_"):
        for before, after in _ticks(load_trace(name)):
            a, b = before["s"], after["s"]
            old = {e["v"] for e in a["memory"]}
            new = {e["v"] for e in b["memory"]}
            seen |= {
                label
                for label, hit in (
                    ("restart", b["searching"] and not a["searching"]),
                    ("accepted recall", b["accepted"] and not a["accepted"]),
                    ("waits for the light to settle", b["settle_steps"] > 1),
                    ("waits after a big jump", b["wait"] > 0),
                    ("moves to the recalled voltage", b["tries"] > 0),
                    ("memory eviction", len(old) == 3 and len(new) == 3 and old != new),
                )
                if hit
            }
    assert seen == {
        "restart",
        "accepted recall",
        "waits for the light to settle",
        "waits after a big jump",
        "moves to the recalled voltage",
        "memory eviction",
    }
    for prefix, flag in (("scan_", "scanning"), ("pso_", "optimizing"), ("probe_", "searching")):
        assert any(
            after["s"][flag] and not before["s"][flag]
            for name in _names(prefix)
            for before, after in _ticks(load_trace(name))
        ), f"no restart in the {prefix} traces"


@pytest.mark.parametrize("name", _names("local_"))
def test_firmware_fixtures_match_the_traces(name):
    # firmware/mppt-po/tests/quint_replay.rs replays these.
    path = FIRMWARE_DIR / f"quint_{name}.csv"
    assert path.read_text() == firmware_csv(load_trace(name))


@pytest.mark.parametrize("name", _names("probe_"))
def test_probe_firmware_fixtures_match_the_traces(name):
    # firmware/mppt-probe/tests/quint_replay.rs replays these.
    assert (PROBE_DIR / f"quint_{name}.csv").read_text() == probe_csv(load_trace(name))
