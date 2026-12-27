"""The run-algorithm CLI, with a fake source (no hardware)."""

import contextlib
import sys
import types

import pytest

import scripts.run_algorithm as cli


class _Stop(Exception):
    pass


def _limits_passed_to_the_loop(monkeypatch, *argv):
    seen = {}

    def loop(src, algorithm, **kwargs):
        seen.update(kwargs)
        raise _Stop

    # A stand-in module: the real one needs spidev.
    fake = types.SimpleNamespace(SpiMcuSource=lambda **kw: contextlib.nullcontext(object()))
    monkeypatch.setitem(sys.modules, "mpp_sdk.io.spi_mcu", fake)
    monkeypatch.setattr(cli, "run_control_loop", loop)
    base = ["run-algorithm", "--algorithm", "P&O", "--label", "t", "--no-sweep"]
    monkeypatch.setattr(sys, "argv", [*base, *argv])
    with pytest.raises(_Stop):
        cli.main()
    return seen["v_max"], seen["i_max"], seen["v_out_max"]


def test_the_operator_cannot_raise_a_limit_above_the_board_value(monkeypatch):
    argv = ("--v-max", "60", "--i-max", "2", "--v-out-max", "40")
    board = (cli.BOARD_V_MAX, cli.BOARD_I_MAX, cli.BOARD_V_OUT_MAX)
    assert _limits_passed_to_the_loop(monkeypatch, *argv) == board


def test_the_operator_can_lower_a_limit(monkeypatch):
    argv = ("--v-max", "20", "--i-max", "0.5", "--v-out-max", "15")
    assert _limits_passed_to_the_loop(monkeypatch, *argv) == (20.0, 0.5, 15.0)
