"""Re-sync of the Pico ADC ranges after a link loss, with a fake source."""

import pytest

pytest.importorskip("fastapi")

from scripts.curve_tracer.cache import _CONFIG_DEFAULTS, _ConfigCache  # noqa: E402
from scripts.curve_tracer.poll import _BoardSync  # noqa: E402


class FakeSrc:
    def __init__(self):
        self.sent = []
        self.fail = False

    def configure(self, **kw):
        if self.fail:
            raise RuntimeError("no ack")
        self.sent.append(kw)


def _flap(sync, src):
    sync.observe(src, False)
    sync.observe(src, True)


def test_first_connect_at_defaults_sends_nothing():
    cfg, src = _ConfigCache(), FakeSrc()
    _BoardSync(cfg).observe(src, True)
    assert src.sent == []


def test_first_connect_sends_non_default_ranges():
    cfg, src = _ConfigCache(), FakeSrc()
    cfg.update({"vin_range": "mid", "vout_range": "mid"})
    _BoardSync(cfg).observe(src, True)
    assert src.sent == [{"vin_range": "mid", "vout_range": "mid"}]


def test_flap_resends_ranges_once():
    cfg, src = _ConfigCache(), FakeSrc()
    sync = _BoardSync(cfg)
    sync.observe(src, True)
    cfg.update({"vin_range": "mid", "vout_range": "full"})
    _flap(sync, src)
    sync.observe(src, True)
    assert src.sent == [{"vin_range": "mid", "vout_range": "full"}]


def test_other_settings_reset_but_ranges_kept():
    cfg, src = _ConfigCache(), FakeSrc()
    sync = _BoardSync(cfg)
    sync.observe(src, True)
    cfg.update({"vin_range": "mid", "i_max_ma": 200, "ron_mohm": 9, "max31865": True})
    cfg.update({"psu_enabled": True, "psu_open_loop": True, "psu_fixed_duty": 0.9})
    _flap(sync, src)
    st = cfg.snapshot()["config"]
    assert st["vin_range"] == "mid"
    for k, v in _CONFIG_DEFAULTS.items():
        if k not in ("vin_range", "vout_range"):
            assert st[k] == v
    assert st["psu_enabled"] is False and st["psu_open_loop"] is False
    assert all(set(c) == {"vin_range", "vout_range"} for c in src.sent)


def test_psu_flags_end_false():
    cfg, src = _ConfigCache(), FakeSrc()
    sync = _BoardSync(cfg)
    sync.observe(src, True)
    cfg.update({"psu_enabled": True, "psu_open_loop": True})
    _flap(sync, src)
    st = cfg.snapshot()["config"]
    assert st["psu_enabled"] is False and st["psu_open_loop"] is False


def test_failed_resend_is_retried_and_reports():
    cfg, src = _ConfigCache(), FakeSrc()
    sync = _BoardSync(cfg)
    sync.observe(src, True)
    cfg.update({"vin_range": "mid"})
    src.fail = True
    sync.observe(src, False)
    sync.observe(src, True)
    assert "not re-sent" in cfg.snapshot()["last_error"]
    sync.observe(src, True)
    src.fail = False
    sync.observe(src, True)
    assert src.sent == [{"vin_range": "mid", "vout_range": "low"}]
    assert "board restarted" in cfg.snapshot()["last_error"]
    sync.observe(src, True)
    assert len(src.sent) == 1


def test_no_config_cache_is_a_noop():
    _BoardSync(None).observe(FakeSrc(), True)
