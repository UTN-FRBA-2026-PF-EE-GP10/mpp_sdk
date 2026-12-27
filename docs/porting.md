# Port a tracker to the Pico

A tracker is written and tested in Python first. This page gives the steps to move it to the RP2040.
Do them after the tracker is frozen: a later change in Python means a change in Rust too.

## What exists

| Crate or file | Content | On a Pico |
| --- | --- | --- |
| `firmware/mppt-po` | P&O in integer math | used by the other crates |
| `firmware/mppt-aee` | AEE (both settings) | yes, `pipico_board` runs it |
| `firmware/mppt-probe` | Probe&Track | no, host tests only |
| `firmware/pipico_board/src/mode_tracker.rs` | runs one tracker in a 100 ms task | runs AEE only |

## 1. Write the crate

Copy the layout of `firmware/mppt-probe`: a `no_std` library with `Config` and `step(v_mv, i_ma) -> duty`.

- Units: V in mV and I in mA as `u16`, duty as a `u16` where 65536 is 1.0.
- No floats and no allocation. Keep the state to a few values.
- Raising duty lowers the panel voltage.
- Put the frozen settings of `BENCH_TUNING` (`harness/common.py`) in `Config::BENCH`.
- Look for comparisons that are exactly on a threshold. Floats and integers can give different answers there.

## 2. Prove that it matches Python

Record what the Python class does on simulated strings, and replay it in Rust.

- Write a generator like `scripts/gen_probe_traces.py`: rows of `v_mv, i_ma, duty`.
- Write `tests/replay.rs` like the one of `mppt-probe`. Ask for an equal duty, or state the tolerance and why.
- Use more than one set of settings, so that each branch runs.
- Optional: a Quint model and its traces ([model checking](quint.md)).

```sh
cargo test --release
```

Run it in the crate folder. Add a job to `.github/workflows/firmware.yml` and an entry to
`.github/dependabot.yml`.

A replay shows that both codes give the same answers on the same readings. It does not show that the tracker is
right, or that the board gives those readings.

## 3. Run it on the board

`pipico_board` runs one tracker. To run a new one:

- Add the crate to `firmware/pipico_board/Cargo.toml`.
- In `mode_tracker.rs`, replace the AEE type, its `Config` and `searching()`, and rename the `aee` field.
  Two parts there are AEE only: `Config::BENCH_V2`, which the start value can ask for, and `duty_ppm`. Remove the
  first and convert the start value (per mille) to the duty unit of your crate.
- Keep the stop rules: the task stops on a lost link, a duty frame from the host, a cutoff or a stale reading.
- The SPI frames do not change. They carry the duty, V and I of the last step.
- Build and flash as in `firmware/pipico_board/README.md`. Commit `Cargo.lock` too: CI builds with `--locked`.
- Change `scripts/pico_tracker.py` so that it replays the run through your Python class. Give the class the
  settings rounded to the units of the crate, as your fixture generator does (for a `u16` duty, `k / 65536`).
  With the unrounded values a correct port shows differences that add up.

Do the first run with the lamp off, then with light at a low power. Compare the duties with Python on the
recorded readings. One run that matches is a check of the port, not a comparison between trackers: for that, use
a paired preset ([methodology](methodology.md)).
