# Dimmer firmware

<!-- markdownlint-disable MD013 -->

Rust (ESP-IDF `std`) phase-control firmware for the 220 Vac halogen dimmer. The Pico controls it over I2C. Wi-Fi is off: [firmware updates over Wi-Fi](../../docs/hardware_v1/dimmer_ota.md) are disabled.

> **Mains voltage.** The dimmer is an uncertified prototype. Read the [design calculations](../../hardware/dimmer/docs/DESIGN_CALCULATIONS.md) and follow the bring-up order below. Never touch the board, the lamp terminals or any probe while it is connected to mains.

## What it does

- **Zero-cross (ZC, GPIO3):** the H11AA1 output is low while the mains voltage is high and pulses high around each zero crossing. The firmware takes the middle of each pulse as the true zero crossing, so the opto delay cancels out. The design estimate was about 2.2 ms, but on the first board the pulses are only **30–100 µs** wide; any width from 10 µs to 5 ms is accepted.
- **Noise filter:** GPIO3 has only the weak internal pull-up, so its edges are slow and noisy (about 70–100 false edges per second on the first board). After each edge the line is sampled four times over about 8 µs, and the edge is ignored if the level did not really change.
- **Lock:** firing starts only after 8 valid half-cycles in a row. Valid means 40–62.5 Hz and a pulse narrower than 5 ms. A single missed pulse (a gap of about two half-cycles) keeps the lock, because the crossing that ends it is real. Any other bad crossing stops firing at once; no edge for 30 ms counts as mains lost.
- **Firing (FIRE, GPIO4):** a 150 µs pulse to the MOC3052 at the delay that gives the requested **power** (not phase angle), using P = 1 − α/π + sin(2α)/(2π). 50 % power fires 5.0 ms after the crossing, 10 % at 7.4 ms. The delay is limited to 1.4–8.5 ms, so 99 % becomes 98.3 % and 1 % becomes 2 %. 0 % never fires. The power cap below comes before this.
- **Never late:** a pulse that would land less than 1 ms before the next crossing is skipped and counted, so a delayed pulse can never turn on the following half-cycle. A shot still pending at the next crossing is cancelled. A half-cycle more than 1 ms longer or shorter than the one before gets no pulse, because one of its ends may be a stray pulse.
- **Power cap:** the firing angle is never earlier than 30 degrees, also for full on (97 % of a resistive load). For the 1500 W halogen lamp that is about 1470 W and 6.8 A at 220 V (P ~ Vrms^1.55 estimate, confirm with a meter). This is above the 1000 W board rating and the 6.3 A fuse rating.
- **Soft start:** after off, after boot and after a new lock the firing angle starts at 150 degrees and moves to the target in about 0.8 s, so a cold filament gets no full inrush. A command for more power ramps the same way. Less power and off apply at once.
- **Exposure limit:** the time the lamp is commanded on fills a counter (`firmware/dimmer-link/src/exposure.rs`). After 120 s the lamp is forced off and every on-command is refused. The counter falls 4 s per second off. The trip clears after it falls to 0 (30 s) and the host sends an explicit OFF. Details and how to change the numbers are in the [dimmer link](../../docs/hardware_v1/dimmer_link.md) document. A reset clears it. The Pico sends OFF only when the host asked for it, so a host that keeps sending its old angle never restarts the lamp. When the I2C link is down the Pico reports tripped clear and budget 0 to the Pi (unknown). Flash the Pico and this firmware together: an old and a new version fail the CRC. A stalled main loop stops the limiter and the deadman; the task watchdog then resets the chip.
- **Off at boot:** the level is not stored. Flash is written only by a firmware update.
- **Logging:** status goes to the USB serial port through `log::info!`. Never use `println!` in this firmware: it panics when no USB host is attached (see [debugging notes](DEBUGGING_NOTES.md)).

## Build and flash

Prerequisites (Debian, Ubuntu, Pop!_OS), to build ESP-IDF and to flash over USB:

```sh
sudo apt install git wget flex bison gperf python3 python3-venv \
    cmake ninja-build ccache libffi-dev libssl-dev dfu-util \
    libudev-dev pkg-config
cargo install ldproxy espflash
```

`rust-toolchain.toml` pins `nightly`, so `rustup` fetches it on the first build. The first build also
downloads and compiles ESP-IDF. It takes a while and several GB of disk.

**Flash with mains disconnected.** Unplug J2, disconnect J1 and remove the JP1 shunt (as printed on the board), then connect USB:

```sh
cd firmware/esp32c3-dimmer
cargo run --release
```

This writes our partition table (two app slots) and bootloader (rollback). Use `--release`: the
runner in `.cargo/config.toml` takes the bootloader from the release folder.
Flash later updates over USB too.
Updates over [Wi-Fi](../../docs/hardware_v1/dimmer_ota.md) are disabled.

## Control over I2C

- The board is an I2C slave at address `0x2A` on IO6 (SDA) and IO7 (SCL), J1 pins 3 and 4. The internal pull-ups are off: the pull-ups are on the Pico board.
- The frames, the safety rules and the wiring are in the [dimmer link](../../docs/hardware_v1/dimmer_link.md) document. The frame code is in the `firmware/dimmer-link` crate.
- The lamp is off at boot.
- After the first valid *Set alpha*, the lamp goes off if no valid *Set alpha* arrives for 2 s. The main loop checks this, not the I2C task.

## Check the exposure limit without mains

- Leave J2 unplugged. The counter runs on the commanded state, so it works with no mains.
- Send *Set alpha* `9000` every 500 ms and read the status.
  `BUDGET_S` must fall by about 1 per second, from 120.
- At 0 the lamp is forced off, flag bit 3 (tripped) is set, and the log shows `exposure limit reached`.
- Send *Set alpha* `9000` again: the status must still show `ALPHA` as `0xFFFF` and tripped.
- Send *Set alpha* `18000`, wait 30 s, and check that tripped clears. Then an on-command works again.

## Known limits

- If the master skips a status read, the unread status frame stays in the I2C TX buffer. Later status reads then lag by one frame (about 0.5 s with the Pico's 500 ms status period). Lamp safety is not affected, because the deadman runs on the dimmer.
- A possible fix, untested: call `i2c_reset_tx_fifo` before loading a new status frame.

## Model check (SLOP)

Two safety decisions of this firmware were checked with [SLOP](https://github.com/slopfirst/SLOP).
The specs are in [`slop/`](slop).

| Manifest | Decision | Invariant (`safe`) |
| --- | --- | --- |
| `slop.toml` | Exposure trip and re-arm | After a refused on-command, no light until a new OFF |
| `firing.toml` | Firing shot with stray zero-cross pulses | No gate pulse less than 1.4 ms after a true crossing |

`system_v1.qnt` is the logic before the fix and must fail. `system_v2.qnt` is the fixed logic and must hold.
You need `slop` and `quint`.

```sh
cd firmware/esp32c3-dimmer/slop
slop check --spec quint/latch/system_v1.qnt            # violated
slop check                                             # holds
slop check --config firing.toml --spec quint/firing/system_v1.qnt   # violated
slop check --config firing.toml                        # holds
```

**This checks a model, not the binary.** It is a random simulation of the model, not a proof.
If you change the Rust logic, change the model too.

The tests in `slop/harness` run `src/main.rs` itself on the host, with a fake clock, timer and GPIO:

```sh
cd firmware/dimmer-link   # not from the firmware folder: it builds for the chip
cargo test --manifest-path ../esp32c3-dimmer/slop/harness/Cargo.toml
```

The harness does not run the main loop, the I2C task or real interrupt timing.

## Status LED and log

The SuperMini's blue LED shows the state without a cable: three quick flashes at boot, then a short flash on each I2C command or status read. A steady flicker shows a live link. Repeated triple flashes mean the board keeps resetting, usually from a weak supply.

The USB serial port prints a JSON status line every 2 s: mains and lock, frequency, ZC pulse width, firing delay, fired and skipped pulses, and the zero-cross counters of the last second (`zc`). `stray` counts plausible pulses dropped for coming too soon.

## Bring-up and testing

The bench procedure with a check script is in [dimmer bench tests](../../docs/hardware_v1/dimmer_bench.md).

Do the steps in order. Each step only adds one hazard.

- Order: SELV only first (steps 1 and 2), then the Pico link without mains, then mains (steps 3 and 4).
- All commands come from the Pico, through `scripts/dimmer_bench.py` or `scripts/dimmer_set.py`. To read the USB serial log, keep mains disconnected from J2, or use an isolated setup as in the bench tests document.
- Pico link without mains: connect J1 to the Pico board, leave J2 unplugged. Run `uv run python3 scripts/dimmer_set.py --status` and check `link_ok=True`, `mains=False` and `applied=does not fire`. The check script tests the 2 s deadman. FIRE (GPIO4) must stay at 0 V all the time.
- Mains steps: keep the lamp under watch and the plug in reach.

### 1. SELV only, no mains

J2 unplugged and JP1 open. Power and control the board through J1 from the Pico, as above.

- `dimmer_set.py --status` shows `mains=False`. With `dimmer_set.py --alpha 90 --hold`, FIRE (GPIO4) stays at 0 V on a multimeter.
- An oscilloscope may be used on the SELV side (GPIO3, GPIO4, R3) in this step.

### 2. Zero-cross with an isolated low-voltage AC source (recommended)

Feed J2 from an isolated low-voltage AC transformer instead of mains. R7 + R8 (94 kΩ) are sized for 220 Vac, so at low voltage the H11AA1 gets very little current: the pulses are much wider, the firmware may not lock, and below roughly 48 Vac the opto may not switch at all. This step only checks that ZC edges arrive; the timing is checked on mains in step 3.

### 3. Mains, lamp, no instruments on the mains side

- Close the board in its enclosure, with the heatsink fitted and the fuse in F1. If you have a **40–100 W incandescent lamp**, use it on J3 first. If not, use the 1500 W lamp and a power meter.
- Power the ESP32 from a certified isolated 3.3 V supply on J1 with JP1 fitted, **not** from the laptop's USB.
- `dimmer_set.py --status` must show `mains=True locked=True`. The log, if you can read it, shows about 50 Hz and, in `zc`, about 100 pulses, 0 invalid and a half-period near 10 000 µs.
- **A load is required.** The TRIAC only stays on when the load draws its latching current (roughly 50–80 mA for the BTA16). With only a voltmeter, or an open lamp filament, partial levels show only leakage, around 13–60 V. A 47 kΩ resistor (4.7 mA) is far too little.
- Step through `--power 0.1`, `0.2`, `0.3` and `0.39` (the cap is 0.97, above the board and fuse ratings), each with `--hold`. The lamp should brighten smoothly and *skipped* in the log should stay near 0.
- Above about 100 W the TRIAC needs its heatsink: a 1 kW load is about 4.4 A and 4 W in Q2, which a bare TO-220 cannot shed.

### 4. Measure the output voltage

With the mains disconnected, connect a **true-RMS** multimeter rated **CAT III 300 V** (or better) across J3, in parallel with the lamp. Then power up and read it at each level. The expected value is V<sub>lamp</sub> = V<sub>in</sub> × √(power). A non-true-RMS meter reads a chopped sine wave wrongly.

### 5. Waveform (optional, only with the right equipment)

See *Oscilloscopes and isolation* below before connecting any oscilloscope to the mains side.

## Results on the first board

- R3 fitted as 100 Ω instead of 82 Ω: 1.9 V across it, 19 mA in the MOC3052 LED (10 mA maximum trigger current).
- Zero-cross pulses 30–100 µs wide, 101 per second, half-period 9983–10008 µs, locked at 49.9–50.0 Hz.
- With a 50 Ω (about 1 kW) iron on J3, the firmware stayed locked through repeated level changes: delays of 6.32 ms at 25 % and 3.68 ms at 75 %, 100 firings per second, and 1 skipped firing in about 3 500.
- Suggested hardware change: a 10 kΩ pull-up from GPIO3 to 3V3. It needs more opto current to pull the line low, so the pulses get wider and the edges faster, with far less noise.

## Oscilloscopes and isolation

**A normal bench oscilloscope is not isolated.** Its probe ground clips are connected to the mains protective earth through the power cord. Clipping one onto the dimmer's mains side shorts the mains through the probe and the scope, which can destroy both and is dangerous. Removing the scope's earth or running it from an isolation transformer makes its metal case live; do not do it.

Safe ways to see the mains-side waveform:

- a **high-voltage differential probe**, CAT-rated for 300 V or more, into an ordinary earthed oscilloscope;
- a handheld oscilloscope with **isolated channels** rated for the job, for example OWON's HDS1022M-I. OWON's standard HDS…-N handhelds and SDS bench scopes do not have isolated inputs; check the CAT rating and "isolated channels" in the manual of your exact model;
- otherwise, measure the SELV side only. The ZC (GPIO3) and FIRE (GPIO4) pins are on the isolated low-voltage side and can be probed with any scope grounded to the board's SELV GND. That shows the zero-cross pulses and the firing delay without touching mains. This relies on the board's own isolation barrier, so keep the probe and scope away from the mains side and the enclosure closed.
