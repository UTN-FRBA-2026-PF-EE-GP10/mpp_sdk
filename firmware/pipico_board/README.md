# mpp-firmware

Rust firmware for the Raspberry Pi Pico (RP2040) using [Embassy](https://embassy.dev/).

## Toolchain prerequisites

System packages (Debian/Ubuntu/Pop!_OS):

```sh
sudo apt install libudev-dev pkg-config
```

Rust tooling:

```sh
rustup target add thumbv6m-none-eabi
cargo install elf2uf2-rs probe-rs-tools
```

## Flashing - two options

### Option A: debug probe via a second Pico (recommended)

One command flashes and shows live defmt logs (RTT). No button holding.

#### 1. Flash debugprobe onto the probe Pico

Download `debugprobe_on_pico2.uf2` (for Pico 2 / RP2350) from:
<https://github.com/raspberrypi/debugprobe/releases/latest>

Hold **BOOTSEL** on the probe Pico while plugging it in,
then drag the UF2 onto the `RPI-RP2` disk.
It reboots as a CMSIS-DAP probe.

#### 2. Install udev rules (Linux, one-time)

```sh
curl -fsSL https://probe.rs/files/69-probe-rs.rules | sudo tee /etc/udev/rules.d/69-probe-rs.rules
sudo udevadm control --reload-rules
sudo udevadm trigger
sudo usermod -aG plugdev $USER
# log out and back in for the group change to take effect
```

#### 3. Wire probe to target

The target Pico exposes three SWD pads on the bottom edge (left → right when viewed
from the top with the USB connector facing up):

```text
[ SWCLK | GND | SWDIO ]
```

| Probe Pico 2W | Target RP2040 Pico  |
|---------------|---------------------|
| GPIO3 (SWDIO) | SWDIO (right pad)   |
| GPIO2 (SWDCLK)| SWCLK (left pad)    |
| GND           | GND   (middle pad)  |

Both boards can be powered from their own USB cables - no shared power wire needed.

##### RPi ↔ Pico SPI connection (HIL mode)

The Pico runs as **SPI1 slave**. Connect the Raspberry Pi (40-pin header, same on
RPi4/RPi400/RPi5) SPI0 master to the Pico SPI1 pins:

| RPi signal        | RPi pin | → | Pico signal       | Pico GPIO | Pico pin |
|-------------------|---------|---|-------------------|-----------|----------|
| MOSI (GPIO10)     | 19      | → | SPI1_RX (MOSI in) | GPIO12    | 16       |
| MISO (GPIO9)      | 21      | ← | SPI1_TX (MISO out)| GPIO11    | 15       |
| SCLK (GPIO11)     | 23      | → | SPI1_SCK          | GPIO10    | 14       |
| CE0  (GPIO8)      | 24      | → | SPI1_CS           | GPIO13    | 17       |
| GND               | 25      | - | GND               | -         | 18       |

Pico pins 14-18 are adjacent on the left side of the board (USB connector facing up).

**Frame protocol** (12 bytes, Mode 0, MSB-first, CS held low for the whole frame):

- MOSI (Pi to Pico): `[ DUTY_H | DUTY_L | CHECKSUM | CMD | 0x00 x 8 ]`
- MISO (Pico to Pi): `[ V_H | V_L | I_H | I_L | VOUT_H | VOUT_L | TEMP_H | TEMP_L | CHECKSUM | ACK | SETTLED | I_REST ]`

| Field | Meaning |
| --- | --- |
| `DUTY` | u16: 0 = 0 %, 65535 = 100 % |
| `V`, `VOUT` | u16 millivolts, saturating |
| `I` | u16 milliamperes, saturating; negative current clamps to 0 |
| `I_REST` | current below 1 mA, in bits 0-6 (0-99 hundredths of a mA); bit 7 gives odd parity. `0x00` = not sent |
| `TEMP` | big-endian `i16` in centi-Celsius; `-32768` (`0x8000`) while the MAX31865 is disabled |
| `CHECKSUM` | CRC-8, polynomial `0x07`, init `0xFF` |

The CRC covers these bytes, in this order:

- MOSI: `DUTY_H`, `DUTY_L`, `CMD`.
- MISO: `V_H`, `V_L`, `I_H`, `I_L`, `VOUT_H`, `VOUT_L`, `TEMP_H`, `TEMP_L`, `ACK`, `SETTLED`.

`CMD` and `ACK` are covered because each one is a command to the other side. A bit flip on `CMD` would look like a
bulk-dump request. A flip of the top bit of `ACK` would make the Pi clock a long bulk read against firmware that
still sends 12-byte frames (seen on the bench, mostly at sweep start, when the link is noisiest).

On a checksum mismatch:

- The firmware keeps the last `DUTY` (no zero, no timeout count) and ignores `CMD`.
- `SpiMcuSource` and `spi_test.py` keep the last good telemetry and report `ack=0`.

On the Pi, use `SpiMcuSource()`. Its defaults match the firmware units and checksum.

`SETTLED` bits:

| Bit | Meaning |
| --- | --- |
| 0 | This frame holds the settled measurement for the last duty |
| 1 | This firmware acknowledges configuration commands |
| 2 | On the frame that announces a sweep (`ACK` top bit): a safety abort cut the sweep short |
| 3 | Bits 4 and 5 are valid. Old firmware leaves it at 0 |
| 4 | The gate PWM is at 0 duty |
| 5 | The tracer relay is released |

Bits 3 to 5 are only in telemetry frames, not in the sweep progress or dimmer replies. A reply shows the state at
the end of the previous exchange. `SpiMcuSource.output_state()` handles that and returns `None` when it cannot
confirm. The applied duty value is not sent: the only free byte of the frame is not covered by the checksum.

A configuration command (`0xC1` to `0xC9`) is answered in `ACK` of the next frame: `0x40 | (CMD & 0x0F)`, plus
`0x20` if the Pico refused it. No answer means the command did not arrive, so the Pi sends it again. Old firmware
never sets bit 1, so the Pi reports the setting as not confirmed.

`CMD` and `ACK` are `0x00` in normal operation. The commands are:

| Command | Action |
| --- | --- |
| `0xB1` | Request a bulk sweep-result dump |
| `0xB2` | Start a sweep |
| `0xB3` | Release the tracer relay |
| `0xB4` | Poll the state of the sweep in progress |
| `0xB5`, `0xB6` | Replay demo curves |
| `0xC1` to `0xC9` | Configuration (see "Dynamic Configuration") |
| `0xD1` | Set the dimmer alpha (first two payload bytes, big-endian, 0.01 degree) |
| `0xD2` | Request the dimmer status, sent in the next MISO (see "Dimmer") |

**Poll faster than 100 ms.** The PIO SPI slave cannot recover cleanly from an idle gap longer than its
`FRAME_TIMEOUT` (100 ms, `spi_slave_pio.rs`). This defect is open. At 0.5-2 s poll intervals about half of the
frames were torn on the bench. The server polls every 0.05 s. `spi_test.py` defaults to `--interval 0.5`, so pass
`--interval 0.05`.

**Clock speed:** use 200 kHz (the `scripts/spi_test.py` default).

- 8 MHz gives torn frames.
- With the NeoPixels switching, 1 MHz gave corrupted but complete MISO frames (for example `I_raw` = `0x8000`),
  likely from crosstalk on the breadboard wires. A better wiring or a real PCB may allow 1 MHz. Not retested.

#### 4. Flash and stream logs

The `.cargo/config.toml` runner is already set to `probe-rs run --chip RP2040`:

```sh
cargo run --release
```

defmt log output appears directly in the terminal.

---

### Option B: BOOTSEL / mass-storage (no probe required)

Switch the runner in `.cargo/config.toml`:

```toml
runner = "elf2uf2-rs deploy"
```

Then:

1. Hold **BOOTSEL** on the target Pico while you plug it into USB. It mounts as `RPI-RP2`.
2. Run:

```sh
cargo run --release
```

The UF2 is copied to the disk and the Pico reboots automatically.
No log output is available in this mode (RTT requires a probe connection).

## Build only

```sh
cargo build --release
```

## Operating Modes

`FIRMWARE_MODE` selects one of two modes at run time. The boot mode is `MppTracker`. The Pi changes it with
`CMD_SET_CONFIG_PSU` (`0xC5`).

### MppTracker (default)

- Drives the SEPIC gate PWM on GPIO15 (`PWM_Gate`) at 100 kHz from the Pi's `DUTY` (updated every 1 ms).
- Boots at 0 % duty. Clamps at 95 % (`DUTY_MAX`) against a desynced master.
- If the SPI master is silent for about 500 ms (5 frame timeouts), the duty goes to 0.
- The host leaves at least 1 ms between two frames. The Pico needs it to arm the next reply.
- A frame with a bad checksum, or a frame timeout, restarts the SPI state machine at the next CS idle.

### PowerSupply (`src/mode_power_supply.rs`)

Ignores the Pi's `DUTY`. The SPI frame still works, so telemetry and `spi_test.py` still work.
`PowerSupplyLoop` selects:

- **`OpenLoop`:** fixed `POWER_SUPPLY_FIXED_DUTY`, no feedback. Use it to check the transfer ratio and ADC/PWM
  wiring before `ClosedLoop`.
- **`ClosedLoop`:** regulates `Vout` to `POWER_SUPPLY_VOUT_MV`.

Gate duty is limited by `DUTY_MAX` (95 %). There is **no SPI link watchdog** in this mode: the regulator runs
with no host attached. The "frame timeout" and "link lost" warnings are suppressed.

**ClosedLoop controller** (`ClosedLoopState`), at most once per new ADC sample (~10 Hz):

1. Feed-forward jump, once, on the first plausible `INA_LIVE_V_MV` (INA229 `Vin`):
   `D = V_out / (V_in + V_out)` (5 V in, 5 V target gives `D = 0.5`, `ps_duty` 32768).
2. Proportional trim on every later sample, from `MEAS_ADC_VOUT_MV`:
   `step = clamp(err / GAIN_DIVISOR, MIN_STEP, MAX_STEP)`, added when below target and subtracted when above.

The trim covers real losses (0.5 duty measured 4.4 V open loop, not 5.0 V). See
[rationale, CCM/DCM](../../docs/rationale.md).

## Dynamic Configuration

The firmware changes its configuration over SPI, with no reflash or reboot. Each value boots at a bench-safe
default.

| Item | Command | Encoding | Default |
| --- | --- | --- | --- |
| Divider jumpers | `0xC1` `CMD_SET_CONFIG_JUMPERS` | `rx[0]` Vin range, `rx[1]` Vout range; 0 Full (~75.6 V), 1 Mid (~51.5 V), 2 Low (~27.3 V) | Low (2), Low (2) |
| MAX31865 sensor | `0xC2` `CMD_SET_CONFIG_MAX31865` | `rx[1]` enable (`u8 != 0`) | disabled |
| Current cutoff | `0xC3` `CMD_SET_CONFIG_CUTOFF_I` | `rx[0..2]` mA, u16 big-endian | 1000 mA |
| Voltage cutoff | `0xC4` `CMD_SET_CONFIG_CUTOFF_V` | `rx[0..2]` mV, u16 big-endian; input above it, or output above the lower of it and 40 V | 45000 mV |
| Power supply mode | `0xC5` `CMD_SET_CONFIG_PSU` | `rx[0]` mode (0 MPPT, 1 PSU), `rx[1]` loop (0 closed, 1 open) | MPPT, closed |
| PSU target | `0xC6` `CMD_SET_CONFIG_PSU_TARGET` | `rx[0..2]` mV | 5000 mV |
| PSU fixed duty | `0xC7` `CMD_SET_CONFIG_FIXED_DUTY` | `rx[0..2]` raw duty | 32768 (50 %) |
| Switch resistance | `0xC8` `CMD_SET_CONFIG_RON` | `rx[0..2]` mOhm (Q2/Q3 are IPP200N25N3) | 6 mOhm |
| Reset cutoff | `0xC9` `CMD_RESET_CUTOFF` | payload 0 | - |

### Safety Cutoff Trip and Reset Behavior

- Every tick (not during a sweep), the gate loop checks the INA229 current and voltage and the ADC Vin and Vout.
- Above a limit it sets `CUTOFF_TRIPPED` and holds 0 % duty until `CMD_RESET_CUTOFF` (`0xC9`). If the fault is
  still there, it trips again.
- Hard ceilings: 1000 mA, 45000 mV input, PSU target 25000 mV. A value of 0 or above the ceiling sets the
  ceiling, so a host cannot turn a cutoff off.
- The output cutoff never goes above 40000 mV.
- The 45 V input ceiling is above the board's 40 V design limit, by user decision.
- The gate is also held at 0 before the first INA229 reading and while the readings are stale (50 ticks), in both
  modes. The PowerSupply closed loop seeds again after any such hold.
- The RP2040 watchdog restarts the board if the gate loop stops for 500 ms (blocking hang or panic). A restart
  drives the gate and the relay low, and cutoffs and supply mode go back to their defaults.
- After a watchdog restart the cutoff is latched: the gate stays off until the host resets the cutoff. The lamp is
  held off too, until the host sends a lamp OFF. For 60 s after boot the `0xD2` reply has flag bit 6 set
  ("restarted by itself"), and the automated session does not retry by itself. Not yet tested on the board.

### Entering PowerSupply mode

PowerSupply mode drives the converter with no Pi watchdog, so it has three checks:

1. The operator confirms in the workbench that the input is a bench supply, not the panel. The server refuses
   `psu_enabled` without `psu_confirm`.
2. The firmware switches only on a second identical `CMD_SET_CONFIG_PSU` frame within 1 s.
   `SpiMcuSource.set_power_supply_mode(enabled=True, confirm=True)` sends both.
3. The firmware refuses the switch while a sweep runs, the relay is engaged, or a cutoff is latched.

## Sensing

A TI INA229 (`src/ina229.rs`) measures panel-side bus voltage and shunt current on SPI0 (GPIO16-19). GPIO20 is
the MAX31865 chip select, held high.

- **Shunt:** `R_SHUNT = 10 mOhm`. The schematic has only a placeholder value; the operator gave this value.
- **Units:** V in mV and I in mA, saturating u16. Negative current clamps to 0. Calibration (register scaling,
  SHUNT_CAL) is in the firmware.
- **Dead or reset chip:** the SPI driver cannot report a read error. Each current read also reads `SHUNT_CAL`
  back. A wrong value is a failed read, and the firmware sets the chip up again.
- **SPI mode 1** (CPOL 0, CPHA 1) at 1 MHz (datasheet section 7.5.1). This is a different bus from the Pi link.

### Panel temperature (MAX31865, off by default)

`src/max31865.rs` has a working PT100 driver. It is off at boot (`MAX31865_ENABLED`): the bench probe is a
PT1000, which does not fit the board's fixed reference resistor, and no PT100 is fitted. When off, the chip is
never read and the frame reports no temperature (`TEMP_NOT_AVAILABLE_CC`, `None` on the Pi). Enable it in the
Pico Config page (`0xC2`) after you fit a PT100. First check `THREE_WIRE` in `max31865.rs` against the probe and
the board's 2/3-wire jumper.

### On-chip ADC

`ADC_PWR`, `ADC_VOUT`, `ADC_Input_Curr` (GPIO26-28) are read:

- in `MppTracker`: after each duty change (logged as `settled ADC:`) and every 10 ms while idle (cutoffs, LEDs).
  The cutoffs also get each reading of the settle wait and the burst;
- in `PowerSupply`: all the time.

#### Calibration (`adc_cal.rs`)

Every raw code goes through one line fitted against the INA229, then through the divider ratio:

```text
pin voltage = 0.79322 mV x (code - 13.19)
```

The zero (about 90 mV at the terminals on `Low`) was the main error. A meter check with the converter switching
read 7.006 V for 7.00 V. The RP2040-E11 steps (codes 512 and 1536) leave up to about 50 mV near 3.4 V and 10.2 V.
See [ADC calibration](../../docs/hardware_v1/calibration.md) to redo the fit.

#### Divider ranges

`ADC_PWR` and `ADC_VOUT` use a 3x 75k + 10k (1 %) divider, read across the 10k (ratio 23.5 as built). Bridging
1 or 2 of the 75k resistors gives more resolution at low voltage:

| `AdcDividerRange` | Jumpers shorted | Divider | Full scale |
| --- | --- | --- | --- |
| `Full` | 0 | 235k/10k | ~75.6 V |
| `Mid` | 1 | 160k/10k | ~51.5 V |
| `Low` | 2 | 85k/10k | ~27.3 V |

- The firmware boots at `Low`. A board with no jumper fitted is `Full`.
- Both channels use the same count. Set the ranges in the Pico Config page to match the jumpers. No reflash.
- The range is not saved, and the firmware never changes it by itself. The Pi sends it again when the link
  returns. Other settings return to defaults after a board restart. The range is logged at boot.
- With the input at 5 V or more, the firmware compares INA229 Vin with `ADC_PWR` once a second. If they match
  another range than the Vin setting, it logs a warning (`defmt` only, so a probe is needed). The Vout setting
  is not checked.
- A saturated `ADC_VOUT` reading trips the cutoff. On `Low` jumpers this is at about 27.5 V, below the 40 V
  output limit. Use `Mid` or `Full` when the output must go above that.
- After a range change: move the jumpers, set the ranges, check `ADC_VOUT`/`ADC_PWR` with a meter at two points.
  The ADC gain/zero fit does not change. See [Changing the ADC range](../../docs/hardware_v1/calibration.md).

## Curve tracer

`Tracer_En` (GPIO2) switches relay K1. It moves the panel input to a bleed path for I-V sweeps. At boot
`Tracer_En` and `Tracer_pwm` are low: normal MPPT operation.

**The bleed path is a linear current sink, not a switched load.** `Tracer_pwm` (GPIO3, hardware PWM 10 kHz,
`PWM_SLICE1` B) goes through two RC filters (R1/C29, R3/C30, 10k + 100 nF, tau 1 ms each). Op-amp U5 (OPA171)
drives Q3 until the voltage on the 100 mOhm resistor R29 matches. So the PWM duty sets a **load current**. A
setpoint step settles in about 10 ms.

Safety and limits:

- Full scale is amps (about 3.9 A on the ESP32-C3 reference device). A small panel gives a few hundred mA, so most
  of the duty range pins the panel at short circuit. Auto-range handles this.
- Q3 dissipates the current linearly at full panel voltage. The sweep is limited by `TRACER_I_MAX_MA` (700 mA),
  `TRACER_P_MAX_MW` (16.1 W, about 23 V x 0.7 A) and a `TRACER_SWEEP_DUTY_MAX_PERCENT` (20 %) duty ceiling.
- Two panels in series at full sun give about 20 W, so the limits stop the sweep first.
- Fit a heatsink on Q3 and check its temperature if you sweep back to back near the limits.

**Trigger:** one press of **But1** (GPIO0, active low) or `CMD = 0xB2` (`SpiMcuSource.start_sweep()`). A running
sweep ignores new triggers. The sweep runs in its own task (`mode_curve_tracer.rs`). The `TRACER_ACTIVE` flag
forces SEPIC gate duty to 0 for the whole sweep in any mode.

**Demo sweep:** `0xB5` (dim) or `0xB6` (bright) (`SpiMcuSource.start_demo_sweep()`) replays a captured curve.
The relay and load are not driven, but gate duty is still 0 for the ~5 s replay. Use it to test the Pi, server
and web UI without a lit panel.

**Auto-range:**

1. Read Voc at zero load. If Voc is below `TRACER_MIN_VOC_MV` (500 mV), abort (dark, disconnected, relay did not
   switch).
2. Double the commanded current (upward only, because the filter is slow downward) until the panel voltage falls
   below `TRACER_COLLAPSE_PERCENT_OF_VOC` (15 %) of Voc. That current is Isc.
3. Compute the knee duty from Isc and the last regulating probe.
4. Sweep up to the knee plus `TRACER_SWEEP_HEADROOM_PERCENT` (115 %).

Each probe settles `TRACER_SETTLE_MS` (250 ms). If the panel never collapses, the sweep runs to the duty cap and
the curve stops short of Isc.

**Sweep:**

- 40 points (`TRACER_SWEEP_POINTS`), not evenly spaced: coarse below the knee, fine across it, a short tail to Isc
  (`sweep_duty_for_step`).
- Each step settles 250 ms, then averages 40 new INA229 readings (`TRACER_AVG_SAMPLES`).
- A cutoff (700 mA, below the 1 A full scale of the INA229, or 16.1 W) zeroes the PWM and returns to idle. The
  relay stays engaged. The cutoff is checked during settle too (`TRACER_SETTLE_POLL_MS`). A stalled INA229 read
  also aborts (`TRACER_SAMPLE_TIMEOUT_MS`).
- The constants are starting points that need on-target tuning.

**Relay:** `Tracer_En` stays engaged across sweeps. Release it with `CMD = 0xB3`
(`SpiMcuSource.release_relay()`). **But1** only starts sweeps.

**Results:** logged by `defmt`/RTT as `(V_mV, I_mA)` lines, and fetched with `SpiMcuSource.request_sweep()`.
The last result is kept until fetched once (`take_last_sweep()`). Handshake:

1. The Pi sends `CMD = 0xB1` on a normal frame.
2. The Pico answers `ACK` in the next frame: `0x80 | point_count` if ready, else `0x00`.
3. The Pi then does a separate transaction of 163 bytes (40 points): `MAGIC | N_POINTS | (V,I) x N | CHECKSUM`.

A frame timeout in the handshake returns to normal telemetry (`BulkState` in `spi_slave_pio.rs`).

**Streaming** (extra view of a sweep in progress; the bulk read stays authoritative): the firmware publishes
`SweepProgress` after each point and once with `active: false` at the end. The Pi asks with `CMD = 0xB4`
(`SpiMcuSource.poll_sweep_progress()`). The next exchange replies:

```text
[ IDX | V_H | V_L | I_H | I_L | FLAGS | 0x00 | 0x00 | CHECKSUM | ACK | 0x00 x 2 ]
```

- `IDX` is `0..TRACER_SWEEP_POINTS`, or `0xFF`. `0xFF` means no sweep yet (`FLAGS` bit 1 clear) or a sweep with
  zero points (bit 1 set: a real "sweep is over" update).
- `FLAGS` bit 0 is `active`, bit 1 is `final_point`. Check bit 1 before you treat `0xFF` as "no update".
- `ACK` is `0x00` here. The frame stays 12 bytes.

## Model check

Some safety decisions are checked with [SLOP](https://github.com/slopfirst/SLOP). The files are in `slop/`:

- `quint/gate/system_v1.qnt`: the gate loop and INA229 reading before the fixes. It violates the invariants.
- `quint/gate/system_v2.qnt`: the fixed logic. The invariants hold.

The check needs `slop` and `quint` (0.35.0). Run it from `slop/`:

```sh
slop check                                                     # v2, holds
slop check --spec quint/gate/system_v1.qnt --invariant safe    # v1, violated
```

This checks a model, not the firmware binary. The model is written by hand and can differ from the source.
It does not cover timing inside one tick, the SPI link, the sweep or the lamp. The host tests of the gate loop
and INA229 logic are in `../safety-checks` (`cargo test`).

## On-board tracker (`src/mode_tracker.rs`)

The Pico can run the AEE itself (`firmware/mppt-aee`, harness bench
settings). It takes one step every 100 ms. The host starts it and watches.

| Command | Meaning |
| --- | --- |
| `0xCA` | Start. Payload: first duty in permille, plus `0x8000` for `AEE v2`. Acked like a config command. |
| `0xE2` | Status: step counter, duty, V, I, running, searching, stop reason. |

It stops, and does not restart, when:

- the host sends a duty (`write()`);
- the SPI link is silent or bad for 500 ms;
- a cutoff trips, the INA229 goes stale, a sweep takes the panel or
  PowerSupply mode starts;
- no measurement arrives for 3 periods.

Except for a host duty, the gate then goes to 0.

Run it from the Pi with the workbench server stopped:

```bash
sudo systemctl stop mpp-workbench
uv run python scripts/pico_tracker.py --duration 25 --lamp-power 0.59
```

Add `--v2` to run `AEE v2` (`Config::BENCH_V2`). Older firmware refuses it.

The script saves the run and compares each duty with the Python AEE.

## Status indicators

- **GPIO14 (`Blinky`):** toggles at about 1 Hz from the main loop. A frozen LED means a hung firmware.
- **GPIO4 (4x WS2812 NeoPixels, `PIO1`):**
  - LED 0: Vin ADC level (`ADC_PWR`). LED 1: Vout (`ADC_VOUT`). LED 2: I (`ADC_Input_Curr`).
  - Green below 50 % of full scale, then yellow, orange, red. Blinking red when saturated (raw code 4090 or more).
  - LED 3: flashes green on each good SPI frame.

## Dimmer

`src/dimmer.rs` drives the halogen lamp dimmer over I2C and sets its firing angle from the Pi.

- GPIO5/GPIO6 cannot be an RP2040 I2C pair, so the master is bit-banged (open drain, clock-stretch timeout, bus
  recovery).
- The lamp is off at boot. The Pico stops its Set alpha when the SPI link is lost, and 3 s after the last valid
  `0xD1`. The dimmer timeout then turns the lamp off within 2 s.
- Wiring, I2C frames, safety rules and `0xD1`/`0xD2` layouts:
  [dimmer link](../../docs/hardware_v1/dimmer_link.md).
- The decision logic is in `firmware/dimmer-link/src/master.rs`, with host unit tests.

## GPIO Assignments

| Pin | GPIO    | Net Name        | Function / Notes              |
|-----|---------|-----------------|-------------------------------|
| 1   | GPIO0   | But1            | Button 1 input                |
| 2   | GPIO1   | But2            | Button 2 input                |
| 4   | GPIO2   | Tracer_En       | Curve-tracer relay enable (idle low) |
| 5   | GPIO3   | Tracer_pwm      | Curve-tracer bleed PWM, hardware PWM (idle 0 %) |
| 6   | GPIO4   | NeoPixel_Din    | 4x WS2812 NeoPixels: Vin, Vout, I levels + SPI heartbeat |
| 7   | GPIO5   | I2C_SDA         | I2C data (bit-banged, dimmer) |
| 9   | GPIO6   | I2C_SCL         | I2C clock (bit-banged, dimmer)|
| 10  | GPIO7   | GPIO7           | General purpose               |
| 11  | GPIO8   | GPIO8           | General purpose               |
| 12  | GPIO9   | GPIO9           | General purpose               |
| 14  | GPIO10  | SPI1_SCK        | SPI1 clock                    |
| 15  | GPIO11  | SPI1_TX         | SPI1 MISO (Pico drives)       |
| 16  | GPIO12  | SPI1_RX         | SPI1 MOSI (Pi drives)         |
| 17  | GPIO13  | SPI1_CS         | SPI1 chip select              |
| 19  | GPIO14  | Blinky          | External heartbeat LED, ~1 Hz |
| 20  | GPIO15  | PWM_Gate        | SEPIC gate PWM, 100 kHz (via 10R + 3.3nF) |
| 21  | GPIO16  | SPI0_MISO       | SPI0 MISO                     |
| 22  | GPIO17  | SPI0_CS1        | SPI0 CS 1 - INA229 (CS_INA)   |
| 24  | GPIO18  | SPI0_SCK        | SPI0 clock                    |
| 25  | GPIO19  | SPI0_MOSI       | SPI0 MOSI                     |
| 26  | GPIO20  | SPI0_CS2        | SPI0 CS 2 - MAX31865 (CS_TP100) |
| 27  | GPIO21  | INA_OOR_Alert   | INA out-of-range alert input  |
| 29  | GPIO22  | DRDY_TMP        | Temp sensor data-ready input  |
| 31  | GPIO26  | ADC_PWR         | ADC0 - power measurement      |
| 32  | GPIO27  | ADC_VOUT        | ADC1 - Vout measurement       |
| 34  | GPIO28  | ADC_Input_Curr  | ADC2 - input current          |
