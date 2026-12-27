# Dimmer link

The halogen lamp lights the panels. The Pi sets its firing angle `alpha` through the Pico.

```text
Pi (SPI0 master) --SPI--> Pico (SPI1 slave, I2C master) --I2C--> dimmer ESP32-C3 (I2C slave) --> TRIAC --> lamp
```

- The wire format of the I2C side lives in one crate: `firmware/dimmer-link`.
  The Pico firmware and the dimmer firmware both use it.
- The Pi side uses two SPI commands, listed below.
- The dimmer uses the ESP-IDF v2 I2C slave driver (`firmware/esp32c3-dimmer/src/i2c_slave.rs`).
  The driver leaves the glitch filter at zero. The firmware sets it to 7 clock cycles on SCL and SDA.
  Without the filter the slow SCL edges of this bus make the dimmer miss its address (NACK).

## Wiring

Connect one of the Pico board I2C headers (J5 or J8) to the dimmer connector J1.

| Pico board J5 / J8 | Net | Dimmer J1 | Net |
| --- | --- | --- | --- |
| 1 | +3.3V | 1 | 3V3 in |
| 2 | GNDA | 2 | GND |
| 3 | I2C_SDA (GPIO5) | 3 | SDA (ESP32-C3 IO6) |
| 4 | I2C_SCL (GPIO6) | 4 | SCL (ESP32-C3 IO7) |

- The Pico board has 4.7 kohm pull-ups on both lines. The dimmer has none. Keep the cable as short as you can.
- J1 pin 1 powers the ESP32-C3. The dimmer design asks for a regulated 3.3 V supply of at least 1 A.
  Power the dimmer from its own supply and leave pin 1 open on the Pico side,
  unless you checked the spare current of the Pico board 3.3 V rail.
- Connect the grounds. The dimmer ground is the isolated SELV side. The mains side stays behind the optocouplers.
- Firmware updates of the dimmer do not use this link. Flash over USB.
  The update over Wi-Fi is disabled: see [dimmer_ota.md](dimmer_ota.md).
- On the RP2040, GPIO5 is only I2C0 SCL and GPIO6 is only I2C1 SDA.
  No I2C block can drive this pair as SDA and SCL, so the Pico firmware drives the pair in software.

## I2C frames

- 7-bit address `0x2A`, about 20 kHz, Pico is master. The clock is slow because the cable is long and fixed.
- All values are big-endian. The CRC is CRC-8, polynomial `0x07`, init `0xFF`, the same as the SPI link.

Command (master writes 4 bytes):

```text
[ CMD | ARG_H | ARG_L | CRC ]
```

| CMD | Name | ARG |
| --- | --- | --- |
| `0x01` | Set alpha | alpha in 0.01 degree. `0` is full on, `18000` is off. Above `18000` is rejected. |
| `0x02` | Request status | `0` |

Status (master reads 10 bytes, at least 3 ms after Request status):

```text
[ 0xD3 | FLAGS | ALPHA_H | ALPHA_L | FREQ_H | FREQ_L | BAD_FRAMES | BUDGET_S | VERSION | CRC ]
```

- `FLAGS` bit 0: mains present. Bit 1: locked to the mains. Bit 2: lamp switched off by the timeout.
  Bit 3: exposure limit tripped (see [Exposure limit](#exposure-limit)).
- `ALPHA` is the angle the dimmer really fires at, after its own limits. `0xFFFF` means it does not fire.
- `FREQ` is the mains frequency in 0.01 Hz. It is `0` without mains.
- `BAD_FRAMES` counts rejected commands (wraps). A rising value means a noisy cable.
- `BUDGET_S` is the exposure budget in seconds, at most 255.
  Not tripped: lamp-on time left before a trip.
  Tripped: seconds until the dimmer has cooled.
  `0` while tripped means cooled, waiting for an OFF.
- `VERSION` is `PROTOCOL_VERSION` of `dimmer-link`, now 2. It stays at byte 8 in later versions.
- The CRC covers bytes 0 to 8.

## Protocol version

The two boards are flashed one at a time, so their wire formats can differ.

- The Pico commands the dimmer only when a status from the last 2 s shows its own version.
  Without it the Pico sends nothing, and the dimmer timeout turns the lamp off. It still polls the status.
  An OFF from the Pi is always forwarded.
- When that status is lost during a lamp on, the Pico drops the request.
  It takes a new one only after an OFF from the Pi. Until then the `0xD2` reply has bit 0 clear.
  `lamp_window` then raises `DimmerRefused`, and its OFF ends the block.
- Version 1 had a 9 byte status with magic `0xD1` and no `VERSION` byte. The Pico reads it as version 1.
- On a mismatch the Pico logs one defmt warning with both versions.
  The `0xD2` reply has bit 5 set and bit 0 clear. The Pi and `/api/dimmer` report a version mismatch,
  not a missing link.
- An old Pico with a new dimmer cannot check the version. Its status CRC fails, so it reports no link,
  but it still forwards alpha. Flash both boards together.
- Raise `PROTOCOL_VERSION` when the meaning or the layout of a frame changes.

## Safety

The bench tests are in [dimmer_bench.md](dimmer_bench.md).

**What the safety rests on.**

- The dimmer turns the lamp off by itself 2 s after the last valid Set alpha, whatever frame is lost.
  A broken cable or a dead Pico end this way.
- A lost OFF from the Pi, or a dead Pi, can take up to about 5 s: the Pico repeats the last alpha until its
  3 s host timeout, then the 2 s dimmer timeout runs.
- The OFF confirmation below does not switch anything off faster than that. It only tells the operator.
- No firmware can stop a shorted TRIAC. A physical switch or the mains plug must be in reach.

- The dimmer is off after boot.
- Wi-Fi is off: the [update over Wi-Fi](dimmer_ota.md) is disabled.
- The Pico repeats the last Set alpha every 500 ms.
  The dimmer turns the lamp off after 2 s without a valid Set alpha.
- The dimmer checks this timeout in its own loop, not in the I2C code, so a stalled I2C driver cannot keep the lamp on.
  The timeout also releases the full-on state.
- A new valid Set alpha clears the `TIMED_OUT` flag and the lamp follows the new angle.
- The Pi repeats `0xD1` every 0.2 s while the lamp is on (at most every 0.3 s).
  The Pico drops the request after 3 s without a valid `0xD1`.
  It also treats about 0.5 s without any SPI frame as a lost link and drops the request at once,
  so a slower keepalive makes a lit lamp flicker.
  A stopped or crashed Pi program switches the lamp off.
- An OFF from the Pi stays pending on the Pico until the dimmer confirms it (see [OFF confirmation](#off-confirmation)).
- At boot and after a dropped request, the Pico sends no Set alpha.
  The lamp goes off through the 2 s dimmer timeout.
- After every idle OFF the Pico stops sending, so `TIMED_OUT` shows 2 s later. This is normal.
- A sweep or run with `lamp` fails when a decoded status during the measurement has bit 0 clear.
  The lamp may have been dark. A failed status read alone does not fail it.
- The dimmer firmware limits the firing delay, so the real range is 30 to about 153 degrees at 50 Hz.
  Full on (`0`) and any angle below 30 degrees fire at 30 degrees. With the 1500 W halogen lamp that
  is above the board and fuse ratings (see [Lamp power](#lamp-power)). `18000` (off) is the exception.
  Read `ALPHA` in the status to see the real value.
- A lamp that is on for no reason is a fire risk. Keep the lamp under watch while the link is new.

## OFF confirmation

An I2C ACK only says that the bytes arrived. So an OFF is checked end to end, on both links.

Pico to dimmer:

- An OFF stays pending until the dimmer confirms it.
- Confirmation is 2 status reads in a row, after an ACKed OFF, that decode correctly and show `ALPHA` = `0xFFFF`.
  Two reads are needed because the dimmer reply can be one frame old.
- The Pico also sends the OFF at least 3 times.
- While pending, it sends the OFF and reads the status about every 100 ms.
- A new on-request from the Pi cancels the pending OFF.

Pi to Pico (the SPI frame of the OFF can be lost too):

- After an OFF the Pi waits for 2 new status reads with `link_ok`, `SET` = `18000` and no applied angle.
  A status read before the OFF does not count.
- It sends the OFF again every 0.5 s while it waits, for at most about 4 s.
- Without confirmation the lamp state is unknown. The server and the scripts say so: **unplug the lamp**.
- `ALPHA` is also `0xFFFF` without mains or lock. The lamp cannot light then.

## Exposure limit

The lamp is open loop, so the dimmer limits how long it may be on.
The limit lives on the dimmer, the last part before the mains.
It does not depend on the Pico or the Pi.
A stalled dimmer main loop stops the limiter and the deadman.
The task watchdog then resets the chip, and the lamp is off after a reset.

- The dimmer keeps a "heat" counter in milliseconds.
  It counts the time the lamp is *commanded* on, not the time it really fires.
  So it also runs with no mains, and you can test it on the bench with no mains.
- The counter rises 1 ms per ms while the lamp is commanded on.
  It falls `EXPOSURE_COOL_RATE` (4) ms per ms while the lamp is off, and never goes below 0.
  So a full counter (120 s) is empty after 30 s of rest.
- At `EXPOSURE_MAX_ON_MS` (120 s) the dimmer trips.
  It forces the lamp off at once (in its 10 ms loop) and latches the trip.
- While tripped, every on-command is refused and the lamp stays off.
- The trip clears only when both are true:
  the counter is at or below `EXPOSURE_RESUME_MS` (0, so 30 s after the trip),
  and the host sent an explicit OFF after the trip (`SetAlpha(18000)`).
  An OFF that arrives early is remembered,
  until a new on-command arrives (refused): then send OFF again.
  The deadman and the trip itself do not count as that OFF.
  So a host that keeps sending its old angle never restarts the lamp by itself.
  It must send OFF, then ask again.
- The Pico sends OFF only when the Pi asked for it.
  The dimmer counts that as the acknowledgment.
  After a crashed or silent host, the latch stays until the host sends OFF.
- The time between two loop ticks is counted when a command arrives,
  so fast on and off toggling does not hide the on time.
- The long-run duty is at most 80 percent.
  Short windows (about 10 s) can repeat until the counter is full.
- The fast cool-down is a choice to shorten measurement sessions. It is not backed by a
  thermal test: at 59 percent the lamp takes about the 1000 W board rating (estimate).
  Run long sessions only with a person in the room who can cut the mains.
  A shorted triac keeps the lamp on, and no software can stop it.
- The counter is in RAM only.
  A dimmer reset clears it and the trip.
  The lamp is off after a reset.
  But a reset shorter than about 2 s can go unseen by the Pico:
  it then sends the old request again, with a fresh counter.
  The lamp window of the Pi still ends it.
- Status: flag bit 3 and `BUDGET_S`.
  The Pico copies them to the Pi (SPI reply flag bit 4 and byte 7).
- Only the tripped bit says the lamp is blocked.
  `BUDGET_S` can be `0` while the lamp is still allowed
  (heat between 119.5 s and 120 s).
- When `link_ok` is `0`, the tripped bit and `BUDGET_S` are unknown.
  The Pico sends `0` and `0`.
  The other dimmer flags keep their last values.
- `BUDGET_S` stops at 255 s if `EXPOSURE_MAX_ON_MS` is ever raised above 255 s.

To change the limits after a bench thermal test:

- Edit `EXPOSURE_MAX_ON_MS` and `EXPOSURE_RESUME_MS` in `firmware/dimmer-link/src/lib.rs`.
- Keep `EXPOSURE_RESUME_MS` below `EXPOSURE_MAX_ON_MS`.
- Run `cargo test` in `firmware/dimmer-link`.
- Build and flash the dimmer again.
- Flash the Pico and the dimmer together. See [Protocol version](#protocol-version).
- Check the Python side: its window limit mirrors `EXPOSURE_MAX_ON_MS`.

## SPI commands (Pi to Pico)

Both use the 12-byte SPI frame of the Pico firmware, with the usual CRC (see
`firmware/pipico_board/README.md`).

| CMD | Name | MOSI |
| --- | --- | --- |
| `0xD1` | Set dimmer alpha | `[ ALPHA_H \| ALPHA_L \| CHECKSUM \| 0xD1 \| 0 x 8 ]`. The Pico ignores a value above `18000`. |
| `0xD2` | Request dimmer status | `[ 0 \| 0 \| CHECKSUM \| 0xD2 \| 0 x 8 ]` |

The reply to `0xD2` is in the MISO of the next exchange, like the sweep progress poll:

```text
[ 0xD2 | FLAGS | SET_H | SET_L | APPLIED_H | APPLIED_L | AGE | BUDGET_S | CHECKSUM | ACK | 0x00 x 2 ]
```

- `FLAGS` bit 0: the I2C link works (a status read succeeded in the last second).
  Bits 1 to 3 are the dimmer flags from above, shifted up by one:
  bit 1 mains, bit 2 locked, bit 3 timed out, bit 4 tripped.
  Bit 5: protocol version mismatch. Bit 0 is then clear.
  Bit 6: the Pico restarted by itself. It is set while the boot came from a watchdog reset and the uptime is
  under 60 s, also when bit 0 is clear. A host OFF does not clear it. An older firmware never sets it.
  The automated session then does not retry: it pauses for the operator.
- `BUDGET_S` (byte 7) is the budget from the I2C status.
  Without a good status read in the last second, `BUDGET_S` is `0` and the tripped bit is clear.
  Bit 0 then tells that the data is old.
- The CRC covers bytes 0 to 7, then `ACK` (byte 9), then byte 10 (`SETTLED`, always `0` here), in that order.
  Every MISO frame does the same.
- `SET` is the alpha the Pico holds now.
  It is the last alpha the Pi sent, or `18000` after a timeout or a link loss. `APPLIED` is the angle the dimmer reported.
- `AGE` is the time since the last good status read, in 100 ms units, saturating at 255.

**Lost frames.** The Pico often loses the first SPI frame after an idle gap, and frames with no pause between
them. The Pi sends each `0xD1` and `0xD2` frame twice with a 5 ms pause. A repeat of `0xD1` changes nothing.
The cause in the Pico SPI slave is not known yet.

## Lamp power

For a resistive lamp the power fraction at angle `alpha` is `P = 1 - alpha/pi + sin(2 alpha)/(2 pi)`.

The firmware caps the lamp at 30 degrees (`ALPHA_MIN_APPLIED`), 97 % of a resistive load. The server
refuses power above 0.97116 by default (`--lamp-max-power`, `LAMP_MAX_POWER`). The power values of the API are
resistive-load fractions.

A halogen filament changes its resistance, so its power is about P ~ Vrms^1.55, not Vrms^2. Estimate for
the 1500 W lamp (not measured, confirm with a meter): 300 W is about 130 degrees, 500 W about 115 degrees,
and the cap (30 degrees) gives about 1470 W and 6.8 A at 220 V, 1570 W and 6.9 A at 230 V.

**Warning.** The cap is above the 1000 W board rating and the 6.3 A fuse rating. The exposure limiter counts
time only, not power.

**Soft start.** After off, after boot and after a new zero-cross lock the firmware starts at 150 degrees and
moves to the target in equal steps of the firing delay (80 half-cycles to the cap, 0.8 s at 50 Hz). A command
for more power ramps the same way. Less power and off apply at once. The cap applies during the ramp.
`APPLIED` in the status moves during the ramp.

## Python use

- `SpiMcuSource` sends the commands.
- Every "lamp on" has a deadline: `max_on_s` (default 60 s, at most 120 s, else `ValueError`).
  The lamp is open loop, so a lamp that stays on by mistake is a fire risk.
- A thread repeats the last alpha every 0.2 s (the `dimmer_keepalive_s` argument, at most 0.3 s).
  At the deadline the same thread sends OFF and stops, also if the caller hangs.
- A new `set_dimmer_*` call starts a new deadline. `dimmer_window_left_s()` gives the time left
  (`None` when the lamp is off).
- `lamp_window(power=...)` or `lamp_window(alpha_deg=...)` is the safe way to use the lamp.
  It sets the lamp, then waits up to 1.5 s (poll every 0.25 s) for a valid status with `link_ok`.
  It always sends OFF when the block ends (3 tries), also on an exception or Ctrl-C.
  It raises `DimmerRefused` (after OFF) if the link is not confirmed or the dimmer reports `tripped`.
  `timed_out` is not checked: the Pico reports it from a cache that can be 1 s old.
- If `dimmer_status()` shows `tripped` while the host thinks the lamp is on, it sends OFF.
  That OFF is the acknowledgment the dimmer needs before it accepts "on" again.
- `tripped` and `budget_s` are unknown when `link_ok` is false (the Pico sends 0 and 0).
  `budget_s == 0` does not mean blocked: only `tripped` does.
  Only an OFF from the Pi acknowledges a trip: the Pico sends none by itself.
- `close()` and `dimmer_off()` stop the thread and send OFF. They do not wait for a confirmation.
  `close(lamp_off=False)` sends no OFF: use it only in a process that never turned the lamp on.
- `confirm_dimmer_off()` waits for the dimmer to show the lamp dark (see [OFF confirmation](#off-confirmation)).
  It returns `False` if it cannot. `lamp_window` calls it and raises `RuntimeError` when the block itself
  did not fail.
- `scripts/dimmer_set.py` does the same from the command line.
  A command that turns the lamp on needs `--hold`; `--max-on-s` sets the longest time it stays on.
  `--status` sends no OFF, so it does not cut a lamp that another process holds.
  The status line shows `tripped` and `budget_s`.

```python
with SpiMcuSource() as src:
    with src.lamp_window(power=0.5, max_on_s=10.0):
        measure()  # the lamp is on here and off afterwards
    print(src.dimmer_status())
```
