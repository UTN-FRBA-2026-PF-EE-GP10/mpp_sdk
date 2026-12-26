import importlib.util
import sys
from pathlib import Path

import pytest

from mpp_sdk.algorithms import AntExploreExploit
from mpp_sdk.runs import RunSample


@pytest.fixture
def script(monkeypatch):
    pytest.importorskip("spidev")
    path = Path(__file__).resolve().parents[1] / "scripts" / "pico_tracker.py"
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("pico_tracker", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_replay_finds_a_duty_that_python_would_not_command(script):
    python = AntExploreExploit(**script.BENCH_TUNING["params"]["AEE"], initial_duty=0.5)
    samples = [
        RunSample(0.1 * n, 20.0 - n, 0.03 * n, python.step(20.0 - n, 0.03 * n)) for n in range(1, 8)
    ]
    assert script.disagreements(samples, 0.5) == 0

    last = samples[-1]
    samples[-1] = RunSample(last.t, last.voltage, last.current, last.duty + 0.01)
    assert script.disagreements(samples, 0.5) == 1
