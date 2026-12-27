# Measurement procedure

How to capture curves and run algorithms by hand. For an automated session, see the
[measurement quickstart](measurement_quickstart.md).

## Safety

- **The lamp is on mains.** While mains is on, do not touch the dimmer, its cables or the lamp. The panels
  are not connected to mains: you can move them with care, with the lamp off. See the
  [safety rules](hardware_v1/dimmer_bench.md#safety-rules).
- The server has no login. **Never expose it to the internet.**
- Q3 (the tracer current sink) needs its heatsink.
- Keep a load on the output at all times.

Firmware cutoffs set the duty to 0 during a run:

| Cause | Limit |
| --- | --- |
| Pi silent | about 500 ms |
| Only bad CRC | 500 ms |
| INA229 gives no reading | 50 ms |
| Over current | default 1.0 A |
| Over voltage | 45 V input, 40 V output |

- Current and voltage cutoffs latch. Use **Reset Tripped Cutoff**. The host can only lower the limits.
- The Pi also aborts on `v_max`, `i_max`, `v_out_max` and SPI link loss. This works only while the
  controlling process runs.

Load choice:

- The bench uses 50 Ω for the Solartec + Luxen string, rated 10 W or more (see
  [panel wiring](hardware_v1/panel_wiring.md)).
- Keep `Vout ≈ sqrt(P · R)` below `v_out_max` (25 V). At 50 Ω that means less than about 12 W.
- Keep the panel power below 80% of the resistor rating.

## Before you start

- [ ] Wiring as in [Wire the Pico](pi_setup.md#wire-the-pico).
- [ ] Firmware in `MppTracker` mode.
- [ ] Panels lit. A dark sweep aborts.
- [ ] Server started: `uv run mpp-sdk curve-tracer-web` (or with `--demo`).
  See [Start the server at boot](pi_setup.md#start-the-server-at-boot).

## Capture one curve

1. Open port 8000. Open **Tools**, **Manual measure**.
2. Check the connection pill: **PICO connected**, **Replay on the board** or **Demo**.
3. Choose **Type**: **Baseline**, **Tilted** or **Dimmed**. For Tilted and Dimmed, choose the panel B
   angle from the list, or choose **Other angle...** and type it. Baseline saves 90.
4. Press **Start Measurement**. The sweep has 40 points.
5. Fill the save form: a label (for example `2026-09-08 baseline lamp 30cm`), lamp distance in cm, notes.
6. Press **Save curve**. The curve is under **Curves > Baseline**.

## Curve types

- **Baseline:** full light, both panels at 90 degrees.
- **Tilted:** full light, panel B at another angle.
- **Dimmed:** less light than normal. Panel B can be at any angle.

## Tilted series

- Lamp angle: light from 180 toward 0 degrees. 90 degrees faces the light.
- Panel A stays at 90. Panel B takes any angle from 0 to 90. Measure it on your mount.
- Name the positions of your mount in **Tools**, **Mount positions**. Each rig has its own list.
- The angle is approximate. Describe a condition with its measured I-V curve (current ratio,
  number of peaks), not with the angle.
- Use a label prefix plus the angle.
- Compare with `uv run mpp-sdk compare-measured`.

## Files

- Curves: `data/curves/`. Runs: `data/runs/`.
- Change them with `MPP_SDK_CURVE_DIR` and `MPP_SDK_RUN_DIR`.

## Run an algorithm from the workbench

On the **Run an algorithm** tab set:

| Field | Default |
| --- | --- |
| Algorithm | |
| Reference curve | or None |
| Duration | 10 s (max 600 s) |
| Starting duty | |
| `v_max` / `i_max` / `v_out_max` | 45 V / 0.9 A / 25 V |

- Abort happens after 5 bad readings in a row and at least 50 ms.
- Press **Start run** and confirm. Press **Stop run** to end.
- After it, **Open in player** or **Start another run**.
- Demo mode gives simulated data.

## Run from the command line

```bash
uv run mpp-sdk run-algorithm --algorithm "P&O" --duration-s 10 --label bench-check
uv run mpp-sdk plot-run
```

- It sweeps first. To reuse a curve: `--no-sweep --curve <path>`.
- Limits: `--v-max`, `--i-max`, `--v-out-max`. They can only lower the board limits. SPI: `--bus`, `--device`, `--speed-hz`.

## Bench sessions

- **Tools > New checklist**. Saved checklists are in **Results** (type **Sessions**).
- Templates: `single-panel-characterization`, `full-setup-characterization`, `dimmer-bench`.
- Step statuses: todo, done, failed, skipped.
- Step kinds: check, number or text, curve or run (an automatic session links them). Add notes per step.
