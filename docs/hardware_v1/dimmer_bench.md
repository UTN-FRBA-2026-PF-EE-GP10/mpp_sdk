# Dimmer bench tests

This is the procedure to test the lamp dimmer chain on the bench, step by step:

```text
Pi --SPI--> Pico --I2C--> dimmer ESP32-C3 --> TRIAC --> lamp
```

> **Status (2026-12-25).** The automatic part of Test 0 passed (see
> `data/bench/no_light_checks_20261224/`). The manual unplug and reset checks did not run.
> The lamp has run on mains in measurement sessions, but the mains tests were not run step by step.
> Expect to correct limits and timings in them.
> Write down every difference. The protocol is in [dimmer_link.md](dimmer_link.md).

The order is a safety order. Each test adds one hazard. Do not start a test before the one before it passed.

| Test | What is connected | Hazard |
| --- | --- | --- |
| [0](dimmer_bench_link.md) | Pi, Pico, dimmer on a SELV supply. No mains. No lamp. | none |
| [1](dimmer_bench_link.md#test-1-software-i2c-master-timing-on-the-pico-board) | Same as Test 0, plus a scope or logic analyser on the SELV side. | none |
| [2](dimmer_bench_mains.md) | Mains and the 1500 W lamp, at low power, short windows, no panels. | mains, fire |
| [2b](dimmer_bench_mains.md#test-2b-20-minute-soak-with-the-lamp) | Same as Test 2, a 20 minute duty-cycle soak. No panels. | mains, fire, heat over time |
| [3](dimmer_bench_mains.md#test-3-1500-w-lamp-with-the-panels) | Mains and the 1500 W lamp, with the panels. | mains, fire, hot panels |

The dimmer firmware never fires earlier than 30 deg. For the 1500 W halogen lamp that is about
1470 W and 6.8 A at 220 V (estimate with P ~ Vrms^1.55, confirm with a meter). Full on and
early angles fire at 30 deg.

**Warning: this is above the 1000 W board rating and the 6.3 A fuse rating.**
After off, boot or a new zero-cross lock the firmware ramps from
150 deg to the target in about 0.8 s, so a cold filament gets no full inrush.

## Safety rules

Read these before every session.

- Read `hardware/dimmer/README.md` and the bring-up order in
  `firmware/esp32c3-dimmer/README.md`.
- The board switches lethal mains voltage. It is an uncertified prototype.
- Never touch the board, the lamp terminals or a probe while the mains is connected.
- Do not clip an earthed scope onto the mains side. Probe the SELV side only.
- A second person is present in Tests 2 and 3. That person can reach the plug.
- Have a way to cut the mains at once: a plug you can pull, or a switch on a multi-socket.
- Mains tests: put the mains side behind an isolation transformer or a GFCI, with a fuse in line.
- Never leave a lamp on and walk away. Never leave a lamp on while you read the screen.
- First energisation: if you have a 40-100 W incandescent lamp, use it first. If not, use the
  1500 W lamp with the TRIAC heatsink, the fuse and a meter. With the big lamp start at about
  300 W (130 deg) and go up in steps. The firmware cap (30 deg) is above the board
  and fuse ratings. Angles below about 65 deg take more than 1000 W (estimate).
  Do not use the lamp with the panels (Test 3) before Test 2 passed.
- If a check leaves the lamp on, or you do not know the lamp state: cut the mains first. Think after.
- If the exposure limiter trips: the dimmer already switched the lamp off. Do not try to force it on.
  Send OFF, wait for the cool-down (about 30 s), then continue.
- If you smell something, see smoke, or see the fuse blow: cut the mains, wait, check by eye
  and do not power the board again before you know the cause.
- The script always sends OFF at the end, on an error, on Ctrl-C and on SIGTERM.
  Do not trust this alone. Watch the lamp.

## Tools

- `scripts/dimmer_bench.py` runs the checks the Pi can see over SPI. `--help` lists the options.
- `scripts/dimmer_set.py` sets or reads the dimmer by hand.
- A session checklist: create a session from the template `dimmer-bench` in the workbench.
- Flash the Pico and the dimmer from the same commit. An old and a new version fail the CRC and the link reads as down.

```sh
uv run python3 scripts/dimmer_bench.py --list
uv run python3 scripts/dimmer_bench.py --out results.json            # all Test 0 checks
uv run python3 scripts/dimmer_bench.py --auto-only                   # no human steps
uv run python3 scripts/dimmer_bench.py --only trip --only no-restart
```

How the script reads results:

- Each check prints `PASS`, `FAIL` or `INCONCLUSIVE`.
- Exit codes: `0` all passed, `1` a check failed, `2` inconclusive (none failed), `3` refused to start,
  `130` interrupted.
- Without `--mains` the script refuses to command an angle if the status says `mains` is true.
- A second Python process holds the angle. The script kills it to test the timeouts. It applies the same mains
  rule and refuses to start without the mains state of its parent.
- Both processes share the SPI bus, so a status read can be split by a keepalive frame. The script retries.
- If the script gets SIGKILL while the child holds an angle, the child keeps it for at most 40 s, then sends
  OFF. Cut the mains if the lamp is lit.
- `no-restart` streams on-commands for the budget plus the cool-down with no status reads. Only the dimmer trip bounds
  it. Run it only with no mains (Test 0).
- `--out` writes every status read to a JSON file. Keep it with the session.

## Results table

Copy this table for each session.

| Test | Check | Result | Measured value | Date | Operator | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | link | | | | | |
| 0 | alpha | | | | | |
| 0 | stable | | | | | |
| 0 | host-timeout | | time to 180 deg: | | | |
| 0 | i2c-unplug | | time to link_ok false: | | | |
| 0 | spi-unplug | | | | | |
| 0 | deadman | | | | | |
| 0 | budget-fall / budget-rise | | rates: | | | |
| 0 | trip | | trip time, re-arm time: | | | |
| 0 | no-restart | | | | | |
| 0 | reset-clears | | | | | |
| 1 | SCL frequency | | kHz: | | | |
| 1 | start, stop, rise time | | | | | |
| 1 | bad frames, 10 min | | before, after: | | | |
| 1 | old frame after a skipped read | | lag: | | | |
| 2 | mains and lock | | Hz: | | | |
| 2 | applied angle range | | | | | |
| 2 | lamp power against alpha | | | | | |
| 2 | dark at 180 and after keepalive stop | | | | | |
| 2b | soak duty cycle, 20 min | | angle, window, budget at window end: | | | |
| 2b | heatsink temperature, lamp power drift | | start, end: | | | |
| 3 | short windows | | | | | |
| 3 | panel temperature and cooling | | | | | |

Use the session template `dimmer-bench` for the same list in the workbench.

## What this does not prove

- Most of these tests did not run as written. Their limits and times are design values, not measured values.
- A pass of Test 0 proves the logic with no mains, not that the lamp is safe on mains.
- The limiter counts commanded on time, not real power or temperature of the panels or lamp.
- A stalled dimmer main loop stops the limiter and the 2 s deadman. The task watchdog covers it (panic, reset,
  lamp off).
- The SPI reply does not carry the mains frequency or `BAD_FRAMES`.
- The SPI-unplug check cannot tell a lost SPI link from a host timeout.
- Lamp power against alpha is a model (`lamp_power_fraction`, resistive lamp). A cold lamp is not a pure
  resistor and the TRIAC adds leakage at low power.
- Short windows do not show what a long run does to the panels.
- One session is one sample. Repeat on another day before you trust the numbers.
