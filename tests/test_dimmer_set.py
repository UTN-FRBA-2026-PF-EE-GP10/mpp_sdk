"""Tests for scripts/dimmer_set.py: what it sends to the lamp on each command."""

import importlib.util
import sys
from pathlib import Path

import pytest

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
