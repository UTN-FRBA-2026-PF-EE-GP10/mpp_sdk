# Automated session

Status (2026-12-26): the runner has run sessions on the real board and lamp. The `comparison-57` preset
(now `comparison-two-peaks-first`) ran with all seven trackers
(data in `data/bench/two_panels_50R_20261226_comparison`). Not all
[dimmer bench tests](dimmer_bench.md) were run.

## What the runner does

- It runs the plan of a session (see `measurement_protocol.md`) by itself.
- One background thread. One automatic session at a time.
- It starts sweeps and runs through the same route handlers as the manual
  buttons, so all the usual checks apply.
- It saves each sweep as a curve and links each run to its reference curve
  (`curve_ref`).
- A saved curve holds the panels and their tilt: panel A at 90, panel B at the block angle. It is `baseline`
  only when B is at 90, else `tilted`. The optional `distance_cm` (lamp to panel, up to 1000) is stored too.
- The web UI lights the lamp for any preset by default, only around each measurement. A preset without a
  dynamic scenario defaults to alpha 130 degrees and can run without it. A dynamic preset defaults to 39
  percent. The angle campaign preset defaults to 59 percent.
- It sends the lamp angle to the dimmer. The operator never does this.
- The operator only does the `operator` items (change the B panel angle),
  then presses Continue.

## Angle campaign

Preset `two-panel-angles-passes` runs the static campaign in one session.

- One block for each panel B angle: 1 to 6 different whole numbers from 0 to 90.
- The Measure page starts with the mount positions of the rig (`GET` and `PUT /api/positions`, stored in
  `data/positions/`, or in `MPP_SDK_POSITIONS_DIR`). With more than 6 positions, and for an API request with
  no `b_angles`, the angles are 90, 75 and 57.
- The session record keeps the position names it started with. The angle stays the data key.
- Positions are per rig and editable. Describe a condition with its measured I-V curve (current ratio,
  number of peaks), not with the angle.
  Type the measured angle, for example 88 or 47.
- Angle 90 is scenario S1 (single peak). Every other angle is S2, also a measured 88. All runs take 40 s.
- Passes: default 10, from 1 to 20. Use 1 pass for a rehearsal.
- Each pass runs P&O, InCond, Fuzzy, Scan&Track and PSO once, in random order, from start duty 0.5.
- One sweep before the first pass and one after each pass.
- The bench server uses tuned settings for each tracker (`BENCH_TUNING["params"]` in
  `harness/common.py`). `scripts/tune_trackers.py` chose them on simulated runs of measured curves:
  240 settings for each tracker, most energy, and 96 % or more of the maximum on single-peak curves.
  The comparison session ran with these values: see `data/bench/two_panels_50R_20261226_comparison`.
- Each block starts with a step that asks for its angle.
- The lamp is required, at 59 percent: about 1000 W, the board rating (estimate, not measured).
  The value is fixed for the whole plan. You can type up to the server cap.
- Warning: above 59 percent the lamp takes more than the 1000 W board rating. The cap (about 1470 W and
  6.8 A) is also above the 6.3 A fuse. The thermal soak was not run. See `hardware/dimmer/README.md`.
- Planned time for 3 angles and 10 passes: about 2.6 h, of which 0.3 h is lamp cooling. Not measured.

## Comparison session

Preset `comparison` measures all seven trackers in one session: P&O, Adaptive P&O, InCond, Fuzzy,
Scan&Track, PSO and AEE. Use `comparison-two-peaks-first` when panel B is at 57 degrees. Both have the same runs.

Run `rehearsal` (or `rehearsal-two-peaks`) first. It has one static run and one changing lamp run of each
tracker at one angle, about 15 minutes. Start the comparison only if it ends with no failed run.
Its data is a check only.

- Static light at 90 and at 57 degrees: 11 passes, 15 s runs. Ten passes are the minimum for a
  corrected pair test with seven trackers to give p below 0.05. The eleventh is a spare for one
  failed run.
- The report calls two trackers equivalent when their steady-state efficiency differs by less than
  1.0 percentage point. This margin was fixed before the first campaign data.
- Changing lamp at 90 and at 57 degrees: plateaus of 1.0, 0.6, 0.42 and 1.0 of the lamp power,
  12 s each, 3 runs for each tracker.
- The local trackers start at duty 0.35, 0.5 and 0.7, rotating by pass. The others start at 0.5.
- 196 runs. Planner estimate: 2.0 h of measurement, 2.1 h with lamp cooling. Not measured.
- The operator tilts panel B once.
- A stopped session can be resumed.

## Recall test

This test shows if a tracker profits from its memory when a light level comes back.

- The test is designed for repeating light. It favours trackers that remember old peaks.
- Changing lamp at 57 degrees: 5 plateaus of 5 s, 1.0 and 0.6 of the lamp power in turn (25 s).
- Five arms: AEE, AEE no memory (the same settings with `memory_size=0`), PSO, Scan&Track and P&O.
- 7 rounds, one run of each arm in each round, in random order. Start duty 0.5. A session that stops
  early stays balanced.
- The duty floor is 0.05, the same for all arms. In dim light the best peak needs about 0.06 to 0.08.
  All other runs keep 0.10. No tracker parameter changes.
- The floor is in the plan (`min_duty`) and in each run record (`algorithm_params`).
- Analysis plan: the primary pair is AEE against AEE no memory, tested alone. The pairs of AEE against
  PSO, Scan&Track and P&O are secondary, with the Holm correction.
- A failed or left out run drops its whole round from every pair. A round counts only if every planned
  arm has a valid run in it.
- The report shows the test as its own block. Do not compare or pool it with the other blocks.
- The report gives the recovery time of each tracker twice for the 60 % level: first visit and return
  visits. A shorter time on return shows memory. The first visit to full light is the start of the run,
  so full light is not compared.
- The report starts with AEE against each arm: energy over the run, paired by round, exact Wilcoxon.
- Recovery rule as in the other blocks: at or above 95 % of the best power for 2 s within the plateau.
  A recovery slower than about 3 s shows as "never". The lamp takes about 1 s to change, which is part of
  the time.
- Each run record keeps the time of every lamp command (`lamp_commands`), on the clock of its samples.
  The report uses these times. Older records use a fixed shift of 1 s.

Choose a preset (or `scripts/bench.py campaign start --protocol <id>`):

| Preset | Content | Runs, sweeps | Planner estimate with cooling |
| --- | --- | --- | --- |
| `comparison-two-peaks-first` | comparison only | 196, 36 | 2.1 h |
| `recall` | recall test only | 35, 4 | 23 min |
| `comparison-recall-two-peaks-first` | both, panel B at 57 degrees now | 231, 40 | 2.5 h |
| `comparison-recall` | both, panel B at 90 degrees now | 231, 40 | 2.5 h |

- With both, the recall block runs while panel B is at 57 degrees, so you tilt it only once.
- The longest lamp-on time is one recall run: 25 s plus 3 s warm-up. The limits are 110 s and 120 s.
- The estimates are not measured.

## Control and replication

Start these from the command line (`scripts/bench.py campaign start --protocol <id>`).

| Preset | Content | Runs, sweeps | Planner estimate with cooling |
| --- | --- | --- | --- |
| `recall-new-levels` | light that does not come back | 28, 10 | 23 min |
| `replication` | static, by passes, panel B at 57 degrees | 32, 9 | 18 min |
| `aee-v2` | `AEE v2` against `AEE`, static and recall, panel B at 57 degrees | 36, 16 | 25 min |

- `recall-new-levels` is the control of the recall test: 1.0, 0.6, 0.8, 0.5 and 0.7 of the lamp power,
  5 s each. Arms: AEE, AEE no memory, PSO and Scan&Track, 7 rounds, duty floor 0.05. Every level has
  a sweep before and after.
- `replication`: AEE, PSO, Scan&Track and P&O, 15 s runs, 8 passes, duty floor 0.10. P&O takes
  its start duty from 0.12, 0.35, 0.50 and 0.70 in turn.

## One-hour session

Preset `one-hour` measures the static and the dynamic case in one session. Start it from its card in
**Measure**, or with `scripts/bench.py campaign start --protocol one-hour`. Angles and passes are fixed.

- Use `one-hour` when panel B is at 90 degrees, and `one-hour-two-peaks-first` when it is at 57 degrees.
- Both presets have the same runs. `one-hour-two-peaks-first` does the 57 degree block first.

| Block | Runs | Sweeps | Lamp on (min) | Cooling (min) | Total (min) |
| --- | --- | --- | --- | --- | --- |
| Panel B at 90 degrees, 3 passes, 15 s runs | 15 | 4 | 6.4 | 3.4 | 12.0 |
| Dynamic lamp at 90 degrees, 4 plateaus of 12 s, 2 runs each | 10 | 6 | 11.3 | 8.7 | 21.9 |
| Panel B at 57 degrees, 3 passes, 15 s runs | 15 | 4 | 6.4 | 3.4 | 12.0 |
| Session | 40 | 14 | 24.0 | 19.0 | 48.3 |

- These are planner estimates, not measurements. Each block row starts with a cold dimmer, so the
  rows add up to less than the session. An operator step counts as 1 min.
- The operator tilts panel B once. `one-hour` does 90 degrees (static, then dynamic), then 57.
  `one-hour-two-peaks-first` does 57 degrees, then 90 (static, then dynamic).
- P&O, InCond and Fuzzy start at duty 0.35, 0.5 and 0.7 in passes 1, 2 and 3. Scan&Track and PSO
  start at 0.5.
- Three passes are too few for a significant pair test. Use the result as a description. For
  statistics, use the angle campaign.
- The dynamic plateaus use 1.0, 0.6, 0.42 and 1.0 of the base lamp power. At base 0.59 the lowest
  plateau is lamp power 0.25, about 0.75 W. Below a lamp power of about 0.19 the panel curve collapses
  and the sweep aborts, so do not go lower.

## Operator alerts

The page calls you when the session waits for you, pauses, ends or fails.

- Sound: the click on Start turns it on. It repeats every 20 s while the session waits. There is a mute button.
- After a page reload, press **Click to turn sound on**.
- "Session lost": the server does not answer, or the running session is gone. Go and check the bench.
- The tab title flashes. The alerts also work when the tab is in the background.
- Desktop notifications need permission and a secure page. Browsers block them on plain `http://<host>:8000`.
  Run `ssh -L 8000:localhost:8000 <user>@<host>`, then open `http://localhost:8000`.

On another computer on the network, without a browser:

```sh
python scripts/notify_operator.py http://<host>:8000
```

- Python standard library only. It only reads the session state.
- It repeats every 20 s while the session waits or is paused. It also reports a lost session.
- It shows a notification (`notify-send` on Linux, `osascript` on macOS) with the session message.
- It always prints the message and rings the terminal bell.
- It keeps running through server restarts and network errors.

## API

| Route | What it does |
| --- | --- |
| `GET /api/auto/current` | `{session_id, state}` of the running session, both null when none runs. |
| `GET /api/protocols` | Presets: id, title, run count, estimated time, needs lamp. `estimated_s` is without a lamp unless the preset needs one; `estimated_s_with_lamp` is with it. |
| `GET /api/protocols/{id}/estimate` | `run_count`, `sweep_count`, `estimated_s` for `b_angles`, `passes`, `two_peak_angle`, `use_lamp`. |
| `POST /api/sessions/from-protocol` | Plan a session and store it. Body: `protocol_id`, `seed`, `operator`, `fields`, `lamp`, `b_angles`, `passes`, `two_peak_angle`, `title`, `distance_cm`. The server fills the panel and lamp position fields that you do not send from the last session with results. The answer has `setup_items` (the checklist to show; not stored). |
| `GET /api/sessions/{id}/setup-items` | The setup checklist of the session protocol. 404 without a protocol. |
| `GET /api/setup-checks` | `session_id` or `protocol_id`. `auto`: what the server read (status, value, source, note). `operator`: what only the operator knows. `last`: facts of the last session with results. Read-only, never blocks a start. |
| `GET /api/sessions/{id}/light-check` | Peaks, Voc, Isc and Pmax per angle and lamp level, from the reference curves of the session. |
| `GET /api/sessions/{id}/auto` | Progress: state, item index, current item, counts, `eta_s`, message. |
| `POST .../auto/start` | Start, or resume. |
| `POST .../auto/continue` | The operator did the step. |
| `POST .../auto/retry`, `.../auto/skip` | Decide on a failed item. |
| `POST .../auto/abort` | Stop. |

## States

| State | Meaning | Leaves with |
| --- | --- | --- |
| `idle` | Nothing runs. | start |
| `running` | An item runs. | done, failure, abort |
| `cooling` | The dimmer budget is too low for the next lamp item. Lamp is off. The answer has `cooling_s_left`. | running, abort |
| `waiting_operator` | An `operator` item is open. Lamp is off. | continue, abort |
| `paused` | An item failed. Lamp is off. | retry, skip, abort |
| `done` | All items are done or skipped. | start (resume) |
| `aborted` | The operator stopped it. | start (resume) |
| `failed` | An unexpected error. | start (resume) |

## Safety rules

- The lamp is switched off in a `finally` block on done, abort, failure,
  exception and server shutdown.
- The lamp is also off while the runner waits for the operator or for a decision.
- For a dynamic run, each plateau opens a window of the rest of the run plus
  5 s, never more than 110 s. The planner checks this before the session starts.
- Start is refused (409) when a manual run, sweep or lamp step is active, or
  when the lamp is on or tripped. It is refused with 503 when the plan needs
  the lamp and no dimmer is available.
- While a session runs, the manual sweep, run and dimmer-on routes answer 409.
  `/api/dimmer/off` always works.

## Lamp heat budget

- The dimmer heat counter rises 1 s per second on and falls 4 s per second off. It trips at 120 s.
- Stay in the room during a long session and be able to cut the mains (no thermal test was run).
- Before each item that uses the lamp, the runner waits with the lamp off.
- It waits until the budget covers warm-up, duration and margin.
- The state is `cooling`. The wait is part of `eta_s`.
- The ETA uses the heat model of `mpp_sdk/sessions/heat.py`, with 10 s of headroom below the trip.
- The runner never uses the trip as a pause.

## Manual lamp OFF

- If somebody switches the lamp off by hand during an item, the runner sends no new ON.
- It stops the run and pauses the session (retry, skip or abort).
- The same applies between items, also during cooling: the session pauses before the next lamp ON.

## Failure handling

- If saving the session file fails, the state becomes `failed` and the lamp is off. Start resumes. Abort also works.

- A transient failure is tried again up to 2 times, with the lamp off in between.
  - Examples: empty sweep, sweep read lost, timeout, Pico link lost.
  - Each retry is logged in the session file (`retries`).
- One automatic retry when the lamp was dark during the item, for example when
  the dimmer lost the mains lock for a moment. Only while the dimmer link is ok
  and not tripped. It is logged in `retries`.
- A sweep that does not look like an I-V curve is not saved: the current drops and comes back, there is no
  current, or Isc or Voc is far below the previous sweep at the same angle and lamp level. A run with a light
  dropout is not accepted. Both count as a dark lamp: one retry, then the session pauses.
- No automatic retry for: other lamp or dimmer problems, manual lamp OFF, dimmer trip,
  safety cutoff, abort or Stop.
- Then a failed sweep or run pauses the session. The operator chooses retry, skip
  or abort.
- A lost Pico link stops the run and switches the lamp off.
- The Pi reads a lost sweep again if the Pico still holds it.
- Impossible tail points near 0 V are removed. The curve notes say so.
- A skipped item stays skipped. One exception: when a run needs a skipped reference sweep, the
  runner measures that sweep first.
- Progress is saved in the session file (`results`) after each item.

## Resume

- Start on a session with saved results skips the items that are done or
  skipped. Failed items run again.
- A resume in the middle of an angle block asks for the panel B angle again.
- The plan and the seed do not change, so the order stays the same.
- From the command line: `scripts/bench.py campaign resume --session ID`. Without `--session` it
  only prints the newest unfinished session. It never creates a session.
- `campaign start` refuses when an unfinished session of the same protocol is less than 12 hours old.
  `--new-session` overrides.
- Before the first resumed measurement, the server sets the ADC range stored in the session
  (a restarted server is at Low). If it cannot, the resume fails. Demo mode sets nothing.

## The web page

- The page Measure in the workbench runs a whole session: Setup, Measure,
  Report (the PDF).
- Setup ends with the box "Before you start". See "Setup items" in
  `measurement_protocol.md`.
- Recorded data is in Results. The manual pages are in Tools.

## Demo mode

- With `--demo`, runs are simulated and sweeps come from the demo source.
- Tests use `create_app(..., auto_time_scale=0.02)` to shorten all times.
  The real server never uses a scale other than 1.
- The variable `MPP_DEMO_TIME_SCALE` (a number above 0 up to 1) shortens the
  waits of a demo session. Without `--demo` the server ignores it.
