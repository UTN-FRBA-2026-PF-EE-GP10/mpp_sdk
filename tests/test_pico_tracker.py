import importlib.util
import signal
import sys
import types
from contextlib import contextmanager
from pathlib import Path

import pytest

from harness.common import algorithm_specs
from mpp_sdk.algorithms import AntExploreExploit
from mpp_sdk.runs import RunSample


@pytest.fixture
def script(monkeypatch):
    # The fake lets CI, which has no spidev, run these tests.
    monkeypatch.setitem(sys.modules, "spidev", types.ModuleType("spidev"))
    monkeypatch.delitem(sys.modules, "mpp_sdk.io.spi_mcu", raising=False)
    path = Path(__file__).resolve().parents[1] / "scripts" / "pico_tracker.py"
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("pico_tracker", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_replay_uses_the_harness_settings(script):
    specs = algorithm_specs(params=script.BENCH_TUNING["params"])
    harness = next(s for s in specs if s.label == "AEE").make(0.5)
    ours = AntExploreExploit(**script._SETTINGS)
    for name in ("_min", "_max", "_track_step", "_accept", "_memory_size"):
        assert getattr(harness, name) == getattr(ours, name)


def test_replay_finds_a_duty_that_python_would_not_command(script):
    python = AntExploreExploit(**script._SETTINGS, initial_duty=0.5)
    samples = [
        RunSample(0.1 * n, 20.0 - n, 0.03 * n, python.step(20.0 - n, 0.03 * n)) for n in range(1, 8)
    ]
    assert script.disagreements(samples, 0.5) == 0

    last = samples[-1]
    samples[-1] = RunSample(last.t, last.voltage, last.current, last.duty + 0.01)
    assert script.disagreements(samples, 0.5) == 1


class _Source:
    """A bench whose status poll is interrupted, as by Ctrl-C."""

    def __init__(self, **_):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.calls.append("close")

    def configure(self, **_):
        pass

    def release_relay(self):
        self.calls.append("release")

    @contextmanager
    def lamp_window(self, **_):
        self.calls.append("lamp on")
        try:
            yield
        finally:
            self.calls.append("lamp off")

    def start_tracker(self, duty, v2=False):
        self.calls.append("start")

    def tracker_status(self):
        raise KeyboardInterrupt

    def soft_stop(self):
        self.calls.append("duty 0")


def test_an_interrupted_run_sets_duty_0_and_the_lamp_off(script, monkeypatch):
    source = _Source()
    monkeypatch.setattr(script, "SpiMcuSource", lambda **_: source)
    monkeypatch.setattr(sys, "argv", ["x", "--lamp-power", "0.5", "--warmup", "0"])
    old = signal.getsignal(signal.SIGTERM)

    try:
        with pytest.raises(KeyboardInterrupt):
            script.main()
        assert signal.getsignal(signal.SIGTERM) is signal.default_int_handler
    finally:
        signal.signal(signal.SIGTERM, old)

    assert source.calls == ["release", "lamp on", "start", "duty 0", "lamp off", "close"]
