"""Board re-sync through the real poll loop, with a scripted fake source."""

import logging
import queue
import sys
import threading
import types

import pytest

pytest.importorskip("fastapi")

from mpp_sdk.io.spi_mcu import SweepProgress  # noqa: E402
from scripts.curve_tracer.cache import _ConfigCache, _SweepCache  # noqa: E402
from scripts.curve_tracer.poll import _BAD_FRAMES_LINK_DOWN, _BoardSync, _poll_loop  # noqa: E402


class _ScriptedBoard:
    """request_sweep follows a script: None is a good poll, a number
    raises with that many consecutive bad frames."""

    def __init__(self, script):
        self.script = list(script)
        self.sent = []
        self.consecutive_bad_frames = 0
        self.done = threading.Event()
        self.tail = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def poll_sweep_progress(self):
        return None

    def configure(self, **kw):
        self.sent.append(kw)

    def request_sweep(self):
        if self.script:
            bad = self.script.pop(0)
            self.consecutive_bad_frames = bad or 0
            if bad:
                raise RuntimeError("corrupt frame")
        else:
            self.consecutive_bad_frames = 0
            self.tail += 1
            if self.tail > 3:
                self.done.set()
        return [(1.0, 1.0)]


def _run(monkeypatch, script, board_cls=_ScriptedBoard, cache=None):
    board = board_cls(script)
    monkeypatch.setitem(
        sys.modules, "mpp_sdk.io.spi_mcu", types.SimpleNamespace(SpiMcuSource=lambda **_kw: board)
    )
    cfg = _ConfigCache()
    cfg.update({"vin_range": "mid", "psu_enabled": True, "psu_open_loop": True, "i_max_ma": 300})
    shutdown = threading.Event()
    t = threading.Thread(
        target=_poll_loop,
        args=(cache or _SweepCache(), queue.Queue(), 0, 0, 1000, 0.001),
        kwargs={"config_cache": cfg, "shutdown_event": shutdown},
        daemon=True,
    )
    t.start()
    assert board.done.wait(10.0)
    shutdown.set()
    t.join(5.0)
    return board, cfg.snapshot()


def test_one_corrupt_frame_is_not_a_link_loss(monkeypatch):
    board, snap = _run(monkeypatch, [None, 1, None, None])
    st = snap["config"]
    assert st["psu_enabled"] is True and st["i_max_ma"] == 300
    # only the first-connect send of the non-default range
    assert board.sent == [{"vin_range": "mid", "vout_range": "low"}]


def test_a_reboot_during_a_sweep_ends_it(monkeypatch):
    class Rebooted(_ScriptedBoard):
        polls = 0

        def poll_sweep_progress(self):
            self.polls += 1
            self.no_sweep_reported = self.polls > 1
            return (
                None
                if self.no_sweep_reported
                else SweepProgress(
                    index=0, voltage=1.0, current=1.0, active=True, final_point=False
                )
            )

    cache = _SweepCache()
    _run(monkeypatch, [], Rebooted, cache)
    snap = cache.snapshot()
    assert not snap.active and "restarted" in snap.command_error


def test_sustained_bad_frames_resync_once(monkeypatch):
    script = [None, *range(1, _BAD_FRAMES_LINK_DOWN + 1), None]
    board, snap = _run(monkeypatch, script)
    st = snap["config"]
    assert st["psu_enabled"] is False and st["psu_open_loop"] is False
    assert st["i_max_ma"] == 1000 and st["vin_range"] == "mid"
    assert len(board.sent) == 2  # first connect plus one resync
    assert "board restarted" in snap["last_error"]


class _Src:
    def __init__(self):
        self.fail = False

    def configure(self, **kw):
        if self.fail:
            raise RuntimeError("no ack")


def _flap(sync, src):
    sync.observe(src, False)
    sync.observe(src, True)


def test_second_restart_resets_again():
    cfg, src = _ConfigCache(), _Src()
    sync = _BoardSync(cfg)
    sync.observe(src, True)
    for _ in range(2):
        cfg.update({"psu_enabled": True, "i_max_ma": 300})
        _flap(sync, src)
        st = cfg.snapshot()["config"]
        assert st["psu_enabled"] is False and st["i_max_ma"] == 1000


def test_failure_is_logged_once_for_many_retries(caplog):
    cfg, src = _ConfigCache(), _Src()
    sync = _BoardSync(cfg)
    sync.observe(src, True)
    src.fail = True
    sync.observe(src, False)
    with caplog.at_level(logging.WARNING, logger="scripts.curve_tracer.poll"):
        for _ in range(5):
            sync.observe(src, True)
    assert sum("re-send failed" in r.message for r in caplog.records) == 1


def test_restart_notice_only_after_a_resync():
    cfg, src = _ConfigCache(), _Src()
    sync = _BoardSync(cfg)
    sync.observe(src, True)
    assert cfg.snapshot()["last_error"] is None
    _flap(sync, src)
    assert "back to their defaults" in cfg.snapshot()["last_error"]
