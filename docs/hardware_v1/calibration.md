# ADC calibration (hardware v1)

The board measures V in with the INA229, and V out with the RP2040's
on-chip ADC. The INA229 needs no calibration. The on-chip ADC does, and
this page explains why and how.

## What it does

- The ADC gives a raw code (0 to 4095). The firmware converts it with one
  straight line, then multiplies by the divider ratio (8.5 on `Low`):

  ```text
  pin voltage = 0.79322 mV x (code - 13.19)
  ```

- The gain (0.79322 mV per code) and the zero (13.19 codes) are in
  `firmware/pipico_board/src/adc_cal.rs`. `ADC_PWR`, `ADC_VOUT` and
  `ADC_Input_Curr` share one ADC, so they share the line.
- The ADC reads about 13 codes at 0 V. On `Low` that is about 90 mV at the
  terminals. Before the calibration, V out showed 85-95 mV with 0 V on the
  output, and readings below 1.2 V were 6-16 % high. From 3 V to 18 V they
  were within 0.5 %.

Check against a multimeter (2026-09-19):

| Test | Meter | ADC_VOUT |
|------|-------|----------|
| Output at 0 V, converter off | 0.000 V | 0.000 V |
| Supply on the output | 5.030 V | 5.006 V |
| Converter switching, D = 0.45, 5 V in, 10 Ohm load | 3.2 V | 3.221 V |
| Converter switching, D = 0.40, 12 V in, 10 Ohm load | 7.00 V | 7.006 V |

!!! note "Remaining error"
    The RP2040 ADC has uneven code steps near codes 512 and 1536 (errata
    RP2040-E11; about 3.4 V and 10.2 V at the terminals on `Low`). A
    straight line cannot follow them: expect up to about 50 mV of error
    there. For better accuracy, use the INA229 (V in only).

## When to redo it

- On a different board, or after you change the Pico.

Changing the ADC range does **not** need a redo. The gain and zero
describe the RP2040's own ADC, not the divider ahead of it. See "Changing
the ADC range" below for what a range change does need.

## How to redo it (about 15 minutes)

You need a bench power supply and a multimeter.

!!! warning "The log line is missing"
    The current firmware does not print the `ADC cal:` line, so you cannot
    read `raw`. Restore that log in `onchip_adc_task` (`main.rs`) before a
    redo. It was removed in PR #130. The checks below read the same log.

1. **Keep the duty at 0.** Leave the workbench server idle. Do not press
   **Start Measurement** or **Start run**.
2. **Connect the supply to the input**, J3: + on pin 1 or 2, − on pin 3 or
   4. Set the current limit to 50 mA.
3. **Read the log** with the debug probe
   (`cargo run --release` in `firmware/pipico_board`). Once per second the
   firmware prints a line like this:

    ```text
    ADC cal: PWR raw=1495.4 ... | INA229 V=9970 mV
    ```

    `raw` is the ADC code, and `INA229 V` is the true voltage.

4. **Take two points, far apart.** One low (1-2 V) and one near the top
   of the range (18 V on `Low`). Hold each voltage for 10 s and write down
   `raw` and `INA229 V`. Do not use two high points: the zero then comes
   out wrong.
5. **Calculate the two numbers.** With points (c1, V1) and (c2, V2), in
   codes and terminal mV, and the divider ratio R (8.5 on `Low`):

    ```text
    slope = (V2 - V1) / (c2 - c1)       terminal mV per code
    zero  = c1 - V1 / slope             codes
    gain  = slope / R                   pin mV per code
    ```

    Example (2026-09-19): (192.4, 1200) and (2677.6, 17970) give
    slope 6.748, zero 14.6 and gain 0.7939. The numbers in the firmware
    come from a fit through all eight points taken that day; two points
    give almost the same line.

6. **Put them in `adc_cal.rs`**: `UV_X100_PER_CODE` is the gain in
   microvolts x 100 (0.7939 mV becomes 79390), `ZERO_CODE_X100` is the
   zero x 100 (14.6 becomes 1460). Build and flash.

## Check the result

Put the supply on the **output**, J4: + on pin 1 or 2, − on pin 3 or 4.
This is safe with the duty at 0: the output diode stops the supply from
feeding the converter. Compare `ADC_VOUT` in the log against the meter at
two or three voltages. It must agree within about 50 mV.

!!! danger "Never run the converter with no load"
    With nothing on the output, the SEPIC output rises far above the input:
    about 50 V at 10 % duty with 18 V in. To check V out while the converter
    switches, put a load resistor on the output (10 Ohm, 10 W) and use
    `scripts/duty_sweep.py`.

## Changing the ADC range

The board has three ranges: `Low`, `Mid`, `Full`. Each range trades full-scale
voltage for ADC resolution. `Low` gives the most resolution but the lowest
ceiling; `Full` gives the highest ceiling but the least resolution per volt.

The full-scale values (`Low` about 27.3 V, `Mid` about 51.5 V, `Full` about
75.6 V) are in the range table in `firmware/pipico_board/README.md`. Use
`Low` for one panel (the firmware default) and `Mid` for two panels in
series (about 35 V open-circuit).

This needs three steps: move the jumpers, set the ranges in the Pico Config
page, and check the result against a meter. It does **not** need a new gain/zero fit
(see "When to redo it" above).

### 1. Move the jumpers

Both the input divider (feeds `ADC_PWR`) and the output divider (feeds
`ADC_VOUT`) have three 75k resistors in series ahead of a 10k leg. Two of
the three resistors, on each divider, can be bridged out with a jumper:

- **Input**: `JP6` bridges out one 75k resistor, `JP7` bridges out another.
  `JP9` is a fixed link between the input terminal and the rest of the
  divider. Leave `JP9` shorted; it is not part of the range choice.
- **Output**: `JP8` bridges out one 75k resistor, `JP13` bridges out
  another. `JP10` is the equivalent fixed link on the output side. Leave
  `JP10` shorted too.

With no jumper fitted, a divider is in its `Full` range: that is how the
board is built. These designators come from the "AnalogConverters" sheet of
the schematic under `hardware/`.

Short 0, 1, or 2 of `{JP6, JP7}` (input) and the same count of `{JP8,
JP13}` (output) to pick the range:

| Range | Input jumpers shorted | Output jumpers shorted |
|-------|------------------------|--------------------------|
| `Full` | none | none |
| `Mid` | one of `JP6`/`JP7` (either) | one of `JP8`/`JP13` (either) |
| `Low` | both `JP6` and `JP7` | both `JP8` and `JP13` |

The two resistors on each side are the same value (75k, 1%), so it does not
matter which one you bridge for `Mid`.

### 2. Set the ranges

Set the Vin and Vout ranges in the Pico Config page to match the jumpers.
No reflash is needed.

- The board does not sense the jumpers. The page shows what the Pi last sent.
- The board does not save the setting. The Pi sends the two ranges again when
  the link comes back after a loss (for example a Pico power cycle).
- Other settings (cutoffs, `Ron`, MAX31865, PSU) return to defaults after a
  board restart. The Pi does not send them again.
- A restart faster than the poll period is not detected. Open the Pico Config
  page and send the ranges again after any known power loss.
- Not done: reading the range back from the board, and auto-detecting it
  (for example from the `ADC_PWR` to INA229 ratio: about 8.5 `Low`, 16 `Mid`,
  23.5 `Full`). Both need firmware changes and bench work.

### 3. Check the result

Put a supply on the input, about 2 V, and read the `ADC cal:` log line
against a meter. Then move the supply near the top of the new range (for
example, about 25 V on `Low`) and check again. Expect agreement within
about 1 %.

If it is off by more than that, the range's divider ratio is slightly off
(the 75k/10k resistors are 1% parts, and three of them stack). Adjust that
range's ratio in `firmware/pipico_board/src/adc_cal.rs`
(`RATIO_LOW_X100`/`RATIO_MID_X100`/`RATIO_FULL_X100`) to the measured
value. Do not touch the gain or zero: those describe the RP2040's ADC, not
the divider, and a range change does not affect them.

## Input resistance against the ideal SEPIC formula

Check with `uv run python scripts/check_rin_model.py`. It uses the committed 10 Ohm duty sweep (5 V in, D 0.05 to 0.45)
and the two long holds. Measured R_in is V_in / I_in. `SEPICConverter` is lossless, so it gives the same numbers
as the ideal formula `R_load * ((1 - D) / D)^2`.

- Median relative error is 5.2 %. The maximum is 409 % (at D 0.05).
- The ideal formula is within 10 % from D 0.25 to 0.45 (errors 5.2 % at 0.25, 1.2 % at 0.30, -0.9 % at 0.35,
  -2.5 % to 7.8 % at 0.40, -3.3 % at 0.45).
- Below D 0.25 the formula is too high: 13 % at D 0.20, 35 % at 0.15, 94 % at 0.10, 409 % at 0.05. The measured
  R_in is lower because the converter draws more input current than the lossless ratio gives.
- Fixed losses dominate at low duty. Efficiency (V_out^2 / R_load over V_in * I_in) is 28 % at D 0.05
  (35 mW in, 9.9 mW out), 43 % at 0.10, 64 % at 0.20 and 82 % at 0.45. The loss is 25 to 35 mW at D 0.05 to
  0.10. A lossless converter would give 2529 Ohm at D 0.05 against 709 Ohm measured.
- DCM may add to this at low duty, but it is not proven: the data has no inductor current.
- I_in is only about 7 mA at D 0.05 (1 mA resolution, about 14 % there). This does not explain the 409 %.
- `load_ohms` comes from the typed `--load-ohms` argument of `scripts/duty_sweep.py`, not from a measurement.
- Use the formula for D above about 0.25 on this bench. Below that, do not rely on it.
