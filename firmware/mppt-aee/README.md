# mppt-aee

AEE (ant explore-exploit) global MPPT for the RP2040, as a `no_std` crate with no dependencies.
It is a port of `mpp_sdk/algorithms/explore_exploit.py`. `pipico_board` can run it (`src/mode_tracker.rs`).

- API: `AntExploreExploit::new(Config)` and `step(v_mv: u16, i_ma: u16) -> u16` (next duty, 0..=65535 is 0..1).
- Integer math only, no alloc. Raising duty lowers the panel voltage (SEPIC).
- `Config::BENCH`: the frozen bench settings (`BENCH_TUNING["AEE"]`), duty limits 0.1 to 0.9.
- `Config::DEFAULT`: the defaults of the Python class.
- Limits: `memory_size` up to 8, `restart_samples` 1 to 7, 20 points per search. Larger values are cut.

## How it follows Python

- Power is `mV * mA` in a `u32`. Ratios are in permille, so the comparisons have no rounding.
- The internal duty is a Q60 `u64`. Sums are rounded to 53 bits, as `f64` does.
  This is needed: a duty jump of exactly 0.1 waits one more step or not, by the `f64` rounding.
- Pheromone scores are Q60. After about 55 searches without a deposit a score becomes zero.
  Python keeps the order of such scores, this crate does not.
- Pheromone scores saturate at 16 (Q60). This matters only for `evaporation` above about 0.94.
  `BENCH` reaches about 1.9.
- P&O compares powers for equality. Python rounds `V * I` in volts and amperes, this crate does not.
  An exact power tie can send the two on different paths, so a hardware comparison will not always match exactly.
- The interpolation in `_duty_for` divides in mV. Python divides in volts, so the last bits can differ.
- A comparison that is exactly on a threshold can differ, because Python rounds volts and amperes.

## Cross-check with Python

`scripts/gen_aee_traces.py` writes `tests/fixtures/*.csv` (`v_mv,i_ma,duty_counts`).

| File | Source | Settings |
| --- | --- | --- |
| `aee_bench.csv` | All AEE runs of the 2026-12-26 comparison and replication datasets | `BENCH` |
| `aee_sim_bench.csv` | Simulated strings: light steps, moving shade, dark, ramp, flicker | `BENCH` |
| `aee_sim_default.csv` | The same scenarios | `DEFAULT` |

`tests/replay.rs` feeds V and I to the Rust code. On every row, the duty must be the Python duty rounded
to a whole `u16` count (tolerance 0.501 counts).
`tests/test_gen_aee_traces.py` fails if the committed fixtures differ from the script output.

```sh
uv run python scripts/gen_aee_traces.py
cargo test --locked -- --nocapture
```

## Not measured

Flash size, RAM use and time per step on the Pico are not measured.
