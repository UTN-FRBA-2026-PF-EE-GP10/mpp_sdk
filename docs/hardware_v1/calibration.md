# ADC calibration (hardware v1)

V in comes from the INA229 (no calibration needed). V out comes from the RP2040 on-chip ADC, which needs one.

## The conversion

The firmware uses one straight line, then the divider ratio (8.5 on `Low`):

```text
pin voltage = 0.79322 mV x (code - 13.19)
```

- Gain (0.79322 mV/code) and zero (13.19 codes) are in `firmware/pipico_board/src/adc_cal.rs`.
  `ADC_PWR`, `ADC_VOUT` and `ADC_Input_Curr` share one ADC, so they share the line.
- The zero offset is about 90 mV at the terminals on `Low`.

Meter check (2026-09-19):

| Test | Meter | ADC_VOUT |
| --- | --- | --- |
| Output at 0 V, converter off | 0.000 V | 0.000 V |
| Supply on the output | 5.030 V | 5.006 V |
| Converter running, D = 0.45, 5 V in, 10 Ω | 3.2 V | 3.221 V |
| Converter running, D = 0.40, 12 V in, 10 Ω | 7.00 V | 7.006 V |

!!! note "Remaining error"
    The RP2040 ADC has uneven steps near codes 512 and 1536 (errata RP2040-E11; about 3.4 V and 10.2 V on `Low`).
    Expect up to about 50 mV of error there. For better accuracy use the INA229 (V in only).

## When to redo it

Redo it on a different board or after you change the Pico. A change of ADC range does **not** need it.

## How to redo it (about 15 minutes)

You need a bench supply and a multimeter.

!!! warning "The log line is missing"
    The current firmware does not print the `ADC cal:` line, so you cannot read `raw`.
    Add that log to `onchip_adc_task` (`main.rs`) before a redo. The checks below read the same log.

1. Keep the duty at 0. Leave the server idle. Do not press **Start Measurement** or **Start run**.
2. Connect the supply to the input J3: + on pin 1 or 2, - on pin 3 or 4. Set a 50 mA current limit.
3. Read the log with the debug probe (`cargo run --release` in `firmware/pipico_board`). It prints once per
   second:

   ```text
   ADC cal: PWR raw=1495.4 ... | INA229 V=9970 mV
   ```

4. Take two points far apart: 1 to 2 V, and near the top of the range (18 V on `Low`). Hold each for 10 s and
   write `raw` and `INA229 V`. Do not use two high points: the zero comes out wrong.
5. With points (c1, V1) and (c2, V2), in codes and terminal mV, and divider ratio R (8.5 on `Low`):

   ```text
   slope = (V2 - V1) / (c2 - c1)       terminal mV per code
   zero  = c1 - V1 / slope             codes
   gain  = slope / R                   pin mV per code
   ```

   Example: (192.4, 1200) and (2677.6, 17970) give slope 6.748, zero 14.6, gain 0.7939.
   The firmware numbers come from an eight-point fit.
6. In `adc_cal.rs`: `UV_X100_PER_CODE` is the gain in µV x 100 (0.7939 mV is 79390), `ZERO_CODE_X100` is the
   zero x 100 (14.6 is 1460). Build and flash.

## Check the result

Put the supply on the **output** J4 (+ on pin 1 or 2, - on pin 3 or 4). This is safe with duty 0: the output
diode stops the supply from feeding the converter. `ADC_VOUT` in the log must agree with the meter within about
50 mV at two or three voltages.

!!! danger "Never run the converter with no load"
    With nothing on the output, the SEPIC output rises far above the input: about 50 V at 10 % duty with 18 V in.
    To check V out while it switches, put a load resistor on the output (10 Ω, 10 W) and use
    `scripts/duty_sweep.py`.

## Changing the ADC range

The ranges are `Low` (about 27.3 V), `Mid` (51.5 V) and `Full` (75.6 V). Lower range means more resolution.
Use `Low` for one panel (default) and `Mid` for two in series (34 to 45 V open circuit by label).
The range table is in `firmware/pipico_board/README.md`.

### 1. Move the jumpers

Each divider has three 75k resistors in series ahead of a 10k leg. Jumpers bridge two of them. Designators are
on the "AnalogConverters" schematic sheet under `hardware/`.

- Input (`ADC_PWR`): `JP6`, `JP7`. `JP9` is a fixed link: leave it shorted.
- Output (`ADC_VOUT`): `JP8`, `JP13`. `JP10` is a fixed link: leave it shorted.

| Range | Input jumpers shorted | Output jumpers shorted |
| --- | --- | --- |
| `Full` | none (as built) | none |
| `Mid` | one of `JP6`/`JP7` | one of `JP8`/`JP13` |
| `Low` | `JP6` and `JP7` | `JP8` and `JP13` |

### 2. Set the ranges

Set the Vin and Vout ranges in the **Pico Config** page to match the jumpers. No reflash is needed.

- The board does not sense the jumpers. The page shows what the Pi last sent.
- The board does not save the setting. The Pi sends the two ranges again when the link returns after a loss.
- Other settings (cutoffs, `Ron`, MAX31865, PSU) return to defaults after a board restart. The Pi does not
  send them again.
- A restart faster than the poll period is not detected. After any known power loss, send the ranges again.

### 3. Check the result

This check also needs the `ADC cal:` log line (see the warning above).
Put about 2 V on the input and compare the `ADC cal:` line with a meter. Then check near the top of the range
(about 25 V on `Low`). Expect agreement within about 1 %.
If not, adjust `RATIO_LOW_X100`, `RATIO_MID_X100` or `RATIO_FULL_X100` in `adc_cal.rs`. Do not change the gain
or zero: they describe the ADC, not the divider.

## Input resistance against the ideal SEPIC formula

Run `uv run python scripts/check_rin_model.py`. It uses the 10 Ω duty sweep (5 V in, D 0.05 to 0.45) and the two
long holds. Measured R_in is V_in / I_in. The formula is `R_load * ((1 - D) / D)^2` (lossless).

- Median relative error 5.2 %, maximum 409 % (at D 0.05).

| D | Error |
| --- | --- |
| 0.05 | 409 % |
| 0.10 | 94 % |
| 0.15 | 35 % |
| 0.20 | 13 % |
| 0.25 | 5.2 % |
| 0.30 | 1.2 % |
| 0.35 | -0.9 % |
| 0.40 | -2.5 to 7.8 % |
| 0.45 | -3.3 % |

- Below D 0.25 the formula is too high: fixed losses dominate. Efficiency is 28 % at D 0.05 (35 mW in),
  43 % at 0.10, 64 % at 0.20 and 82 % at 0.45. The loss is 25 to 35 mW from D 0.05 to 0.10.
  A lossless converter would show 2529 Ω at D 0.05, the measured value is 709 Ω.
- DCM may add to this, but it is not proven: there is no inductor current data. I_in is only about 7 mA there.
- `load_ohms` is the typed `--load-ohms` value, not a measurement.
- **Use the formula only for D above about 0.25.**
