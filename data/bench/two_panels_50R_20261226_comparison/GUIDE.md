# How to read this dataset

Start here. [README.md](README.md) has the result tables and the known limits. This page gives the context and
the meaning of each file and field.

## Why this dataset exists

It is the main measurement: the same light for seven trackers, enough passes (11) for a paired statistical
test, one peak (90 degrees) and two peaks (57 degrees). Two smaller datasets from the same night were added
after it, each to answer a doubt that this one cannot:

| Dataset | Doubt | Answer |
|---------|-------|--------|
| [recall](../two_panels_50R_20261226_recall/GUIDE.md) | Does the memory of AEE help when a light comes back? | Not shown (p = 0.22). |
| [replication](../two_panels_50R_20261226_replication/GUIDE.md) | Does the two-peak result happen again? Did P&O fail only because of its start? | It happens again. P&O ends on the peak nearest to its start. |

## Context

- Project: maximum power point tracking (MPPT) for photovoltaic panels, a final engineering project at UTN-FRBA.
- Goal of this session: compare seven tracking algorithms on real hardware, with the same light for all.
- Hardware: two 10 W panels in series, a SEPIC converter, a 50 Ohm resistive load, a dimmed 220 V halogen lamp.
- Who does what: the algorithms ran in Python on the Raspberry Pi. The Pi Pico board read voltage and current
  and set the duty cycle. No algorithm ran on the microcontroller in this session.
- Session date: 25 December 2026 (local time). File names and labels use UTC, so they say 26 December.
  The export removed the times of day: `captured_at` is midnight in every file.
- Protocol: `comparison-57` (`mpp_sdk/sessions/protocol.py`), panel B first at 57 degrees, then at 90 degrees.

### The problem

- The duty cycle `D` is the only control. A higher `D` lowers the panel voltage.
- Each panel has a bypass diode. With panel B tilted, the two panels get different light, so the power curve
  can have two peaks. The higher one is the best point.
- Panel B at 90 degrees: one peak. At 57 degrees: two peaks. A tracker that only looks near its current point
  can stop on the lower one.

### The algorithms

| Name | Short name | Type | Idea |
|------|------------|------|------|
| P&O | `po` | local | Change `D` by a fixed step. Keep the direction if the power goes up. |
| Adaptive P&O | `apo` | local | P&O with a step that follows the slope. |
| InCond | `incond` | local | Uses the slope `dI/dV` to find the peak. |
| Fuzzy | `fuzzy` | local | Fuzzy rules choose the step. |
| Scan&Track | `scan` | global | Sweep `D`, then track the best point found. |
| PSO | `pso` | global | Particle swarm search, then track. |
| AEE | `aee` | global | Our own method. It remembers past peaks and tries them first, then searches. |

Local trackers start at duty 0.35, 0.50 or 0.70, in turn. Global trackers start at 0.50.
The settings of each tracker were fixed before the session, from simulation. They are in every run file.

## Words used in the file names

| Part | Meaning |
|------|---------|
| `b57`, `b90` | Static light, panel B at 57 or 90 degrees. Runs of 15 s. |
| `dyn57`, `dyn90` | Changing light at that angle. Runs of 48 s, four steps of 12 s. |
| `l100`, `l060`, `l042` | Lamp level of a reference sweep: 100, 60 and 42 % of the base setting (59 %), so about 59, 35 and 25 % lamp power. |
| `d035`, `d050`, `d070` | Start duty 0.35, 0.50 or 0.70. |
| `r1` ... `r11` | Pass number (static) or repeat (changing light). One pass runs every tracker once, in random order. |
| `before`, `after` | Reference sweep taken before or after a group of runs. |

Some run file names start with the algorithm name (`run_P_O_...`, `run_Scan_Track_...`). The `label` field
inside the file is the same for all of them.

## Files

| File | Count | Content |
|------|-------|---------|
| `curve_*.json` | 36 | One reference sweep: the I-V curve of the two panels at that moment. |
| `run_*.json` | 196 | One closed-loop run: 154 static and 42 with changing light. |
| `metrics.csv` | 196 rows | One row per run, with the computed numbers. |
| `stats.csv` | 369 rows | Summary and statistical tests of the static runs. |
| `results.json` | 1 | The results as the web page shows them (`scenarios`, `how_to_read`). |
| `session.json` | 1 | Checklist, the run plan, the random seed, and notes about the session. |

### Curve files

- `points`: 40 pairs `{v, i}`: panel voltage [V] and current [A].
- `panels`: tilt of panel A and B [degrees]. `measurement`: the kind of sweep.
- `label`, `title`: what the sweep is for. `source`: `hardware`.
- The best power of a sweep is the largest `v * i`.

### Run files

- `samples`: one entry per control step, about every 105 ms:
  `t` [s from the start], `v` [V], `i` [A], `d` (duty cycle). Power is `v * i`.
- `algorithm`, `settings`: name, parameters, start duty, ADC range, load and control period.
- `curve_ref`: the reference sweep taken before the run.
- `aborted`, `bad_frames`, `settle_failures`, `suspect_readings`: quality flags of the link and the sensor.
- `step_period_mean_ms`, `step_period_max_ms`: the real time between steps.

### `metrics.csv`

| Column | Meaning |
|--------|---------|
| `block`, `b_angle`, `pass_no`, `initial_duty` | Where the run belongs. |
| `status` | `ok`, or `dynamic run, see the report`. Changing-light rows have no numbers here. |
| `p_ref_w` | Best power available at the time of the run [W], interpolated between the two sweeps. |
| `p_before_w`, `p_after_w`, `reference_drift_pct` | The two sweeps, and how much the light changed between them. |
| `eta_ss_pct` | **Power kept** (primary): mean power of the last 30 % of the run, against `p_ref_w`. |
| `eta_run_pct` | **Energy harvested**: energy of the whole run against a perfect tracker. |
| `settling_s` | **Time to 95 %**: first time the power stays at 95 % of `p_ref_w` for 2 s; dips under 0.25 s are ignored. Empty: never. |
| `startup_loss_j` | Energy lost against `p_ref_w` until `settling_s` [J]. The whole run if it never settled. |
| `ripple_w`, `ripple_v` | Peak-to-peak power [W] and voltage [V] in the last 30 % of the run. |
| `global_peak_hit` | `yes` if the mean of the last 30 % is within 5 % of `p_ref_w`. |
| `above_reference` | `yes` if `eta_ss_pct` is over 100. The light rose after the sweep. |
| `n_samples` | Number of control steps. |

### `stats.csv`

Static runs only, one set for each angle. `test` says what the row is:

| `test` | Meaning |
|--------|---------|
| `summary` | Median, quartiles, minimum and maximum of one tracker. |
| `friedman` | Are the seven trackers different at all, for this metric? |
| `wilcoxon` | Paired test of two trackers, pass by pass. Use `p_holm` (corrected for 21 pairs), not `p_value`. |
| `equivalence` | Are two trackers within 1 point (`margin`) of each other? Only `eta_ss_pct` at 90 degrees. |

- `estimate_a_minus_b`, `ci_low`, `ci_high`: the difference `treatment_a` minus `treatment_b`, with its interval.
- `n`: number of passes used. `role`: `primary` for `eta_ss_pct`, `secondary` for the others.
- A significant difference has `p_holm` below 0.05.

### `session.json`

- `plan.items`: every sweep and run in order, with algorithm, start duty, lamp setting and seed.
- `results`: which curve or run file belongs to each item.
- `open_questions`: what was unexpected in the session. Read it before you use the data.
- `steps`: the written checklist. Its `todo` marks were not filled in.

## Load the data

```python
from pathlib import Path

from mpp_sdk.curves import load as load_curve
from mpp_sdk.runs import load as load_run

folder = Path("data/bench/two_panels_50R_20261226_comparison")
curve = load_curve(next(folder.glob("curve_*b57_before.json")))
run = load_run(next(folder.glob("run_*aee_b57_r1.json")))
power = [s.voltage * s.current for s in run.samples]
```

## Before you draw conclusions

- Compare trackers inside one block only. Static and changing-light runs have different lengths.
- The lamp is not calibrated, so the watts are not comparable with sunlight or with another lab.
- The dim steps of changing light are limited by the duty floor of 0.10. See the known limits in the README.
- Changing light has 3 runs per tracker. It shows a tendency, it does not prove a difference.
