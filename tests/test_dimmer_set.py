"""Tests for scripts/dimmer_set.py: what it sends to the lamp on each command."""

import importlib.util
import signal
import sys
from pathlib import Path

import pytest

from mpp_sdk.io.dimmer import OFF_UNCONFIRMED_ERROR

_PATH = Path(__file__).parents[1] / "scripts" / "dimmer_set.py"
_SPEC = importlib.util.spec_from_file_location("dimmer_set", _PATH)
dimmer_set = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(dimmer_set)


@pytest.fixture
def source(monkeypatch):
    calls = []

    class FakeSource:
        def __init__(self, **_):
            calls.append("open")

        def dimmer_status(self):
            return None

        def dimmer_off(self):
            calls.append("off")

        def confirm_dimmer_off(self):
            calls.append("confirm")
            return True

        def close(self, *, lamp_off=True):
            calls.append(f"close lamp_off={lamp_off}")

    fake = type(sys)("mpp_sdk.io.spi_mcu")
    fake.SpiMcuSource = FakeSource
    monkeypatch.setitem(sys.modules, "mpp_sdk.io.spi_mcu", fake)
    monkeypatch.setattr(dimmer_set.signal, "signal", lambda *_: None)
    return calls


def _run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["dimmer_set.py", "--bus", "0", *args])
    dimmer_set.main()


def test_status_does_not_send_off(monkeypatch, source):
    _run(monkeypatch, "--status")
    assert source == ["open", "close lamp_off=False"]


@pytest.mark.parametrize("args", [["--alpha", "120"], ["--power", "0.3"]])
def test_on_command_without_hold_is_refused(monkeypatch, source, args):
    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, *args)
    assert exc.value.code == 2
    assert source == []


@pytest.mark.parametrize("args", [["--off"], ["--alpha", "180"], ["--power", "0"]])
def test_off_commands_need_no_hold(monkeypatch, source, args):
    FakeSource = sys.modules["mpp_sdk.io.spi_mcu"].SpiMcuSource
    monkeypatch.setattr(FakeSource, "set_dimmer_alpha", lambda *_, **__: None, raising=False)
    monkeypatch.setattr(FakeSource, "set_dimmer_power", lambda *_, **__: None, raising=False)
    _run(monkeypatch, *args)
    assert source[-1] == "close lamp_off=True"


@pytest.fixture
def lit(monkeypatch, source):
    """A fake source that also turns on. Call with what the hold loop does first."""
    FakeSource = sys.modules["mpp_sdk.io.spi_mcu"].SpiMcuSource

    def set_alpha(_self, _alpha, *, max_on_s):
        source.append(f"on {max_on_s:g}")

    monkeypatch.setattr(FakeSource, "set_dimmer_alpha", set_alpha, raising=False)

    def during_hold(action):
        monkeypatch.setattr(dimmer_set.time, "sleep", lambda _s: action())
        return FakeSource

    return during_hold


def test_a_window_above_the_limit_opens_nothing(monkeypatch, source):
    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, "--alpha", "90", "--hold", "--max-on-s", "121")
    assert exc.value.code == 2
    assert source == []


def test_the_hold_ends_with_the_window_and_switches_off(monkeypatch, source, lit):
    now = [0.0]

    def tick():
        now[0] += 10.0
        assert now[0] < 100.0, "the hold did not end"

    lit(tick)
    monkeypatch.setattr(dimmer_set.time, "monotonic", lambda: now[0])
    _run(monkeypatch, "--alpha", "90", "--hold", "--max-on-s", "30")
    assert now[0] == 30.0
    assert source[1:] == ["on 30", "off", "off", "confirm", "close lamp_off=True"]


def test_a_crash_while_holding_still_switches_off(monkeypatch, source, lit):
    def crash():
        raise RuntimeError("boom")

    lit(crash)
    with pytest.raises(RuntimeError, match="boom"):
        _run(monkeypatch, "--alpha", "90", "--hold")
    assert source[-3:] == ["off", "confirm", "close lamp_off=True"]


def test_sigterm_switches_off_like_ctrl_c(monkeypatch, source, lit):
    handlers = {}
    monkeypatch.setattr(dimmer_set.signal, "signal", handlers.__setitem__)
    lit(lambda: handlers[signal.SIGTERM](signal.SIGTERM, None))
    _run(monkeypatch, "--alpha", "90", "--hold")
    assert source[-3:] == ["off", "confirm", "close lamp_off=True"]


@pytest.mark.parametrize("answer", [False, OSError("bus")])
def test_an_unconfirmed_off_is_an_error(monkeypatch, source, answer):
    def confirm(_self):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(
        sys.modules["mpp_sdk.io.spi_mcu"].SpiMcuSource, "confirm_dimmer_off", confirm
    )
    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, "--off")
    assert exc.value.code == OFF_UNCONFIRMED_ERROR
    assert source[-1] == "close lamp_off=True"
