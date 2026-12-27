# AEE running on the RP2040, with light

One run of 20 s and 200 steps with AEE executing on the microcontroller board (`scripts/pico_tracker.py`), not on the
Raspberry Pi. Two panels in series, panel B at 57 degrees, lamp at 59 %. The current was read in whole mA.

Each sample has the time `t` [s], the panel voltage `v` [V], current `i` [A] and duty `d`. The run shows that the Rust
port runs on the converter. It is one run and not a comparison: there is no reference sweep and no other tracker.
`tests/test_aee_on_pico.py` replays the readings through the Python class and compares the duties.
