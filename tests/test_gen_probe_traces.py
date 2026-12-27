"""The committed Probe&Track fixtures must match what scripts/gen_probe_traces.py makes."""

from harness.common import BENCH_TUNING
from scripts.gen_probe_traces import BENCH_STEP, FIXTURE_DIR, SCALE, render


def test_fixtures_match_generator():
    for name, text in render().items():
        assert (FIXTURE_DIR / name).read_text() == text, f"{name} is stale: rerun the script"


def test_rust_bench_step_is_the_tuned_step():
    # firmware/mppt-probe/src/lib.rs holds this number in Config::BENCH.
    assert BENCH_STEP == 452
    assert abs(BENCH_STEP / SCALE - BENCH_TUNING["params"]["Probe&Track"]["track_step"]) < 1e-5
