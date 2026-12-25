# Dimmer bench tests 0 and 1: the link, no mains

These two tests run with **no mains and no lamp**. Read the
[safety rules](dimmer_bench.md#safety-rules) and the [test order](dimmer_bench.md) first.

## Test 0: Pico to dimmer link, no mains, no lamp

Purpose: test the link, the timeouts and the exposure limiter with no mains. The limiter counts the
commanded state, not real firing, so every part works with no mains.

Order of work. Do these steps in this order and do not connect mains before the last one:

1. Flash the ESP32-C3 dimmer (J2 unplugged, no lamp).
2. Wire I2C from the dimmer to the Pico (J1 pins 2, 3 and 4).
3. Run Test 0 and read the result.
4. Only after Test 0 passed: go on to mains (Test 2, then Test 2b).

Preconditions:

- J2 (mains) unplugged. No lamp. J3 empty. JP1 as in the firmware README for the SELV-only case.
- The dimmer is powered from its own 3.3 V supply. J1 pins 2, 3 and 4 go to the Pico board.
  Leave pin 1 open on the Pico side (see [dimmer_link.md](dimmer_link.md)).
- The Pico and the dimmer run firmware from the same commit. The Pi can reach the Pico over SPI.
  Flash BOTH boards: they must have the same protocol version. Flash the dimmer with J2 unplugged,
  J1 disconnected and JP1 removed (see `firmware/esp32c3-dimmer/README.md`):
  `cd firmware/esp32c3-dimmer && cargo run --release`. Flash the Pico as in `firmware/pipico_board/README.md`.
- The Pi side keeps the lamp alive every 0.2 s. The Pico turns the lamp off after about 0.5 s without any
  SPI frame, so a keepalive of 1 s would make a lit lamp flicker. Use the current Pi code.
- Optional: a multimeter on FIRE (GPIO4, SELV side). It must stay at 0 V.

Steps and expected readings. Run `uv run python3 scripts/dimmer_bench.py --out test0.json`,
or one check at a time with `--only`.

| Check name | What it does | Expected reading | Pass when |
| --- | --- | --- | --- |
| `link` | Reads the status 3 s. | `link_ok` true. `mains` and `locked` false. | All reads valid and as expected. |
| `alpha` | Sets 90 deg, reads back, sets 180 deg, reads back. | `set_alpha_deg` follows. `applied_alpha_deg` is None. | Both read-backs match. |
| `stable` | Polls the status for a minute (`--stable-s`). | `link_ok` always true. | No failed read, status age at most 1.5 s. |
| `host-timeout` | Holds 90 deg in a second process, kills it. | `set_alpha_deg` goes to 180. | At 180 within about 4.5 s and stays there. |
| `i2c-unplug` | You unplug the I2C cable on a prompt. | `link_ok` false. | False within 4 s of your Enter. Back after you plug it in. |
| `spi-unplug` | You unplug the SPI cable on a prompt. | After you plug it back, set angle is 180. | Stays 180 over 4 s. |
| `deadman` | You unplug I2C for 4 s on a prompt. | `timed_out` seen after the plug-in. | Seen, or `INCONCLUSIVE` (see below). |
| `budget-fall` | Commands 90 deg, polls 10 s. | `budget_s` falls about 1 per second. | Slope 0.8 to 1.2 s per s. |
| `budget-rise` | Lamp off, polls 12 s. | `budget_s` rises about 4 per second. | Slope 3.2 to 4.8 s per s. |
| `trip` | Commands on until the trip. | `tripped` after about `budget_s` seconds. | See the limiter steps below. |
| `no-restart` | Streams on-commands past the cool-down. | Still `tripped` and `budget_s` 0. | Then clears after the OFF. |
| `reset-clears` | You reset the dimmer on a prompt. | `budget_s` back to about 120. `tripped` clear. | Both true. |

Notes for the timeouts:

- Pico timeout: the Pico drops the request after 3 s without a valid `0xD1`, and `set_alpha_deg`
  shows 180. The status comes from a cache up to 1 s old, so the limit in the script is 4.5 s.
  The Pico sends no OFF to the dimmer: the lamp goes off through the 2 s dimmer timeout,
  so about 5 s after the last `0xD1`. The applied angle can lag 1 s more.
- I2C unplug: the Pico marks the link bad after about 2 s. Your Enter press is the start time,
  so the measured time has about 1 s of human delay.
- SPI unplug: the Pi cannot read the Pico while the cable is out. The script kills the holder
  process, so the Pico sees a stopped host. This cannot tell a lost SPI link from a host timeout.
  To see the link-loss latch itself, watch the Pico log on its debug port.
  The lamp goes off through the 2 s dimmer timeout.
- Dimmer deadman (2 s): the Pico repeats the angle at once after the I2C cable is back,
  and that clears `timed_out`. The Pi may never see the flag. Then the result is `INCONCLUSIVE`.
  Check the flag on the dimmer USB log (it logs the timeout). Do not count `INCONCLUSIVE` as a pass.
- Bad frames: the dimmer counts `BAD_FRAMES`, but the Pico does not send it to the Pi.
  The `stable` check cannot see it. Read it in Test 1 (dimmer USB log or logic analyser).

Limiter steps (the `trip` and `no-restart` checks). Total time is about 7 minutes. The lamp is only
commanded, never lit, so no mains is needed.

1. Start with a full budget (wait 2 minutes after earlier checks). The script reads `budget_s`.
2. `trip`: it commands 90 deg in windows of 30 s, renewed every 10 s. It reads the status every second.
   `tripped` must be set at about `budget_s` seconds after the start (120 s from full).
   The host sends OFF when it sees `tripped`. That OFF is the acknowledgment.
3. `trip` then sends a new on-command. The dimmer must refuse it: `tripped` stays set.
4. The OFF came before the cool-down. The dimmer must remember it. `tripped` must clear at about
   the trip time plus the `budget_s` wait that the trip read showed (about 30 s). Not before.
5. After the clear, a new on-command must be accepted: `tripped` false and `budget_s` falls.
6. `no-restart`: it streams on-commands for the whole budget, plus the cool-down. It does not read the status
   (a read that sees `tripped` makes the host send OFF). Then one read must show `tripped` set with
   `budget_s` 0: cooled and waiting for an OFF. The stream alone must not restart the lamp.
   After the read the host sends OFF, and `tripped` must clear within 4 s.
7. `reset-clears`: use it when the budget is below 118. Press the EN button on the ESP32-C3 or
   cycle its power. After about 5 s the link is back, `budget_s` is about 120 and `tripped` is clear.
   Do this with the dimmer log open too.

Write down: the `--out` JSON file, the measured times (Pico timeout, I2C loss, trip time, re-arm time),
the commits of both firmwares, and anything strange (a flickering `link_ok`, a read that fails).

Fail means: stop, do not go on to mains. Fix the cause first. A `FAIL` of `trip` or `no-restart` means the
limiter does not work as designed, so Tests 2 and 3 must wait.

## Test 1: software I2C master timing on the Pico board

Purpose: the board wires SDA to GPIO5 and SCL to GPIO6. No hardware I2C block of the RP2040 can use
that pair, so the Pico firmware drives it in software. Check that the signals fit I2C standard mode.
The firmware clocks at about 20 kHz.

Preconditions:

- Test 0 passed. Still no mains and no lamp.
- A scope or a logic analyser (at least 8 MHz sample rate) on J5 or J8, pins 3 (SDA) and 4 (SCL),
  ground on pin 2 (GNDA). The 4.7 kohm pull-ups of the Pico board are in place, with the cable that the bench uses.
- The dimmer USB log open (`log::info!` output), to read the bad frame counter.

Steps:

1. Trigger on a start condition (SDA falls while SCL is high). Capture one status read.
2. Measure the SCL frequency. Write it down.
3. Measure these against the I2C standard mode limits: start hold time (4.0 us minimum),
   stop set-up time (4.0 us minimum), SCL low time (4.7 us minimum), SCL high time (4.0 us minimum).
4. Measure the SCL and SDA rise time (30 to 70 percent of the supply). With 4.7 kohm and the cable
   capacitance it must stay below 1000 ns. Check that the logic levels reach 3.3 V.
5. Decode the frames if the analyser can. Check the address `0x2A`, the ACK bits and the CRC bytes.
6. Poll the status for 10 minutes: `uv run python3 scripts/dimmer_set.py --status` in a loop, or
   `uv run python3 scripts/dimmer_bench.py --only stable --stable-s 600`.
   Read `BAD_FRAMES` on the dimmer log before and after.
7. Old status frame after a skipped read. The dimmer keeps one status frame in its TX buffer.
   If the master skips a read, the next read gets the old frame. To provoke it:
   - Run the 1 s status polling from the Pi.
   - Pause the Pico status reads for a moment (for example stop the Pico log or hold the Pico in
     a debugger for 1 s), or on the analyser look at two consecutive status reads after a read that was skipped.
   - Change the alpha (for example 90 deg to 180 deg) and look at how many status reads pass before
     `set_alpha_deg` and `ALPHA` in the status follow.
   - A lag of one frame (about 0.5 s with the Pico 500 ms status period, 1 s on the Pi side) confirms the
     old frame. Write down the lag. The lamp is safe either way, because the deadman runs on the dimmer.

Expected readings and pass criteria:

- SCL frequency: about 20 kHz or lower, and stable. Pass when the timing limits hold.
- Start and stop timing: each value is inside the limits above.
- Rise time: below 1000 ns on both lines.
- Bad frames: the counter does not rise over 10 minutes. Pass when it stays still. A rising count means a noisy cable
  or bad timing.
- Old frame: not a pass or fail test. It is a measurement. Write down whether the lag exists.

Write down: the scope or analyser screenshot (SELV side only, no serial numbers in the picture),
the values above, the bad frame count before and after, the lag result.
