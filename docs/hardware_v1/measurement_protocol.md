# Measurement protocol

A protocol is data. It says what the operator sets up and checks, and the
ordered list of automatic measurements (the plan). Code is in
`mpp_sdk/sessions/protocol.py`. It does not run anything. The runner
(`scripts/curve_tracer/auto_session.py`, see [automated session](automated_session.md))
executes the plan step by step.

## Presets

| Id | Panels | Blocks |
|----|--------|--------|
| `single-panel` | one | one block, no angle, baseline sweep, scenario S1 |
| `two-panel-static` | two in series | B at 90 degrees (S1), B at 45 degrees (S2) |
| `two-panel-dynamic` | two in series | B at 90 degrees (S3), needs a lamp |
| `two-panel-full` | two in series | S1 at 90, S3 at 90, S2 at 45 degrees; needs a lamp |
| `two-panel-static-passes` | two in series | B at 90 degrees (S1), B at 45 degrees (S2), planned by passes |
| `two-panel-pilot-passes` | two in series | B at 90 degrees, P&O only, planned by passes |
| `two-panel-angles-passes` | two in series | every panel B angle, by passes ([details](automated_session.md#angle-campaign)) |
| `one-hour` | two in series | B at 90 degrees (S1 by passes, then S3), then 57 degrees (S2 by passes); needs a lamp ([details](automated_session.md#one-hour-session)) |
| `one-hour-two-peaks-first` | two in series | the same runs as `one-hour`, with 57 degrees first |
| `rehearsal`, `rehearsal-two-peaks` | two in series | short check of the seven trackers at one angle; run it before the comparison |
| `comparison`, `comparison-two-peaks-first` | two in series | seven trackers, static and changing lamp at 90 and 57 degrees; needs a lamp ([details](automated_session.md#comparison-session)) |
| `recall` | two in series | recall test at 57 degrees: repeating light, duty floor 0.05; needs a lamp ([details](automated_session.md#recall-test)) |
| `comparison-recall`, `comparison-recall-two-peaks-first` | two in series | `comparison` plus the recall test; needs a lamp |
| `recall-new-levels` | two in series | control of the recall test: no light level comes back; needs a lamp |
| `replication` | two in series | AEE, PSO, Scan&Track and P&O by passes at 57 degrees; needs a lamp |
| `aee-v2` | two in series | `AEE v2` against the frozen `AEE` at 57 degrees; needs a lamp |

Get one with `get_protocol(id)`. List them with `list_protocols()`.
The old ids that end in `-57` still work (`PROTOCOL_ALIASES`).

## Add a preset

1. Add a `Protocol(...)` to `_PROTOCOLS` in `mpp_sdk/sessions/protocol.py`. Give it a new id.
   For runs by passes use
   `angle_blocks((57,), 8, duration_s=COMPARISON_RUN_S, local=(...), search=(...))`
   and `lamp={"power": BOARD_LAMP_POWER}`.
2. A preset with runs by passes needs an id that ends in `-passes` (`tests/test_record_naming.py`).
3. Update the preset list in `tests/test_protocol.py` (`test_registry`).
4. Try it without hardware: `uv run mpp-sdk curve-tracer-web --demo`.

## Replicating on another rig

57 degrees is the tilt of panel B on our rig. What matters is that the two panels get different
light, so the curve has two power peaks.

1. Set both panels in series. Tilt panel B and take a sweep (`scripts/bench.py sweep --lamp 0.59`).
2. Change the tilt until the sweep shows two peaks. Write down the angle.
3. Start the preset with that angle: `scripts/bench.py campaign start --protocol replication --two-peak-angle 50`.
   The server API takes the same value as `two_peak_angle`.

The angle replaces 57 in the block ids, record names, operator steps and title. It is an integer from 0 to 89.

## Scenarios

- **S1, single peak.** Local algorithms (P&O, InCond, Fuzzy) at start duty
  0.20, 0.35 and 0.50, 5 repeats each: 45 runs. Scan&Track and PSO, 5 repeats
  each: 10 runs. Total 55 runs.
- **S2, multi peak.** All five algorithms, 10 runs each: 50 runs. The local
  algorithms cycle through the three start duties, and the extra run of the
  10-run split rotates by algorithm, so each start duty gets 10 runs in total. PSO has a different seed in
  each run. The seed is stored in the plan, and the runner sends it to the server.
- **S3, dynamic lamp.** Panel B at 90 degrees (one clean peak). The lamp goes
  through a staircase during each run. All five algorithms, 3 runs each, start
  duty 0.5: 15 runs. The levels are fractions of the base lamp setting you give
  to `plan_session(lamp=...)`. Without a lamp, S3 is refused with a ValueError.
  The plan keeps both the angle (`alpha_deg`, the value the server sends to the
  dimmer over I2C) and the power fraction of each plateau.

## Planning by passes

A scenario with `passes` above 0 is planned by passes (randomized complete
blocks). The other scenarios keep one shuffle of all the runs.

```text
one shuffle:  sweep | all the runs in random order | sweep
by passes:    sweep | one run of each treatment | sweep | one of each | sweep | ...
```

- A treatment is one algorithm with one start duty. A pass has one run of each
  treatment, in random order. The order of each pass comes from the plan seed.
- A condition has one sweep before the first pass and one after each pass:
  passes + 1 sweeps. So each run is between two sweeps that are close in time.
- An `AlgoPlan` with `cycle_d0` is one treatment. Its start duty in pass p
  (from 1) is `d0[(p - 1) % len(d0)]`. It comes from the pass number only, not
  from the seed, and it is the same for all the algorithms that cycle. Without
  `cycle_d0`, each start duty of the list is one treatment in every pass.
  `repeats` must be equal to `passes`.
- A run has two references. `curve_ref` is the sweep before its pass and
  `curve_ref_after` is the sweep after it. Both are plan item ids. The runner
  uses only `curve_ref`. An analysis finds the saved curve of
  `curve_ref_after` in the `results` of the session.
- A run has `pass_no`, the pass number from 1. The sweep that closes pass k
  has `pass_no` k. The first sweep has none. A plan without passes does not
  have these two fields, and `block` is the same in both kinds of plan (`b90`,
  `b45`).
- In the names, the `r` number is the pass: `incond-b45-d035-r12` is the
  InCond run of pass 12 and `sweep-b45-after-r12` is the sweep after pass 12.

The presets (the numbers are a proposal, not a team decision yet; they are
constants in `protocol.py`):

- `two-panel-static-passes`: 12 passes at 90 degrees (S1 duration) and 12 at 45
  degrees (S2 duration). Five treatments in a pass. P&O, InCond and Fuzzy share
  one start duty in a pass, which goes through 0.20, 0.35 and 0.50, so each
  start duty has 4 passes. Scan&Track and PSO start at 0.5.
- `two-panel-pilot-passes`: 10 passes at 90 degrees with P&O only, start duty
  0.5. The plan is sweep, run, sweep, run, and so on.

A design with eight treatments in a pass (two fixed start duties for each
local algorithm, plus Scan&Track and PSO) has no preset. It is written as
`AlgoPlan(a, (0.20, 0.50), passes)` for each local algorithm.

Limits of a session by passes today:

- The PDF report groups the runs of a pass by the sweep before it, in time order
  (pass 1 first), with the pass and the angle in the title. For each angle it has
  a table of mean and standard deviation by treatment over all passes, and a
  table of the drift of the reference (P_mpp, Voc, Isc) between the sweep before
  and the sweep after each pass. The runs are still graded against the sweep
  before them.
- If a sweep is skipped, the runs of the next pass fail with a message that says
  to retry that sweep first.
- Start duty is tied to the pass number (`(pass - 1) mod 3`, the same duty for
  all cycling algorithms in a pass). So duty is aliased with the pass number
  modulo 3: a slow drift or a periodic effect can look like a start duty
  effect. If start duty is analysed as a factor later, use the pass as a block
  term. The comparison of algorithms inside a pass is not affected, because all
  algorithms see the same pass.
- If the operator skips a sweep, every run of the next pass fails with
  "reference sweep ... has no saved curve" and needs its own skip or retry.
  Retry the sweep, do not skip it.

## S3 profile

Example for a base lamp angle of 60 degrees (power 0.80):

| Plateau | Start (s) | Length (s) | Fraction | Power | Angle (deg) |
|---------|-----------|------------|----------|-------|-------------|
| 1 | 0 | 20 | 1.0 | 0.80 | 60.0 |
| 2 | 20 | 20 | 0.6 | 0.48 | 91.6 |
| 3 | 40 | 20 | 0.3 | 0.24 | 114.8 |
| 4 | 60 | 20 | 1.0 | 0.80 | 60.0 |

A plateau is 20 s because Fuzzy needed about 12 s to settle at a 100 ms control
period. A 10 s plateau is too short with that tuning. The `one-hour` preset
uses 12 s, because the bench tuning settles faster. A run lasts 4 x 20 = 80 s. The block has a
calibration sweep for each of the three levels, before and after the runs (6
sweeps). Each plateau has a `curve_ref` to the sweep of its level. Plateaus 1
and 4 share one. The PDF report builds the reference P_mpp(t) as a staircase
from these sweeps and the plateau start times (see `session_report.md`). `start_s`
is counted from the end of the warm-up (the run start).

The runner (`scripts/curve_tracer/auto_session.py`, see
`automated_session.md`) does this:

- It sends the angle of each plateau to the dimmer at its start time, through
  the lamp controller.
- It sets `max_on_s` for each plateau to the rest of the run plus the margin
  (never above 110 s).
- It switches the lamp off in a `finally` block on every exit.

Block `dyn` has its own operator item (`b90-operator`) in `two-panel-dynamic`.
In `two-panel-full` it has none, because the angle does not change.

The PDF report has a section for the dynamic runs. It uses `reacquisition_time`,
`transient_energy_loss` and `staircase_energy_efficiency` from `mpp_sdk/metrics.py`.

## Setup items

The page shows them in one box, "Before you start". Each item has a `kind`:

- `auto`: the server reads it. It is a line on the page. It never blocks the start.
- `safety`: the operator confirms it. This is the only tick that blocks the start.
- `fact`: optional metadata in the session record. The panels and the lamp position
  start with the values of the last session that has results.
- `remind`: a line to read. No sensor can check it.

| Item | Expected (single / two panels) | Kind | Source |
|------|-------------------------------|------|--------|
| Clean the panels | isopropyl alcohol and a little tap water, then dry | `fact` | `panels_cleaned` |
| Panel placement | no angle / A at 90 degrees, B set per block | `fact` | panel models, `lamp_position`, distance |
| Wiring | polarity checked / two panels in series | `remind` | none |
| Bypass diodes | two panels only: one on each panel | `remind` | none |
| Load resistor | 10 Ohm, 10 W / 50 Ohm, 10 W or more | `remind` | none |
| ADC range | Low (27.3 V) / Mid (51.5 V) | `auto` | range set in the software, not the jumpers |
| Probe and board | powered and linked | `auto` | board link |
| Dimmer safety | read the dimmer README | `safety` | none |
| Lamp | connected, off | `auto` | dimmer status |
| Light calibration | two panels only: one power peak at 90 degrees | `auto` | reference curves |
| Light levels | two panels only: a complete curve at each lamp level | `auto` | reference curves |

At the start the server stores the ADC ranges in use in the session record.

### Light levels

The server reads Voc, Isc and Pmax from the newest reference curve of each angle and lamp
level. It shows a note when a sweep stopped early. Below a lamp power of about 0.19 the
curve collapses and the sweep aborts. On one bench day (base 0.59, 90 degrees) Pmax was
3.15 W, 1.39 W (60 %) and 0.75 W (42 %).

### Light calibration

The server counts the power peaks of the reference curve at 90 degrees. It shows an
amber note if there are two. The session does not stop. To correct the light:

1. Open Tools, Manual measure, Capture a curve. Take a sweep with the lamp and look
   at the curve on the screen.
2. Two peaks, or a step in the I-V curve, mean that one panel gets less light.
3. **Unplug the dimmer's mains plug at the wall before you touch the lamp.**
4. Move or aim the lamp. Take your hands off it, then plug the dimmer in again.
5. Sweep again. If the step gets smaller, continue in that direction. If it gets
   larger, go back. Repeat from step 3.
6. Stop when there is one peak. Mark the place of the lamp on the floor and
   write down the distance.

As a guide from one bench day (Solartec and Luxen): the lower current step was
about 11 to 16 % below the upper one with one peak, and 17 % or more with two.
If the lamp position does not change the step, swap the panels to see if one
panel is weaker.

Full scale values: Low 27.3 V, Mid 51.5 V, Full 75.6 V. One panel gives about
23.5 V open circuit, so Low is enough. Two panels in series give 34 to 45 V
by label, depending on the pair, so they need Mid. See `calibration.md` and
`panel_wiring.md` (wiring and diodes). Values for the load and range
come from the session templates `single-panel-characterization.json` and
`full-setup-characterization.json`. The automatic session creates its record
from one of these two templates. Their curve and run steps only say that the
automatic session takes them.

## Plan

`plan_session(protocol, seed=..., b_angles=None, lamp=None)` returns a `Plan`.
The plan is a tuple of items of three kinds:

- `sweep`: a reference curve.
- `run`: one algorithm run.
- `operator`: a pause. The operator moves a panel and presses Continue.

Each block is: operator pause (when there is an angle), sweep before, the runs,
sweep after (a scenario by passes has more sweeps, see Planning by passes). The
sweeps show the drift. The run order in a block is random but comes from the
seed, so the same seed gives the same plan. Every run has a `curve_ref`, the id
of the plan sweep item before it (not a saved curve id: the runner maps it to
the curve it saved), and a unique label such as `po-b45-d035-r2`. The plan is
JSON (`to_dict`, `from_dict`) and a `SessionRecord` can keep it in the optional
fields `protocol_id` and `plan`.

## Names of the saved records

The automatic session names every curve and run it saves from the session
and the plan. Nobody types a name.

- Label: the session prefix, then the item name. The prefix is the start date,
  the start time (both UTC) and the panel setup (`1p` or `2p`), made by
  `session_prefix` in `mpp_sdk/sessions/naming.py`. Example:
  `20261129-1423-2p-po-b45-d035-r2`.
- The file name (the id) is the label. Records made by hand keep the old id,
  which starts with the capture stamp.
- If the same item is saved twice (retry, or skip then run again), the second
  file gets `-2` after the name. The label stays the same. Nothing is lost.
- A curve saved by hand in **Tools**, **Manual measure**, is named `manual-YYYYMMDD-HHMM`
  (local time) unless the operator types another name.
- All records of one session share the prefix, so they sort together in any
  list and in the folders. The label is at most 40 characters and uses only
  lower case letters, digits, `-` and `_`.
- Title: the optional `title` field of `CurveRecord` and `RunRecord`. It is
  plain words for the lists. Example: `Perturb & Observe, panel B at 45
  degrees, start duty 0.35, run 2 of 10, lamp 50 %`. Old records have no
  title and the lists then show the label.

`Plan.lamp_problems()` lists the items where the lamp would stay on longer
than the limit of the server (110 s with 5 s margin). For a dynamic run it also
checks the window that each plateau opens (the rest of the run plus the margin).

## Control period and duration

The control period is 100 ms. Fuzzy needed 119 steps to settle in the old
data. A 30 s run (S1) gives about 300 steps and a 40 s run (S2) gives about 400
steps. S2 is longer because the global algorithms scan first. The `one-hour`
preset uses 15 s runs (150 steps) with the bench tuning.

## Time of the presets

| Preset | Runs | Sweeps | Operator pauses | Time |
|--------|------|--------|-----------------|------|
| `single-panel` | 55 | 2 | 0 | about 0.55 h |
| `two-panel-static` | 105 | 4 | 2 | about 1.2 h |
| `two-panel-dynamic` | 15 | 6 | 1 | about 0.5 h (with lamp warm-up and cooling) |
| `two-panel-full` | 120 | 10 | 2 | about 1.9 h (with lamp warm-up and cooling) |
| `two-panel-static-passes` | 120 | 26 (13 for each angle) | 2 | about 1.5 h (about 1.9 h with a lamp at 60 degrees) |
| `one-hour`, `one-hour-two-peaks-first` | 40 | 14 | 2 | about 0.5 h (with lamp warm-up and cooling) |
| `rehearsal`, `rehearsal-two-peaks` | 14 | 8 | 1 | about 15 min (with lamp warm-up and cooling) |
| `comparison`, `comparison-two-peaks-first` | 196 | 36 | 2 | about 2.1 h (with lamp warm-up and cooling) |
| `recall` | 35 | 4 | 1 | about 23 min (with lamp warm-up and cooling) |
| `comparison-recall`, `comparison-recall-two-peaks-first` | 231 | 40 | 2 | about 2.5 h (with lamp warm-up and cooling) |
| `recall-new-levels` | 28 | 10 | 1 | about 23 min (with lamp warm-up and cooling) |
| `replication` | 32 | 9 | 1 | about 18 min (with lamp warm-up and cooling) |
| `aee-v2` | 36 | 16 | 1 | about 25 min (with lamp warm-up and cooling) |
| `two-panel-pilot-passes` | 10 | 11 | 1 | about 0.18 h (about 0.23 h with a lamp at 60 degrees) |

The sweep time (20 s) and the pause time (60 s) are planning estimates, not
measurements. A lamp warm-up (3 s by default) adds to each step.

The table shows each preset without a lamp, unless the preset needs one. A started
session uses its real plan: with the lamp and with cooling, so it takes longer.

Lamp items also wait for the dimmer to cool (heat counter: 1 s per second
on, minus 4 s per second off, limit 120 s). The estimate adds this wait with a
simple model in `mpp_sdk/sessions/heat.py`. The same model gives the ETA of
the runner. Presets without lamp have no cooling.

Run `uv run python examples/protocol_plan.py [preset-id]` to print a plan.
