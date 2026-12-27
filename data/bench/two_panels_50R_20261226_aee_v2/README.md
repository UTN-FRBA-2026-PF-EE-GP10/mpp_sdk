<!-- written by mpp-sdk session-export -->
<!-- markdownlint-disable MD013 -->

Read [GUIDE.md](GUIDE.md) first.

# Two panels in series, AEE v2 against AEE, panel B at 57 degrees

16 curve-tracer sweeps, 36 closed-loop runs and the session checklist, from the session of 2026-12-27. Exported by `mpp-sdk session-export`.

## Setup

- Panel A: Luxen LN-10P, 10 W
- Panel B: Solartec SOL10-36-M, 10 W
- Load: 50 Ohm
- ADC range: Mid
- Template `full-setup-characterization` v8, 52 of 52 measurements done (sweeps and runs).

## Results

### Panel B at Full tilt (about 57 degrees)

All methods reach 95 % of the best power in about the same time (1.1 s). AEE keeps the most power afterwards (100.3 % of the best; AEE v2: 97.8 %).

| Algorithm | Time to 95 % [s] | Power kept [% of best] | Energy harvested [% of a perfect tracker] | Runs counted | Runs left out |
|---|---|---|---|---|---|
| AEE | 1.1 (1.1 - 1.1) | 100.3 (98.3 - 101.1) | 96.5 (95.3 - 97.6) | 11 | 0 |
| AEE v2 | 1.1 (1.1 - 6.0) | 97.8 (96.8 - 99.1) | 94.3 (93.5 - 95.6) | 11 | 0 |

- The light changed by up to 2.1 % between the two curves around a group of runs. Do not trust smaller differences between single runs.

### Recall test, panel B at Full tilt (about 57 degrees): lamp at 59 % and 35 % in turn, 5 s each

AEE v2 minus AEE: median -1.0 points of energy over 7 paired rounds, exact Wilcoxon p = 0.812 (main test). With a light that repeats, the median energy was 81.7 to 84.4 % of a perfect tracker. The medians alone do not compare the methods. Return visits to 35 % that got back to 95 %: AEE 2 of 7, AEE v2 1 of 7. These counts depend on the assumed lamp timing.

| Algorithm | Energy harvested [% of a perfect tracker] | Back at 95 % after light 35 %, first visit [s] | Back at 95 % after light 35 %, return visits [s] | Runs counted | Runs left out |
|---|---|---|---|---|---|
| AEE | 84.4 (77.4 - 86.0) | never in most runs (best 1.5), back in 1 of 7 | never in most runs (best 2.3), back in 2 of 7 | 7 | 0 |
| AEE v2 | 81.7 (75.6 - 86.7) | never in most runs (best 1.3), back in 1 of 7 | never in most runs (best 1.4), back in 1 of 7 | 7 | 0 |

- Recall test: the light repeats on purpose, which favours trackers that remember. The duty floor is 0.05. Do not compare these numbers with the other blocks. Each light lasts 5 s, so a recovery slower than about 3 s shows as never. Only the lower light is compared: first visit is the first time a run sees it, return visits pool all later times.

How to read the numbers:

- 100 % is the best power the panels could give: the best point of the reference curve. The curve is measured before and after each group of runs, and the value is taken between the two at the planned time of the run. For changing light it is the mean of the two.
- More than 100 % does not mean a better method. The light was a little brighter in the run than when the curve was measured.
- Time to 95 %: from the start until the power stays at 95 % of the best power, or more, for 2 s. Dips shorter than 0.25 s are ignored. A scan that only passes over the peak does not count. A run that stays on a lower peak has no time, even if that peak gives 95 % or more.
- Power kept: the mean of the last 30 % of the run (4.5 s of a 15 s run).
- Energy harvested: the energy of the whole run, start included, against a perfect tracker. A longer run hides a slow start, so compare only runs of the same length.
- When the light changes, the time to be back at 95 % includes the time that the lamp itself needs to change. That part is the same for all methods.
- Each number is the median of the counted runs, with the lowest and the highest run.
- Methods are too close to tell apart if their medians differ by less than 1 point (power, energy) or 1 s (time). They also tie if the best run of one method reaches the median of the leader and the medians differ by less than 5 points or 5 s. This second rule does not apply to a method with runs from different start duties. A method whose median is as good as the weakest median of a tie is part of the tie.
- A run is left out if it was stopped early, had no light, or had a dropout: for 0.3 s or longer the panels gave less than half of the current that the curve has at that voltage. No algorithm can cause that.

## Files

| File | Content |
|------|---------|
| `session.json` | The session checklist, with the curves and runs linked. |
| `results.json` | The results of the web page, without the chart traces. |
| `metrics.csv` | The metrics of each run, one row for each run. |
| `stats.csv` | Paired statistics of the static runs; empty without them. |
| `curve_20261227_0005_2p_sweep_b57_before.json` | 20261227-0005-2p-sweep-b57-before. 40 points, best 1.74 W. |
| `curve_20261227_0005_2p_sweep_b57_after_r1.json` | 20261227-0005-2p-sweep-b57-after-r1. 40 points, best 1.76 W. |
| `curve_20261227_0005_2p_sweep_b57_after_r2.json` | 20261227-0005-2p-sweep-b57-after-r2. 40 points, best 1.78 W. |
| `curve_20261227_0005_2p_sweep_b57_after_r3.json` | 20261227-0005-2p-sweep-b57-after-r3. 40 points, best 1.78 W. |
| `curve_20261227_0005_2p_sweep_b57_after_r4.json` | 20261227-0005-2p-sweep-b57-after-r4. 40 points, best 1.77 W. |
| `curve_20261227_0005_2p_sweep_b57_after_r5.json` | 20261227-0005-2p-sweep-b57-after-r5. 40 points, best 1.73 W. |
| `curve_20261227_0005_2p_sweep_b57_after_r6.json` | 20261227-0005-2p-sweep-b57-after-r6. 40 points, best 1.74 W. |
| `curve_20261227_0005_2p_sweep_b57_after_r7.json` | 20261227-0005-2p-sweep-b57-after-r7. 40 points, best 1.74 W. |
| `curve_20261227_0005_2p_sweep_b57_after_r8.json` | 20261227-0005-2p-sweep-b57-after-r8. 40 points, best 1.73 W. |
| `curve_20261227_0005_2p_sweep_b57_after_r9.json` | 20261227-0005-2p-sweep-b57-after-r9. 40 points, best 1.73 W. |
| `curve_20261227_0005_2p_sweep_b57_after_r10.json` | 20261227-0005-2p-sweep-b57-after-r10. 40 points, best 1.75 W. |
| `curve_20261227_0005_2p_sweep_b57_after_r11.json` | 20261227-0005-2p-sweep-b57-after-r11. 40 points, best 1.73 W. |
| `curve_20261227_0005_2p_sweep_rec57_before_l100.json` | 20261227-0005-2p-sweep-rec57-before-l100. 40 points, best 1.74 W. |
| `curve_20261227_0005_2p_sweep_rec57_before_l060.json` | 20261227-0005-2p-sweep-rec57-before-l060. 40 points, best 0.78 W. |
| `curve_20261227_0005_2p_sweep_rec57_after_l100.json` | 20261227-0005-2p-sweep-rec57-after-l100. 40 points, best 1.78 W. |
| `curve_20261227_0005_2p_sweep_rec57_after_l060.json` | 20261227-0005-2p-sweep-rec57-after-l060. 40 points, best 0.82 W. |
| `run_20261227_0005_2p_aee_b57_r1.json` | 20261227-0005-2p-aee-b57-r1 (AEE). 141 steps, held 1.75 W, reference `curve_20261227_0005_2p_sweep_b57_before`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_b57_r1.json` | 20261227-0005-2p-aeev2-b57-r1 (AEE v2). 140 steps, held 1.74 W, reference `curve_20261227_0005_2p_sweep_b57_before`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_b57_r2.json` | 20261227-0005-2p-aeev2-b57-r2 (AEE v2). 127 steps, held 1.75 W, reference `curve_20261227_0005_2p_sweep_b57_after_r1`. |
| `run_20261227_0005_2p_aee_b57_r2.json` | 20261227-0005-2p-aee-b57-r2 (AEE). 141 steps, held 1.79 W, reference `curve_20261227_0005_2p_sweep_b57_after_r1`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_b57_r3.json` | 20261227-0005-2p-aeev2-b57-r3 (AEE v2). 137 steps, held 1.74 W, reference `curve_20261227_0005_2p_sweep_b57_after_r2`. |
| `run_20261227_0005_2p_aee_b57_r3.json` | 20261227-0005-2p-aee-b57-r3 (AEE). 142 steps, held 1.80 W, reference `curve_20261227_0005_2p_sweep_b57_after_r2`. |
| `run_20261227_0005_2p_aee_b57_r4.json` | 20261227-0005-2p-aee-b57-r4 (AEE). 141 steps, held 1.79 W, reference `curve_20261227_0005_2p_sweep_b57_after_r3`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_b57_r4.json` | 20261227-0005-2p-aeev2-b57-r4 (AEE v2). 141 steps, held 1.73 W, reference `curve_20261227_0005_2p_sweep_b57_after_r3`. |
| `run_20261227_0005_2p_aee_b57_r5.json` | 20261227-0005-2p-aee-b57-r5 (AEE). 143 steps, held 1.77 W, reference `curve_20261227_0005_2p_sweep_b57_after_r4`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_b57_r5.json` | 20261227-0005-2p-aeev2-b57-r5 (AEE v2). 143 steps, held 1.72 W, reference `curve_20261227_0005_2p_sweep_b57_after_r4`. |
| `run_20261227_0005_2p_aee_b57_r6.json` | 20261227-0005-2p-aee-b57-r6 (AEE). 141 steps, held 1.75 W, reference `curve_20261227_0005_2p_sweep_b57_after_r5`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_b57_r6.json` | 20261227-0005-2p-aeev2-b57-r6 (AEE v2). 140 steps, held 1.70 W, reference `curve_20261227_0005_2p_sweep_b57_after_r5`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_b57_r7.json` | 20261227-0005-2p-aeev2-b57-r7 (AEE v2). 143 steps, held 1.69 W, reference `curve_20261227_0005_2p_sweep_b57_after_r6`. |
| `run_20261227_0005_2p_aee_b57_r7.json` | 20261227-0005-2p-aee-b57-r7 (AEE). 139 steps, held 1.71 W, reference `curve_20261227_0005_2p_sweep_b57_after_r6`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_b57_r8.json` | 20261227-0005-2p-aeev2-b57-r8 (AEE v2). 131 steps, held 1.69 W, reference `curve_20261227_0005_2p_sweep_b57_after_r7`. |
| `run_20261227_0005_2p_aee_b57_r8.json` | 20261227-0005-2p-aee-b57-r8 (AEE). 142 steps, held 1.72 W, reference `curve_20261227_0005_2p_sweep_b57_after_r7`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_b57_r9.json` | 20261227-0005-2p-aeev2-b57-r9 (AEE v2). 143 steps, held 1.70 W, reference `curve_20261227_0005_2p_sweep_b57_after_r8`. |
| `run_20261227_0005_2p_aee_b57_r9.json` | 20261227-0005-2p-aee-b57-r9 (AEE). 142 steps, held 1.73 W, reference `curve_20261227_0005_2p_sweep_b57_after_r8`. |
| `run_20261227_0005_2p_aee_b57_r10.json` | 20261227-0005-2p-aee-b57-r10 (AEE). 141 steps, held 1.73 W, reference `curve_20261227_0005_2p_sweep_b57_after_r9`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_b57_r10.json` | 20261227-0005-2p-aeev2-b57-r10 (AEE v2). 143 steps, held 1.69 W, reference `curve_20261227_0005_2p_sweep_b57_after_r9`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_b57_r11.json` | 20261227-0005-2p-aeev2-b57-r11 (AEE v2). 143 steps, held 1.69 W, reference `curve_20261227_0005_2p_sweep_b57_after_r10`. |
| `run_20261227_0005_2p_aee_b57_r11.json` | 20261227-0005-2p-aee-b57-r11 (AEE). 142 steps, held 1.72 W, reference `curve_20261227_0005_2p_sweep_b57_after_r10`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_rec57_r1.json` | 20261227-0005-2p-aeev2-rec57-r1 (AEE v2). 237 steps, held 0.99 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_20261227_0005_2p_aee_rec57_r1.json` | 20261227-0005-2p-aee-rec57-r1 (AEE). 228 steps, held 1.30 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_rec57_r2.json` | 20261227-0005-2p-aeev2-rec57-r2 (AEE v2). 236 steps, held 1.23 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_20261227_0005_2p_aee_rec57_r2.json` | 20261227-0005-2p-aee-rec57-r2 (AEE). 225 steps, held 1.23 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_rec57_r3.json` | 20261227-0005-2p-aeev2-rec57-r3 (AEE v2). 236 steps, held 1.38 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_20261227_0005_2p_aee_rec57_r3.json` | 20261227-0005-2p-aee-rec57-r3 (AEE). 238 steps, held 1.33 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_20261227_0005_2p_aee_rec57_r4.json` | 20261227-0005-2p-aee-rec57-r4 (AEE). 237 steps, held 0.99 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_rec57_r4.json` | 20261227-0005-2p-aeev2-rec57-r4 (AEE v2). 236 steps, held 1.46 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_20261227_0005_2p_aee_rec57_r5.json` | 20261227-0005-2p-aee-rec57-r5 (AEE). 237 steps, held 1.00 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_rec57_r5.json` | 20261227-0005-2p-aeev2-rec57-r5 (AEE v2). 236 steps, held 1.44 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_rec57_r6.json` | 20261227-0005-2p-aeev2-rec57-r6 (AEE v2). 239 steps, held 1.02 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_20261227_0005_2p_aee_rec57_r6.json` | 20261227-0005-2p-aee-rec57-r6 (AEE). 232 steps, held 1.32 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_AEE_v2_20261227_0005_2p_aeev2_rec57_r7.json` | 20261227-0005-2p-aeev2-rec57-r7 (AEE v2). 234 steps, held 1.19 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |
| `run_20261227_0005_2p_aee_rec57_r7.json` | 20261227-0005-2p-aee-rec57-r7 (AEE). 233 steps, held 1.23 W, reference `curve_20261227_0005_2p_sweep_rec57_before_l100`. |

Each file uses the record format in `mpp_sdk/curves/record.py`,
`mpp_sdk/runs/record.py` and `mpp_sdk/sessions/record.py`.

## What was removed

- Time stamps are cut to the date. Labels and ids are rewritten as file names.
- Session ids are null, and the session id is `session`.
- The `source` field keeps only its kind.
- Text with an e-mail, URL, address, path, serial or position is replaced by a marker.
- The operator field is empty.
- Replaced text: 0 item(s). Check them in the files.
- Dropped unknown keys: 85 (names and values are not kept).
