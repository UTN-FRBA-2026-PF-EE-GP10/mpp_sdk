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

Gives you one-command flash + live defmt logs over RTT with no button holding.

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

**Frame protocol** (12 bytes, Mode 0, MSB-first, CS held low for entire frame):

MOSI (RPi→Pico): `[ DUTY_H | DUTY_L | CHECKSUM | CMD | 0x00 x 8 ]`

MISO (Pico→RPi): `[ V_H | V_L | I_H | I_L | VOUT_H | VOUT_L | TEMP_H | TEMP_L | CHECKSUM | ACK | SETTLED | 0x00 ]`

DUTY is a u16 (0 = 0 %, 65535 = 100 %). V/I/VOUT are u16, saturating: V/VOUT
in millivolts, I in milliamperes (negative current clamps to 0). TEMP is a
big-endian `i16` in centi-Celsius, or the sentinel `-32768` (`0x8000`) while
the MAX31865 probe stays disabled (see "Panel temperature" below). See
"Sensing" below for the sensor details. `CHECKSUM` is a CRC-8 (polynomial
`0x07`, init `0xFF`) over the frame's data bytes in each direction -
`DUTY_H`, `DUTY_L`, `CMD` for MOSI; `V_H`, `V_L`, `I_H`, `I_L`, `VOUT_H`,
`VOUT_L`, `TEMP_H`, `TEMP_L`, `ACK`, `SETTLED` for MISO, in that order.
`CMD` and
`ACK` are both covered because each is a *command to the other side*
rather than a reading: a bit flip on `CMD` would spoof a bulk-dump
request, and one setting `ACK`'s top bit would send the Pi off to clock
a bulk-read transaction of `BULK_FRAME_LEN` bytes against firmware that is still sending
12-byte telemetry, desyncing the wire (observed on-target, concentrated
at sweep start when the tracer's linear current sink switches on and the
link is at its noisiest). Both sides run the same CRC-8 over the same
bytes every time, so plain `write()`/`read()` traffic - where `CMD` and
`ACK` are always `0x00` - checksums correctly with no special case.
`ACK` sits *after* the `CHECKSUM` byte in the frame, which is only byte
order - both sides compute the checksum over the same bytes regardless.
A checksum mismatch is treated as a corrupted-but-complete frame: the
firmware keeps the last commanded `DUTY` (does not zero it or count it as
a timeout) and ignores `CMD` for that frame; `SpiMcuSource`/`spi_test.py`
keep the last-good telemetry rather than propagate garbage, and report
`ack=0` rather than replay a possibly-stale cached value. On the Pi side,
construct `SpiMcuSource()` (defaults already match the firmware's
calibrated units and this checksum).

Bit 0 of `SETTLED` is 1 on the frame that carries the settled measurement
for the last duty, so it is covered too. Bit 1 says that this firmware
acknowledges configuration commands. Bit 2, on the frame that announces a
sweep (`ACK` top bit), says that a safety abort cut that sweep short.

A configuration command (`0xC1` to `0xC9`) is answered in the `ACK` byte of
the next frame: `0x40 | (CMD & 0x0F)`, plus `0x20` if the Pico refused it. No
answer means that the command did not arrive, and the Pi sends it again. Old
firmware never sets bit 1, so the Pi reports the setting as not confirmed.

`CMD`/`ACK` are both `0x00` in normal operation - the curve-tracer
control/bulk-read commands (see "Curve tracer" below) and dynamic configuration
commands are the only things that set them:

- `0xB1`: requests a bulk sweep-result dump
- `0xB2`: starts a sweep
- `0xB3`: releases the tracer relay
- `0xB4`: polls streamed in-progress-sweep state
- `0xB5`/`0xB6`: replay demo curves
- `0xC1`..`0xC9`: dynamic configuration commands (jumpers, $R_{\text{on}}$, MAX31865
  enable, hardware cutoffs, power supply mode, Vout target, fixed duty, and cutoff
  reset). See "Dynamic Configuration" below.
- `0xD1`: sets the dimmer alpha (first two payload bytes, big-endian, 0.01 degree)
- `0xD2`: requests the dimmer status, sent in the next exchange's MISO

See "Dimmer" below.

**Poll faster than 100 ms**: the PIO SPI slave cannot recover cleanly from an
idle gap longer than its `FRAME_TIMEOUT` (100 ms, `spi_slave_pio.rs`). This
defect is still open. At a 0.5-2 s poll interval, about half of the frames
came back torn on the bench. Keep the Pi poll interval below 100 ms.
`SpiMcuSource` and `spi_test.py` default to 0.05 s.

**Master clock speed**:

- 8 MHz is unreliable (torn frames). The GPIO input synchronizer latency
  uses too much of the 125 ns bit period, and jumper wires make it worse.
- 1 MHz was reliable before the GPIO4 NeoPixel strip was wired in.
- With the NeoPixels switching, 1 MHz gave corrupted but complete MISO
  frames (for example `I_raw` exactly `0x8000`, a single bit). The likely
  cause is crosstalk from the NeoPixels onto the breadboard SPI1 wires. It
  is not a firmware bug: `current_raw_to_ma()` cannot produce `0x8000` from
  any real INA229 reading, given `I_MAX_MA = 1000`.
- 200 kHz is clean with the NeoPixels active. `scripts/spi_test.py`
  defaults to 200 kHz. A reroute of the NeoPixel wiring, or a real PCB,
  may allow 1 MHz again. This is not retested.

#### 4. Flash and stream logs

The `.cargo/config.toml` runner is already set to `probe-rs run --chip RP2040`:

```sh
cargo run --release
```

defmt log output appears directly in the terminal.

---

### Option B: BOOTSEL / mass-storage (no probe required)

Temporarily switch the runner in `.cargo/config.toml`:

```toml
runner = "elf2uf2-rs deploy"
```

Then:

1. Hold **BOOTSEL** on the target Pico while plugging it into USB.
it mounts as `RPI-RP2`.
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

`FIRMWARE_MODE` selects between two compile-time modes in `main.rs`'s
top-level match. `MppTracker` is small enough to inline directly;
`PowerSupply`'s logic lives in its own module (`src/mode_power_supply.rs`).

### MppTracker (default)

Drives the SEPIC gate PWM on GPIO15 (`PWM_Gate`) at 100 kHz from the `DUTY`
value received over the RPi SPI link (u16, 0 = 0 %, 65535 = 100 %, updated
every 1 ms). Boots at 0 % duty, clamps at 95 % (`DUTY_MAX`) as a
defense-in-depth guard against a desynced master. If the SPI master goes
silent for ~500 ms (5 consecutive frame timeouts), the link is considered
lost and duty is forced to 0.

### PowerSupply (`src/mode_power_supply.rs`)

Ignores the Pi's commanded `DUTY` for gate control (the SPI frame still
exchanges normally, so `spi_test.py` keeps working for telemetry). A second
const, `PowerSupplyLoop`, selects:

- **`OpenLoop`**: a fixed `POWER_SUPPLY_FIXED_DUTY`, no feedback - sanity
  check for the SEPIC transfer-ratio math and ADC/PWM wiring, run before
  trusting `ClosedLoop`.
- **`ClosedLoop`**: regulates `Vout` to `POWER_SUPPLY_VOUT_MV` automatically
  (see "How the ClosedLoop controller works" below).

Gate duty is bounded by `DUTY_MAX` (95 %) in both sub-modes, same as
`MppTracker`.

**Watchdog behavior**: in `PowerSupply` mode, the SPI link-lost watchdog does
**not** force gate duty to zero - the local regulator keeps running
standalone with no SPI host attached, since that's the point of a bench
supply. The SPI slave
task itself keeps running unconditionally so telemetry stays available if a
Pi is connected, but its "frame timeout"/"link lost" WARN logs are
suppressed in `PowerSupply` mode - no Pi attached is expected there, not a
fault.

#### How the ClosedLoop controller works

Two stages (`ClosedLoopState`), at most once per fresh on-chip ADC sample
(~10 Hz, not every 1 ms tick):

1. **One-time feed-forward jump.** On the first plausible `MEAS_V_MV`
   (INA229, live `Vin`) reading, jump duty straight to the ideal SEPIC
   estimate instead of climbing there step by step (too slow on real
   hardware):

   ```text
   V_out = V_in * D / (1 - D)   =>   D = V_out / (V_in + V_out)
   ```

   Example: 5 V input, 5 V target -> `D = 0.5`, `ps_duty` jumps to 32768
   on the first sample.

2. **Continuous proportional trim**, every sample after: compare measured
   `Vout` (`MEAS_ADC_VOUT_MV`) against the target and nudge duty to close
   the gap.

   ```text
   err  = |target_mv - measured_mv|
   step = clamp(err / GAIN_DIVISOR, MIN_STEP, MAX_STEP)
   duty += step   if measured_mv < target_mv
   duty -= step   if measured_mv > target_mv
   ```

   This makes up the real losses the ideal formula ignores (the bench's
   0.5 duty measured 4.4 V open-loop, not the ideal 5.0 V - see
   `docs/rationale.md`'s CCM/DCM section) and keeps `Vout` locked to the
   setpoint through load/input changes afterward.

   `duty` is clamped to `DUTY_MAX` in both stages.

## Dynamic Configuration

The firmware changes its configuration over SPI, with no re-flash or reboot. Each
value starts at a bench-safe default at boot and changes when its SPI command arrives:

| Configuration Item | Command Byte | Encoding | Default Value | Description |
|-------------------|--------------|----------|---------------|-------------|
| **Divider Jumpers** | `0xC1` (`CMD_SET_CONFIG_JUMPERS`) | `rx[0]`: Vin range (u8)<br>`rx[1]`: Vout range (u8) | `Low` (`2`) for Vin<br>`Low` (`2`) for Vout | `0` = Full (~75.6 V max)<br>`1` = Mid (~51.5 V max)<br>`2` = Low (~27.3 V max) |
| **MAX31865 RTD Sensor** | `0xC2` (`CMD_SET_CONFIG_MAX31865`) | `rx[1]`: enable flag (`u8 != 0`) | `false` (disabled) | Enables/disables PT100 RTD sensor polling dynamically |
| **Current Cutoff ($I_{\max}$)** | `0xC3` (`CMD_SET_CONFIG_CUTOFF_I`) | `rx[0..2]`: $I_{\max}$ in mA (u16 big-endian) | `1000` mA ($1.0\text{ A}$) | Trips gate to 0 % if current exceeds limit |
| **Voltage Cutoff ($V_{\max}$)** | `0xC4` (`CMD_SET_CONFIG_CUTOFF_V`) | `rx[0..2]`: $V_{\max}$ in mV (u16 big-endian) | `40000` mV ($40.0\text{ V}$) | Trips gate to 0 % if terminal voltage exceeds limit |
| **Power Supply Mode** | `0xC5` (`CMD_SET_CONFIG_PSU`) | `rx[0]`: firmware mode (u8)<br>`rx[1]`: loop mode (u8) | `MppTracker` (`0`)<br>`ClosedLoop` (`0`) | Mode: 0 = MPPT Tracker, 1 = Power Supply<br>Loop: 0 = ClosedLoop, 1 = OpenLoop |
| **PSU Target Voltage** | `0xC6` (`CMD_SET_CONFIG_PSU_TARGET`) | `rx[0..2]`: $V_{\text{target}}$ in mV (u16 big-endian) | `5000` mV ($5.0\text{ V}$) | Setpoint for PSU closed-loop regulation |
| **PSU Fixed Duty** | `0xC7` (`CMD_SET_CONFIG_FIXED_DUTY`) | `rx[0..2]`: raw duty (u16 big-endian) | `32768` ($50\,\%$) | Fixed duty for PSU open-loop mode |
| **Switch Resistance ($R_{\text{on}}$)** | `0xC8` (`CMD_SET_CONFIG_RON`) | `rx[0..2]`: $R_{\text{on}}$ in $\text{m}\Omega$ (u16 big-endian) | `6` $\text{m}\Omega$ | SEPIC MOSFET on-resistance (Infineon IPP060N06N) |
| **Reset Cutoff** | `0xC9` (`CMD_RESET_CUTOFF`) | Payload 0 | - | Clears `CUTOFF_TRIPPED` flag and resumes normal PWM operation |

### Safety Cutoff Trip and Reset Behavior

- The gate loop checks the live INA229 current and voltage and the live on-chip ADC
  Vin and Vout every tick (not during a sweep).
- Above a limit it sets `CUTOFF_TRIPPED` and holds the gate at 0 % duty until the
  host sends `CMD_RESET_CUTOFF` (`0xC9`). If the fault is still there, it trips again.
- The limits have hard ceilings (1000 mA, 40000 mV; PSU target 25000 mV). A value of
  0 or above the ceiling sets the ceiling, so a host cannot turn a cutoff off.

### Entering PowerSupply mode

PowerSupply mode drives the converter with no Pi watchdog, so it has three checks:

- The operator confirms in the workbench that the input is a bench supply, not the
  panel. The server refuses `psu_enabled` without `psu_confirm`.
- The firmware switches only on the second identical `CMD_SET_CONFIG_PSU` frame within
  1 s. `SpiMcuSource.set_power_supply_mode(enabled=True, confirm=True)` sends both.
- The firmware refuses the switch while a sweep runs, the relay is engaged, or a
  cutoff is latched.

## What it does

`src/main.rs` drives the SEPIC gate PWM on GPIO15 (`PWM_Gate`) at 100 kHz.
Depending on `FIRMWARE_MODE`, it either applies the SPI-commanded `DUTY`
(`MppTracker`) or regulates output voltage to `POWER_SUPPLY_VOUT_MV`
(`PowerSupply`). It also feeds that link real `(V, I)` measurements read from
the on-board INA229 power monitor over SPI0 (see "Sensing" below). Default
`#[embassy_executor::main]` also emits defmt log lines over RTT.

## Sensing

The board carries a TI INA229 (`firmware/pipico_board/src/ina229.rs`) measuring the
panel-side bus voltage and shunt current over SPI0 (GPIO16/17/18/19, see the
GPIO table below; GPIO20 is the MAX31865's chip select, held idle high so it
never floats onto the shared bus).

- **Shunt resistor**: `R_SHUNT = 10 mOhm` (0.010 ohm). Not on the schematic
  (the `Device:R_US` symbol carries a generic placeholder value) - given
  directly by the project operator.
- **Wire units**: the firmware reports V in **millivolts** and I in
  **milliamperes** as saturating u16 over the existing 12-byte Pi frame
  (negative current clamps to 0). Calibration (register scaling, SHUNT_CAL)
  lives entirely in the firmware, next to the sensor; the Pi side just
  constructs `SpiMcuSource()` (its defaults already match).
- **SPI mode**: the INA229 samples MOSI on the SCLK falling edge and shifts
  MISO out on the rising edge (datasheet Section 7.5.1) - CPOL = 0, CPHA = 1
  (SPI mode 1), clocked at 1 MHz. This is a different, independent SPI bus
  from the RPi-facing PIO link described above (which is a fixed-protocol
  bit-banged mode 0 frame, unrelated to this device's timing).

### Panel temperature (MAX31865, off by default)

`firmware/pipico_board/src/max31865.rs` has a working PT100 driver. It is
switched off with `MAX31865_ENABLED = false` in `main.rs`, because no PT100
probe is fitted: the bench probe is a PT1000, incompatible with the board's
fixed reference resistor, and with no probe every read logs a fault.

When off, the firmware never initializes or reads the chip, and the SPI
frame reports "no temperature" (`TEMP_NOT_AVAILABLE_CC`, read as `None` on
the Pi). Set it to `true` once a PT100 is fitted. Check `THREE_WIRE` in
`max31865.rs` against the probe and the board's 2/3-wire jumper first.

### On-chip ADC

`ADC_PWR`/`ADC_VOUT`/`ADC_Input_Curr` (GPIO26-28) are read every 100 ms and
logged at ~1 Hz in millivolts.

#### Calibration (`adc_cal.rs`)

Every raw code goes through one straight line, fitted on the bench against
the INA229 (which reads the same input node as `ADC_PWR`):

```text
pin voltage = 0.79322 mV x (code - 13.19)
```

then the divider ratio. The zero (about 13 codes, ~90 mV at the terminals
on `Low`) was the main error: before it, `ADC_VOUT` showed ~90 mV with 0 V
on the output. Checked against a meter with the converter switching: 7.00 V
read as 7.006 V. The RP2040-E11 DNL steps (codes 512 and 1536) are not
corrected and leave up to ~50 mV near 3.4 V and 10.2 V.

The `ADC cal:` log line (1 Hz) prints each channel's raw code, averaged
over the second, beside the INA229: one calibration point per line. See
`docs/hardware_v1/calibration.md` for why it is needed and how to redo it.

- **`ADC_PWR`/`ADC_VOUT`**: Both go through a 3x 75k + 10k
  (1% tolerance) divider, ADC reading across the 10k: `V_actual = V_adc *
  235k/10k = V_adc * 23.5` at the as-built divider (see the range table
  below for lower-range jumper options).
- **Divider range jumpers**: 1 or 2 of the three 75k resistors ahead of the
  10k leg can be bridged out to trade full-scale range for ADC resolution
  at lower operating voltages (a fixed ADC offset error is a much bigger
  fraction of the reading when few of the 4095 codes are in use). Ganged
  across both channels. Set the Vin and Vout ranges in the Pico Config
  page to match whichever jumpers are actually shorted. No reflash. The
  range is not auto-sensed and not saved on the board: the firmware boots at
  `Low`, and the Pi sends the two ranges again when the link comes back.
  Other settings return to defaults after a board restart. The selected
  range is logged at boot. Range readback and auto-detection are not done.

  | `AdcDividerRange` | Jumpers shorted | Divider | Full scale |
  |-------------------|------------------|---------|------------------------------|
  | `Full` (no jumper)  | 0 (all 3x 75k in series) | 235k/10k | ~75.6 V |
  | `Mid`              | 1 (2x 75k remain)        | 160k/10k | ~51.5 V |
  | `Low`              | 2 (1x 75k remains)       | 85k/10k  | ~27.3 V |

  The firmware boots at `Low`. A board with no jumper fitted is `Full`.

- **After changing the range**, the ADC gain/zero fit above still applies -
  it describes the RP2040's own ADC, not the divider. What changing the
  range needs: move the jumpers, set the ranges in the Pico Config page,
  then check `ADC_VOUT`/`ADC_PWR` against a meter at two points. See
  "Changing the ADC range" in `docs/hardware_v1/calibration.md`.

## Curve tracer

`Tracer_En` (GPIO2) switches relay K1, routing the panel input to a bleed
path for I-V curve sweeps instead of the normal SEPIC path. Both it and
`Tracer_pwm` idle low/0 at boot, which is also normal MPPT operation
(SEPIC path active, tracer released).

**The bleed path is a linear current sink, not a switched load.**
`Tracer_pwm` (GPIO3, hardware PWM at 10 kHz - `PWM_SLICE1` channel B) is
low-pass filtered by two RC stages (R1/C29, R3/C30 - 10K + 100nF each) into
an analog setpoint; op-amp U5 (OPA171) then servos Q3's gate until the
voltage across the 100 mOhm sense resistor R29 matches it. Q3 runs in its
linear region as a voltage-controlled current source, so **`Tracer_pwm`'s
duty commands a load current**, not a switching ratio. The 10 kHz is just
the DAC carrier - the RC stages (tau = 1 ms each) filter its ripple, and a
setpoint step settles in ~10 ms.

Two consequences worth knowing before touching the sweep:

- Full scale is amps (the ESP32-C3 reference device's equivalent load is
  ~3.9 A) while a small lit panel sources a couple hundred mA, so almost
  the entire duty range commands more current than the panel can deliver
  and simply pins it at short-circuit. This is what auto-ranging exists to
  solve (see "Sweep" below).
- Q3 dissipates that current linearly at the panel's full voltage, so the
  sweep is bounded by the `TRACER_I_MAX_MA` / `TRACER_P_MAX_MW` cutoffs
  (a ~23 V x 0.7 A envelope) plus a hard
  `TRACER_SWEEP_DUTY_MAX_PERCENT` (20 %) duty ceiling as a backstop if
  those readings are ever wrong. A sweep's worst-case dissipation is the
  panel's own MPP, since that is where V*I peaks; two panels in series at
  full sun is ~20 W, so the cutoffs bound the sweep below what the array
  can deliver. Sweeps are seconds rather than continuous, but the
  reference device's `LESSONS.md` flags MOSFET heating over repeated
  sweeps on its unheatsinked build - worth a heatsink on Q3 and an eye on
  its temperature if you sweep back-to-back near these limits.

**Trigger**: either a single debounced press of **But1** (GPIO0,
active-low), or the Pi sending `CMD = 0xB2` on a normal SPI frame
(`SpiMcuSource.start_sweep()`) - both start exactly one sweep. A sweep
already running ignores further triggers from either source, and a
still-held button only re-arms once released. Runs as its own task
(`mode_curve_tracer.rs`), independent of `FirmwareMode` - a
`TRACER_ACTIVE` flag forces the SEPIC gate duty to 0 for the sweep's whole
duration, regardless of whether `MppTracker` or `PowerSupply` is active.

**Demo sweep**: `CMD = 0xB5` (dim) / `0xB6` (bright)
(`SpiMcuSource.start_demo_sweep()`) replay one of two curves captured on
this bench instead of sweeping a real panel - same progress and bulk-read
path as a real sweep, but the relay and bleed load are never driven.
Useful for exercising the Pi, the server, and the web UI over real SPI
without a lit panel on the bench. It still sets `TRACER_ACTIVE` like a
real sweep, though, so the SEPIC gate duty is forced to 0 for the
replay's whole ~5 s duration even though nothing is actually being swept.

**Auto-range**: each sweep first finds its own top, so the 20 recorded
points span the real curve rather than piling up past the knee. It reads
Voc at zero load, then doubles the commanded current - probing upward
only, never down: the bleed path's RC filter still reads the previous,
higher current for a while after a downward step, which threw off an
earlier version of this search - until the panel voltage collapses below
`TRACER_COLLAPSE_PERCENT_OF_VOC` (15 %) of Voc. A collapsed panel is
delivering its short-circuit current, so that reading is Isc directly;
the last probe before it (still regulating) gives the sink's mA-per-duty
rate. The knee duty follows from those two readings by arithmetic, not a
search. The sweep then runs up to that knee plus
`TRACER_SWEEP_HEADROOM_PERCENT` (115 %) headroom. Each probe settles for
the same `TRACER_SETTLE_MS` (250 ms) as a recorded sweep point, because a
probe's current reading now sets the sweep's whole range and needs to be
just as settled. Doubling rather than a linear scan because Isc can land
anywhere from a fraction of a percent to most of full scale depending on
panel and light. If Voc is under `TRACER_MIN_VOC_MV` (500 mV) there is no
panel worth sweeping (dark, disconnected, or the relay didn't transfer)
and the sweep aborts; if the panel never collapses even at the duty cap,
the sweep runs to the cap and the curve stops short of Isc. This replaces
the reference device's manual "set current range" dial.

**Sweep**: `Tracer_pwm` steps from 0 to that auto-ranged top in the default 20 points
(`TRACER_SWEEP_POINTS`), unevenly spaced: a coarse leg covers the flat
region below the knee, most of the budget is spent in a fine band across
the knee, and a short tail reaches the top to pin Isc
(`sweep_duty_for_step` in `mode_curve_tracer.rs`). Each step settles
250 ms (`TRACER_SETTLE_MS`), then averages 40 consecutive fresh INA229
readings (`TRACER_AVG_SAMPLES`, gated on a sample-freshness counter - not
a fixed delay, same pattern as `power_supply` mode's `ClosedLoopState`).
A safety
cutoff (`TRACER_I_MAX_MA` 700 mA, below the INA229's 1 A full scale so a
breach still reads accurately; `TRACER_P_MAX_MW` 16.1 W) aborts the sweep
when breached rather than only logging: it zeroes the PWM and returns to
idle, but leaves the relay engaged (see "Relay lifetime" below).
The cutoff is checked continuously during the settle window
(`TRACER_SETTLE_POLL_MS`), not only after it, so a spike right after a
duty step is caught quickly; a stalled INA229 read also aborts the sweep
(`TRACER_SAMPLE_TIMEOUT_MS`) rather than hanging it and the SEPIC gate
force-zeroed forever. All constants live in `mode_curve_tracer.rs` and are
starting points that need on-target re-tuning; there is no
schematic-derived time constant for the bleed path to derive them from
analytically.

**Relay lifetime**: `Tracer_En` stays engaged across any number of
sweeps, no longer released automatically when a sweep ends, breach or
not. **But1** only starts a sweep; releasing the relay is a separate,
explicit action - send `CMD = 0xB3` (`SpiMcuSource.release_relay()`) from
the Pi. This lets several sweeps run back-to-back without the relay
re-clicking between them.

**Results**: dumped via `defmt`/RTT as `(V_mV, I_mA)` lines when the sweep
completes or aborts, and separately fetchable from the Pi via
`SpiMcuSource.request_sweep()` (`mpp_sdk/io/spi_mcu.py`). The most recent
sweep's result is held in `mode_curve_tracer.rs` until fetched once
(`take_last_sweep()`); a three-step handshake rides on top of the steady
telemetry frame without changing its shape:

1. Pi requests a dump via a spare MOSI byte (`CMD`, `0xB1`) on an ordinary
   frame - duty control is unaffected.
2. Pico acks on the *next* ordinary frame via a spare MISO byte (`ACK`):
   `0x80 | point_count` if a result is ready, `0x00` otherwise.
3. Once armed, the Pi issues one distinct, larger SPI transaction (83
   bytes for the default 20-point sweep: `MAGIC | N_POINTS | (V,I) x N |
   CHECKSUM`) to fetch it - separate from, not a growth of, the 12-byte
   telemetry frame.

A frame timeout at any point in the handshake (Pi didn't follow through,
or a torn frame) resets straight back to normal telemetry rather than
leaving `spi_pio_task` expecting a frame shape that never arrives - see
`BulkState`'s doc comment in `spi_slave_pio.rs`.

**Streaming**: alongside the bulk read above (which stays authoritative -
this is an additional, optional view of a sweep *in progress*, not a
replacement), the Pi can poll each point as `run_sweep` captures it
instead of waiting for the whole sweep to finish. `mode_curve_tracer.rs`
publishes a `SweepProgress` (`index`, `V_mV`, `I_mA`, `active`,
`final_point`) after every captured point, plus once more with
`active: false` when the sweep ends (breach or not) - `peek_progress()`
reads it without consuming, so a dropped poll is not a lost measurement.

The Pi requests one snapshot via `CMD = 0xB4` (`SpiMcuSource.poll_sweep_progress()`)
on an ordinary frame; same one-exchange lag as the bulk-read ack above -
the *next* exchange's MISO carries the reply, reusing the steady frame's
spare bytes rather than growing it:

```text
[ IDX | V_H | V_L | I_H | I_L | FLAGS | 0x00 | 0x00 | CHECKSUM | ACK | 0x00 x 2 ]
```

`IDX` is `0..TRACER_SWEEP_POINTS`, or `0xFF` for two distinct cases that
share the sentinel: no sweep has ever run yet (`FLAGS` bit 1 clear), or a
sweep that captured zero points, e.g. `auto_range()` aborted immediately
(`FLAGS` bit 1 set - there's no real last point to report, but it is a
real "sweep is over" update and must not be read as "nothing new").
`FLAGS` bit 0 is `active`, bit 1 is `final_point` - `final_point` is what
tells the two `0xFF` cases apart, so a consumer must check it before
treating `IDX == 0xFF` as "no update". `CHECKSUM`/`ACK` follow the same
CRC-8 convention as the telemetry frame (`ACK` is always `0x00`
here - a progress reply never also acks a bulk-dump request). Frame length
is unchanged at 12 bytes - unlike the bulk read, this fits entirely inside
the steady frame's existing shape.

## Status indicators

Two independent LEDs answer two different questions:

- **GPIO14 (`Blinky`)**: is the firmware alive at all? Toggles ~1 Hz in
  the main loop regardless of SPI activity - a frozen LED means a hung
  firmware, not just "no traffic right now."
- **GPIO4 (4x WS2812 NeoPixels, `PIO1` + its own DMA channel, decoupled
  from the SPI-slave task)**: multi-status indicators:
  - **LED 0**: $V_{\text{in}}$ ADC level (`ADC_PWR`).
  - **LED 1**: $V_{\text{out}}$ ADC level (`ADC_VOUT`).
  - **LED 2**: $I$ ADC level (`ADC_Input_Curr`).
    - *Colors*: Green when $< 50\,\%$ of full scale, Yellow $\to$ Orange $\to$ Red for in-between
      values, and Blinking Red when saturated / over the limit for that jumper setup ($\ge 4090$ raw
      ADC codes).
  - **LED 3**: SPI communication status heartbeat. Flashes green briefly on every
    successfully-received SPI frame, dark otherwise.

## Dimmer

`src/dimmer.rs` drives the halogen lamp dimmer over I2C and sets its firing angle from the Pi.

- GPIO5 and GPIO6 cannot be an I2C pair on the RP2040, so the master is bit-banged
  (open drain, timer awaits between bits, clock-stretch timeout, bus recovery).
- The lamp is off at boot. The Pico stops its Set alpha when the SPI link is lost, and 3 s after the last
  valid `0xD1`. The dimmer timeout then turns the lamp off within 2 s.
- Wiring, I2C frames, safety rules and the `0xD1`/`0xD2` byte layouts:
  [docs/hardware_v1/dimmer_link.md](../../docs/hardware_v1/dimmer_link.md).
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

## Script Test

![Simple Usage](script_test.png)
