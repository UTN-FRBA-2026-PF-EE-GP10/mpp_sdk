# mppt-probe

Probe&Track global MPPT for the RP2040, as a `no_std` crate.
It is a port of `mpp_sdk/algorithms/probe_and_track.py`. It uses [`mppt-po`](../mppt-po/README.md) for the P&O stage.

**It did not run on a Pico or on a converter.** `pipico_board` does not use it.

- API: `ProbeAndTrack::new(Config)` and `step(v_mv: u16, i_ma: u16) -> u16` (next duty, in counts of 1/65536).
- Integer math only, no alloc. Raising duty lowers the panel voltage (SEPIC).
- `Config::BENCH`: the frozen settings (`BENCH_TUNING["Probe&Track"]`), duty limits 0.1 to 0.9.
- `Config::DEFAULT`: the duty step and limits of `mppt-po`, with the restart settings of `BENCH`.
- There are always 3 probes. The Python class takes any number.

## Cross-check with Python

| Fixture | Made by | Replayed by |
| --- | --- | --- |
| `probe_sim_*.csv` | `scripts/gen_probe_traces.py`: simulated shaded strings, three settings | `tests/replay.rs` |
| `quint_probe_*.csv` | `scripts/quint_mppt.py traces`: traces of the Quint model | `tests/quint_replay.rs` |

The duty must be **exactly equal** on every row. Duties are whole counts, so the float reference has no
rounding difference. Python reads V and I in mV and mA here. In volts and amperes a comparison that is
exactly on a threshold, or an exact power tie, can differ.

```sh
uv run python scripts/gen_probe_traces.py
cargo test --locked
```

## Not measured

Flash size, RAM use and time per step on the Pico are not measured.
