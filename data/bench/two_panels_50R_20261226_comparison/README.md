<!-- written by mpp-sdk session-export -->
<!-- markdownlint-disable MD013 -->

# comparison-57

Context, file formats and column meanings: [GUIDE.md](GUIDE.md).

36 curve-tracer sweeps, 196 closed-loop runs and the session checklist, from the session of 2026-12-26. Exported by `mpp-sdk session-export`.

## Setup

- Panel A: Luxen LN-10P, 10 W
- Panel B: Solartec SOL10-36-M, 10 W
- Load: 50 Ohm
- ADC range: Mid
- Template `full-setup-characterization` v8, 232 of 232 measurements done (sweeps and runs).

## Results

### Panel B at Full tilt (about 57 degrees)

AEE, PSO and Scan&Track are the fastest to 95 % of the best power (1.1 to 2.2 s). AEE, PSO and Scan&Track keep the most power afterwards (99.4 to 100.6 % of the best; Adaptive P&O, InCond, Fuzzy and P&O: 82.3 to 83.2 %). Adaptive P&O, InCond, Fuzzy and P&O often stopped on a lower peak.

| Algorithm | Time to 95 % [s] | Power kept [% of best] | Energy harvested [% of a perfect tracker] | Runs counted | Runs left out |
|---|---|---|---|---|---|
| AEE | 1.1 (1.1 - 1.1) | 100.6 (99.5 - 102.4) | 97.0 (95.9 - 98.6) | 11 | 0 |
| PSO | 2.2 (0.8 - 2.4) | 99.4 (98.5 - 102.4) | 95.6 (94.3 - 98.3) | 11 | 0 |
| Scan&Track | 1.7 (1.5 - 1.8) | 99.6 (97.7 - 100.7) | 93.7 (92.7 - 95.3) | 11 | 0 |
| Adaptive P&O | never | 83.2 (81.8 - 85.2) | 79.6 (72.2 - 84.9) | 11 | 0 |
| InCond | never | 82.7 (81.4 - 85.4) | 78.1 (69.6 - 84.0) | 11 | 0 |
| Fuzzy | never | 82.3 (81.2 - 84.9) | 78.0 (69.9 - 84.4) | 11 | 0 |
| P&O | never | 82.5 (80.8 - 84.3) | 77.4 (69.3 - 83.3) | 11 | 0 |

- Adaptive P&O: stuck on a local peak near 15 V in 11 of 11 runs.
- InCond: stuck on a local peak near 15 V in 11 of 11 runs.
- Fuzzy: stuck on a local peak near 15 V in 11 of 11 runs.
- P&O: stuck on a local peak near 15 V in 11 of 11 runs.
- The light changed by up to 2.3 % between the two curves around a group of runs. Do not trust smaller differences between single runs.

### Panel B at Perpendicular (about 90 degrees)

AEE, PSO and Scan&Track are the fastest to 95 % of the best power (0.9 to 1.2 s; Adaptive P&O, Fuzzy, P&O and InCond: 2.4 to 2.7 s). The times of Adaptive P&O, Fuzzy, P&O and InCond depend on the start duty: 0.35 needs 1.1 to 1.4 s, 0.50 needs 2.4 to 2.7 s, 0.70 needs 3.7 to 4.3 s. AEE, PSO, Scan&Track and Adaptive P&O keep the most power afterwards (99.8 to 100.1 % of the best; Fuzzy, P&O and InCond: 98.9 to 99.1 %).

| Algorithm | Time to 95 % [s] | Power kept [% of best] | Energy harvested [% of a perfect tracker] | Runs counted | Runs left out |
|---|---|---|---|---|---|
| AEE | 0.9 (0.9 - 0.9) | 100.1 (99.5 - 100.8) | 95.9 (95.5 - 96.8) | 11 | 0 |
| PSO | 1.1 (0.7 - 2.7) | 99.8 (99.4 - 101.0) | 95.2 (92.6 - 96.9) | 11 | 0 |
| Scan&Track | 1.2 (1.2 - 1.5) | 99.8 (98.9 - 100.2) | 94.1 (93.3 - 94.6) | 11 | 0 |
| Adaptive P&O | 2.4 (1.1 - 3.7) | 100.1 (99.6 - 101.8) | 91.0 (82.4 - 98.7) | 11 | 0 |
| Fuzzy | 2.5 (1.3 - 4.2) | 99.1 (98.4 - 99.7) | 89.2 (78.6 - 96.6) | 11 | 0 |
| P&O | 2.7 (1.3 - 4.6) | 98.9 (98.3 - 99.6) | 88.9 (77.1 - 96.1) | 11 | 0 |
| InCond | 2.7 (1.3 - 4.4) | 99.0 (98.8 - 100.1) | 88.6 (77.7 - 96.6) | 11 | 0 |

### Changing light, panel B at Full tilt (about 57 degrees): lamp at 59 %, 35 %, 25 %, 59 %

When the light changes, AEE harvests the most energy (92.1 % of a perfect tracker; PSO, Scan&Track, Fuzzy, P&O, InCond and Adaptive P&O: 84.8 to 90.4 %). After the step to more light, AEE and P&O are back at 95 % first (0.9 to 1.1 s).

| Algorithm | Energy harvested [% of a perfect tracker] | Back at 95 % after light 59 %, start [s] | Back at 95 % after light 35 % [s] | Back at 95 % after light 25 % [s] | Back at 95 % after light 59 %, more light [s] | Runs counted | Runs left out |
|---|---|---|---|---|---|---|---|
| AEE | 92.1 (91.6 - 92.5) | 1.1 (1.1 - 1.2) | never, back in 0 of 3 | never, back in 0 of 3 | 1.1 (1.1 - 1.2) | 3 | 0 |
| PSO | 90.4 (89.6 - 90.7) | 1.7 (1.5 - 1.9) | never, back in 0 of 3 | never, back in 0 of 3 | 2.8 (2.1 - 3.0) | 3 | 0 |
| Scan&Track | 86.8 (86.5 - 87.9) | 1.7 (1.6 - 1.7) | never, back in 0 of 3 | never, back in 0 of 3 | 2.4 (1.9 - 3.0) | 3 | 0 |
| Fuzzy | 85.8 (82.3 - 87.3) | never, back in 0 of 3 | never, back in 0 of 3 | never, back in 0 of 3 | 3.7 (1.0 - never), back in 2 of 3 | 3 | 0 |
| P&O | 85.8 (85.2 - 86.9) | never, back in 0 of 3 | never, back in 0 of 3 | never, back in 0 of 3 | 0.9 (0.7 - 1.8) | 3 | 0 |
| InCond | 85.1 (82.1 - 86.2) | never, back in 0 of 3 | never, back in 0 of 3 | never, back in 0 of 3 | 1.9 (0.9 - never), back in 2 of 3 | 3 | 0 |
| Adaptive P&O | 84.8 (83.8 - 87.1) | never, back in 0 of 3 | never, back in 0 of 3 | never, back in 0 of 3 | 6.1 (1.6 - 8.0) | 3 | 0 |

### Changing light, panel B at Perpendicular (about 90 degrees): lamp at 59 %, 35 %, 25 %, 59 %

When the light changes, AEE harvests the most energy (92.9 % of a perfect tracker; PSO, Adaptive P&O, Fuzzy, Scan&Track, InCond and P&O: 79.0 to 91.5 %). After the step to more light, AEE, PSO, Adaptive P&O, Fuzzy and Scan&Track are back at 95 % first (1.8 to 2.7 s).

| Algorithm | Energy harvested [% of a perfect tracker] | Back at 95 % after light 59 %, start [s] | Back at 95 % after light 35 % [s] | Back at 95 % after light 25 % [s] | Back at 95 % after light 59 %, more light [s] | Runs counted | Runs left out |
|---|---|---|---|---|---|---|---|
| AEE | 92.9 (92.8 - 93.2) | 0.9 (0.9 - 0.9) | 1.6 (1.5 - 2.4) | never, back in 0 of 3 | 2.7 (2.7 - 3.6) | 3 | 0 |
| PSO | 91.5 (91.3 - 92.2) | 2.1 (1.6 - 2.2) | 2.4 (1.5 - 3.6) | never, back in 0 of 3 | 2.1 (1.9 - 2.3) | 3 | 0 |
| Adaptive P&O | 90.6 (81.9 - 90.7) | 2.4 (2.3 - 2.4) | 0.0 (0.0 - 0.0) | never, back in 0 of 3 | 2.6 (1.7 - 9.2) | 3 | 0 |
| Fuzzy | 90.1 (81.4 - 91.1) | 2.5 (2.5 - 2.6) | 1.2 (0.0 - 1.2) | never, back in 0 of 3 | 2.1 (1.6 - 8.4) | 3 | 0 |
| Scan&Track | 90.0 (89.7 - 91.6) | 1.6 (1.3 - 1.7) | 1.7 (1.6 - 2.2) | never, back in 0 of 3 | 1.8 (1.6 - 1.9) | 3 | 0 |
| InCond | 88.0 (78.3 - 88.6) | 2.7 (2.7 - 3.7) | 1.2 (1.2 - 1.4) | never, back in 0 of 3 | 3.2 (2.8 - 9.8) | 3 | 0 |
| P&O | 79.0 (74.6 - 86.9) | 2.7 (2.7 - 2.7) | 1.1 (0.0 - 1.4) | never, back in 0 of 3 | 10.5 (3.6 - never), back in 2 of 3 | 3 | 0 |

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

## Known limits of this data

- **Duty limit in the dim steps.** Every tracker was held to a duty of 0.10 to
  0.90. At 0.10 the converter looks like about 750 to 800 Ohm to the panels, so a
  peak above that is out of reach: the best peak at 57 degrees with the lamp at
  35 % and 25 %, and at 90 degrees with the lamp at 25 %. In those steps the
  percentages show the limit, not the tracker, and "never" means out of reach.
  The static runs and the steps at 59 % are not affected.
- The lamp is not calibrated in W/m2. Compare methods with each other only.
- Panel temperature was not measured.
- Panel B was moved by hand from 57 to 90 degrees after step 117 of 234. The
  session was stopped, one check sweep was taken, and the session was resumed.
- One PSO run (57 degrees, pass 4) failed because the dimmer status could not be
  read. It was repeated.
- The server ignored 14 invalid readings from the board.
- Changing light has 3 runs per method at each angle. It is a first indication.
- The light changes up to about 1 s before the time in the run record. The
  report moves the step edges 1 s earlier.

## Files

| File | Content |
|------|---------|
| `session.json` | The session checklist, with the curves and runs linked. |
| `results.json` | The results of the web page, without the chart traces. |
| `metrics.csv` | The metrics of each run, one row for each run. |
| `stats.csv` | Paired statistics of the static runs; empty without them. |
| `curve_20261226_0018_2p_sweep_b57_before.json` | 20261226-0018-2p-sweep-b57-before. 40 points, best 1.64 W. |
| `curve_20261226_0018_2p_sweep_b57_after_r1.json` | 20261226-0018-2p-sweep-b57-after-r1. 40 points, best 1.68 W. |
| `curve_20261226_0018_2p_sweep_b57_after_r2.json` | 20261226-0018-2p-sweep-b57-after-r2. 40 points, best 1.65 W. |
| `curve_20261226_0018_2p_sweep_b57_after_r3.json` | 20261226-0018-2p-sweep-b57-after-r3. 40 points, best 1.67 W. |
| `curve_20261226_0018_2p_sweep_b57_after_r4.json` | 20261226-0018-2p-sweep-b57-after-r4. 40 points, best 1.66 W. |
| `curve_20261226_0018_2p_sweep_b57_after_r5.json` | 20261226-0018-2p-sweep-b57-after-r5. 40 points, best 1.66 W. |
| `curve_20261226_0018_2p_sweep_b57_after_r6.json` | 20261226-0018-2p-sweep-b57-after-r6. 40 points, best 1.65 W. |
| `curve_20261226_0018_2p_sweep_b57_after_r7.json` | 20261226-0018-2p-sweep-b57-after-r7. 40 points, best 1.65 W. |
| `curve_20261226_0018_2p_sweep_b57_after_r8.json` | 20261226-0018-2p-sweep-b57-after-r8. 40 points, best 1.68 W. |
| `curve_20261226_0018_2p_sweep_b57_after_r9.json` | 20261226-0018-2p-sweep-b57-after-r9. 40 points, best 1.65 W. |
| `curve_20261226_0018_2p_sweep_b57_after_r10.json` | 20261226-0018-2p-sweep-b57-after-r10. 40 points, best 1.68 W. |
| `curve_20261226_0018_2p_sweep_b57_after_r11.json` | 20261226-0018-2p-sweep-b57-after-r11. 40 points, best 1.67 W. |
| `curve_20261226_0018_2p_sweep_dyn57_before_l100.json` | 20261226-0018-2p-sweep-dyn57-before-l100. 40 points, best 1.65 W. |
| `curve_20261226_0018_2p_sweep_dyn57_before_l060.json` | 20261226-0018-2p-sweep-dyn57-before-l060. 40 points, best 0.77 W. |
| `curve_20261226_0018_2p_sweep_dyn57_before_l042.json` | 20261226-0018-2p-sweep-dyn57-before-l042. 40 points, best 0.39 W. |
| `curve_20261226_0018_2p_sweep_dyn57_after_l100.json` | 20261226-0018-2p-sweep-dyn57-after-l100. 40 points, best 1.66 W. |
| `curve_20261226_0018_2p_sweep_dyn57_after_l060.json` | 20261226-0018-2p-sweep-dyn57-after-l060. 40 points, best 0.78 W. |
| `curve_20261226_0018_2p_sweep_dyn57_after_l042.json` | 20261226-0018-2p-sweep-dyn57-after-l042. 40 points, best 0.40 W. |
| `curve_20261226_0018_2p_sweep_b90_before.json` | 20261226-0018-2p-sweep-b90-before. 40 points, best 2.98 W. |
| `curve_20261226_0018_2p_sweep_b90_after_r1.json` | 20261226-0018-2p-sweep-b90-after-r1. 40 points, best 3.01 W. |
| `curve_20261226_0018_2p_sweep_b90_after_r2.json` | 20261226-0018-2p-sweep-b90-after-r2. 40 points, best 3.01 W. |
| `curve_20261226_0018_2p_sweep_b90_after_r3.json` | 20261226-0018-2p-sweep-b90-after-r3. 40 points, best 3.01 W. |
| `curve_20261226_0018_2p_sweep_b90_after_r4.json` | 20261226-0018-2p-sweep-b90-after-r4. 40 points, best 3.02 W. |
| `curve_20261226_0018_2p_sweep_b90_after_r5.json` | 20261226-0018-2p-sweep-b90-after-r5. 40 points, best 3.00 W. |
| `curve_20261226_0018_2p_sweep_b90_after_r6.json` | 20261226-0018-2p-sweep-b90-after-r6. 40 points, best 3.00 W. |
| `curve_20261226_0018_2p_sweep_b90_after_r7.json` | 20261226-0018-2p-sweep-b90-after-r7. 40 points, best 3.00 W. |
| `curve_20261226_0018_2p_sweep_b90_after_r8.json` | 20261226-0018-2p-sweep-b90-after-r8. 40 points, best 3.01 W. |
| `curve_20261226_0018_2p_sweep_b90_after_r9.json` | 20261226-0018-2p-sweep-b90-after-r9. 40 points, best 3.01 W. |
| `curve_20261226_0018_2p_sweep_b90_after_r10.json` | 20261226-0018-2p-sweep-b90-after-r10. 40 points, best 3.02 W. |
| `curve_20261226_0018_2p_sweep_b90_after_r11.json` | 20261226-0018-2p-sweep-b90-after-r11. 40 points, best 2.99 W. |
| `curve_20261226_0018_2p_sweep_dyn90_before_l100.json` | 20261226-0018-2p-sweep-dyn90-before-l100. 40 points, best 3.00 W. |
| `curve_20261226_0018_2p_sweep_dyn90_before_l060.json` | 20261226-0018-2p-sweep-dyn90-before-l060. 40 points, best 1.38 W. |
| `curve_20261226_0018_2p_sweep_dyn90_before_l042.json` | 20261226-0018-2p-sweep-dyn90-before-l042. 40 points, best 0.72 W. |
| `curve_20261226_0018_2p_sweep_dyn90_after_l100.json` | 20261226-0018-2p-sweep-dyn90-after-l100. 40 points, best 3.05 W. |
| `curve_20261226_0018_2p_sweep_dyn90_after_l060.json` | 20261226-0018-2p-sweep-dyn90-after-l060. 40 points, best 1.41 W. |
| `curve_20261226_0018_2p_sweep_dyn90_after_l042.json` | 20261226-0018-2p-sweep-dyn90-after-l042. 40 points, best 0.73 W. |
| `run_20261226_0018_2p_incond_b57_d035_r1.json` | 20261226-0018-2p-incond-b57-d035-r1 (InCond). 143 steps, held 1.40 W, reference `curve_20261226_0018_2p_sweep_b57_before`. |
| `run_20261226_0018_2p_pso_b57_r1.json` | 20261226-0018-2p-pso-b57-r1 (PSO). 143 steps, held 1.69 W, reference `curve_20261226_0018_2p_sweep_b57_before`. |
| `run_20261226_0018_2p_fuzzy_b57_d035_r1.json` | 20261226-0018-2p-fuzzy-b57-d035-r1 (Fuzzy). 143 steps, held 1.40 W, reference `curve_20261226_0018_2p_sweep_b57_before`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d035_r1.json` | 20261226-0018-2p-apo-b57-d035-r1 (Adaptive P&O). 143 steps, held 1.41 W, reference `curve_20261226_0018_2p_sweep_b57_before`. |
| `run_20261226_0018_2p_aee_b57_r1.json` | 20261226-0018-2p-aee-b57-r1 (AEE). 143 steps, held 1.70 W, reference `curve_20261226_0018_2p_sweep_b57_before`. |
| `run_P_O_20261226_0018_2p_po_b57_d035_r1.json` | 20261226-0018-2p-po-b57-d035-r1 (P&O). 143 steps, held 1.40 W, reference `curve_20261226_0018_2p_sweep_b57_before`. |
| `run_Scan_Track_20261226_0018_2p_scan_b57_r1.json` | 20261226-0018-2p-scan-b57-r1 (Scan&Track). 143 steps, held 1.69 W, reference `curve_20261226_0018_2p_sweep_b57_before`. |
| `run_Scan_Track_20261226_0018_2p_scan_b57_r2.json` | 20261226-0018-2p-scan-b57-r2 (Scan&Track). 142 steps, held 1.68 W, reference `curve_20261226_0018_2p_sweep_b57_after_r1`. |
| `run_20261226_0018_2p_incond_b57_d050_r2.json` | 20261226-0018-2p-incond-b57-d050-r2 (InCond). 139 steps, held 1.39 W, reference `curve_20261226_0018_2p_sweep_b57_after_r1`. |
| `run_20261226_0018_2p_aee_b57_r2.json` | 20261226-0018-2p-aee-b57-r2 (AEE). 143 steps, held 1.69 W, reference `curve_20261226_0018_2p_sweep_b57_after_r1`. |
| `run_20261226_0018_2p_fuzzy_b57_d050_r2.json` | 20261226-0018-2p-fuzzy-b57-d050-r2 (Fuzzy). 144 steps, held 1.39 W, reference `curve_20261226_0018_2p_sweep_b57_after_r1`. |
| `run_20261226_0018_2p_pso_b57_r2.json` | 20261226-0018-2p-pso-b57-r2 (PSO). 143 steps, held 1.66 W, reference `curve_20261226_0018_2p_sweep_b57_after_r1`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d050_r2.json` | 20261226-0018-2p-apo-b57-d050-r2 (Adaptive P&O). 143 steps, held 1.39 W, reference `curve_20261226_0018_2p_sweep_b57_after_r1`. |
| `run_P_O_20261226_0018_2p_po_b57_d050_r2.json` | 20261226-0018-2p-po-b57-d050-r2 (P&O). 144 steps, held 1.39 W, reference `curve_20261226_0018_2p_sweep_b57_after_r1`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d070_r3.json` | 20261226-0018-2p-apo-b57-d070-r3 (Adaptive P&O). 142 steps, held 1.39 W, reference `curve_20261226_0018_2p_sweep_b57_after_r2`. |
| `run_20261226_0018_2p_incond_b57_d070_r3.json` | 20261226-0018-2p-incond-b57-d070-r3 (InCond). 143 steps, held 1.38 W, reference `curve_20261226_0018_2p_sweep_b57_after_r2`. |
| `run_Scan_Track_20261226_0018_2p_scan_b57_r3.json` | 20261226-0018-2p-scan-b57-r3 (Scan&Track). 143 steps, held 1.66 W, reference `curve_20261226_0018_2p_sweep_b57_after_r2`. |
| `run_20261226_0018_2p_fuzzy_b57_d070_r3.json` | 20261226-0018-2p-fuzzy-b57-d070-r3 (Fuzzy). 143 steps, held 1.39 W, reference `curve_20261226_0018_2p_sweep_b57_after_r2`. |
| `run_P_O_20261226_0018_2p_po_b57_d070_r3.json` | 20261226-0018-2p-po-b57-d070-r3 (P&O). 143 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r2`. |
| `run_20261226_0018_2p_aee_b57_r3.json` | 20261226-0018-2p-aee-b57-r3 (AEE). 143 steps, held 1.67 W, reference `curve_20261226_0018_2p_sweep_b57_after_r2`. |
| `run_20261226_0018_2p_pso_b57_r3.json` | 20261226-0018-2p-pso-b57-r3 (PSO). 143 steps, held 1.66 W, reference `curve_20261226_0018_2p_sweep_b57_after_r2`. |
| `run_20261226_0018_2p_incond_b57_d035_r4.json` | 20261226-0018-2p-incond-b57-d035-r4 (InCond). 140 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r3`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d035_r4.json` | 20261226-0018-2p-apo-b57-d035-r4 (Adaptive P&O). 138 steps, held 1.38 W, reference `curve_20261226_0018_2p_sweep_b57_after_r3`. |
| `run_20261226_0018_2p_fuzzy_b57_d035_r4.json` | 20261226-0018-2p-fuzzy-b57-d035-r4 (Fuzzy). 143 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r3`. |
| `run_20261226_0018_2p_pso_b57_r4.json` | 20261226-0018-2p-pso-b57-r4 (PSO). 143 steps, held 1.66 W, reference `curve_20261226_0018_2p_sweep_b57_after_r3`. |
| `run_P_O_20261226_0018_2p_po_b57_d035_r4.json` | 20261226-0018-2p-po-b57-d035-r4 (P&O). 143 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r3`. |
| `run_Scan_Track_20261226_0018_2p_scan_b57_r4.json` | 20261226-0018-2p-scan-b57-r4 (Scan&Track). 141 steps, held 1.65 W, reference `curve_20261226_0018_2p_sweep_b57_after_r3`. |
| `run_20261226_0018_2p_aee_b57_r4.json` | 20261226-0018-2p-aee-b57-r4 (AEE). 143 steps, held 1.67 W, reference `curve_20261226_0018_2p_sweep_b57_after_r3`. |
| `run_20261226_0018_2p_incond_b57_d050_r5.json` | 20261226-0018-2p-incond-b57-d050-r5 (InCond). 143 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r4`. |
| `run_20261226_0018_2p_fuzzy_b57_d050_r5.json` | 20261226-0018-2p-fuzzy-b57-d050-r5 (Fuzzy). 143 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r4`. |
| `run_P_O_20261226_0018_2p_po_b57_d050_r5.json` | 20261226-0018-2p-po-b57-d050-r5 (P&O). 144 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r4`. |
| `run_20261226_0018_2p_aee_b57_r5.json` | 20261226-0018-2p-aee-b57-r5 (AEE). 143 steps, held 1.68 W, reference `curve_20261226_0018_2p_sweep_b57_after_r4`. |
| `run_20261226_0018_2p_pso_b57_r5.json` | 20261226-0018-2p-pso-b57-r5 (PSO). 141 steps, held 1.66 W, reference `curve_20261226_0018_2p_sweep_b57_after_r4`. |
| `run_Scan_Track_20261226_0018_2p_scan_b57_r5.json` | 20261226-0018-2p-scan-b57-r5 (Scan&Track). 143 steps, held 1.63 W, reference `curve_20261226_0018_2p_sweep_b57_after_r4`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d050_r5.json` | 20261226-0018-2p-apo-b57-d050-r5 (Adaptive P&O). 143 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r4`. |
| `run_20261226_0018_2p_fuzzy_b57_d070_r6.json` | 20261226-0018-2p-fuzzy-b57-d070-r6 (Fuzzy). 144 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r5`. |
| `run_P_O_20261226_0018_2p_po_b57_d070_r6.json` | 20261226-0018-2p-po-b57-d070-r6 (P&O). 141 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r5`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d070_r6.json` | 20261226-0018-2p-apo-b57-d070-r6 (Adaptive P&O). 144 steps, held 1.38 W, reference `curve_20261226_0018_2p_sweep_b57_after_r5`. |
| `run_20261226_0018_2p_aee_b57_r6.json` | 20261226-0018-2p-aee-b57-r6 (AEE). 144 steps, held 1.66 W, reference `curve_20261226_0018_2p_sweep_b57_after_r5`. |
| `run_20261226_0018_2p_incond_b57_d070_r6.json` | 20261226-0018-2p-incond-b57-d070-r6 (InCond). 144 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r5`. |
| `run_20261226_0018_2p_pso_b57_r6.json` | 20261226-0018-2p-pso-b57-r6 (PSO). 137 steps, held 1.64 W, reference `curve_20261226_0018_2p_sweep_b57_after_r5`. |
| `run_Scan_Track_20261226_0018_2p_scan_b57_r6.json` | 20261226-0018-2p-scan-b57-r6 (Scan&Track). 143 steps, held 1.64 W, reference `curve_20261226_0018_2p_sweep_b57_after_r5`. |
| `run_Scan_Track_20261226_0018_2p_scan_b57_r7.json` | 20261226-0018-2p-scan-b57-r7 (Scan&Track). 139 steps, held 1.65 W, reference `curve_20261226_0018_2p_sweep_b57_after_r6`. |
| `run_20261226_0018_2p_aee_b57_r7.json` | 20261226-0018-2p-aee-b57-r7 (AEE). 143 steps, held 1.67 W, reference `curve_20261226_0018_2p_sweep_b57_after_r6`. |
| `run_20261226_0018_2p_fuzzy_b57_d035_r7.json` | 20261226-0018-2p-fuzzy-b57-d035-r7 (Fuzzy). 143 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r6`. |
| `run_P_O_20261226_0018_2p_po_b57_d035_r7.json` | 20261226-0018-2p-po-b57-d035-r7 (P&O). 142 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r6`. |
| `run_20261226_0018_2p_pso_b57_r7.json` | 20261226-0018-2p-pso-b57-r7 (PSO). 143 steps, held 1.64 W, reference `curve_20261226_0018_2p_sweep_b57_after_r6`. |
| `run_20261226_0018_2p_incond_b57_d035_r7.json` | 20261226-0018-2p-incond-b57-d035-r7 (InCond). 144 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r6`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d035_r7.json` | 20261226-0018-2p-apo-b57-d035-r7 (Adaptive P&O). 141 steps, held 1.38 W, reference `curve_20261226_0018_2p_sweep_b57_after_r6`. |
| `run_20261226_0018_2p_incond_b57_d050_r8.json` | 20261226-0018-2p-incond-b57-d050-r8 (InCond). 144 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r7`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d050_r8.json` | 20261226-0018-2p-apo-b57-d050-r8 (Adaptive P&O). 143 steps, held 1.38 W, reference `curve_20261226_0018_2p_sweep_b57_after_r7`. |
| `run_Scan_Track_20261226_0018_2p_scan_b57_r8.json` | 20261226-0018-2p-scan-b57-r8 (Scan&Track). 143 steps, held 1.68 W, reference `curve_20261226_0018_2p_sweep_b57_after_r7`. |
| `run_20261226_0018_2p_fuzzy_b57_d050_r8.json` | 20261226-0018-2p-fuzzy-b57-d050-r8 (Fuzzy). 144 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r7`. |
| `run_20261226_0018_2p_aee_b57_r8.json` | 20261226-0018-2p-aee-b57-r8 (AEE). 143 steps, held 1.68 W, reference `curve_20261226_0018_2p_sweep_b57_after_r7`. |
| `run_20261226_0018_2p_pso_b57_r8.json` | 20261226-0018-2p-pso-b57-r8 (PSO). 144 steps, held 1.66 W, reference `curve_20261226_0018_2p_sweep_b57_after_r7`. |
| `run_P_O_20261226_0018_2p_po_b57_d050_r8.json` | 20261226-0018-2p-po-b57-d050-r8 (P&O). 143 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r7`. |
| `run_Scan_Track_20261226_0018_2p_scan_b57_r9.json` | 20261226-0018-2p-scan-b57-r9 (Scan&Track). 144 steps, held 1.66 W, reference `curve_20261226_0018_2p_sweep_b57_after_r8`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d070_r9.json` | 20261226-0018-2p-apo-b57-d070-r9 (Adaptive P&O). 144 steps, held 1.38 W, reference `curve_20261226_0018_2p_sweep_b57_after_r8`. |
| `run_20261226_0018_2p_pso_b57_r9.json` | 20261226-0018-2p-pso-b57-r9 (PSO). 143 steps, held 1.66 W, reference `curve_20261226_0018_2p_sweep_b57_after_r8`. |
| `run_20261226_0018_2p_aee_b57_r9.json` | 20261226-0018-2p-aee-b57-r9 (AEE). 144 steps, held 1.65 W, reference `curve_20261226_0018_2p_sweep_b57_after_r8`. |
| `run_20261226_0018_2p_fuzzy_b57_d070_r9.json` | 20261226-0018-2p-fuzzy-b57-d070-r9 (Fuzzy). 143 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r8`. |
| `run_P_O_20261226_0018_2p_po_b57_d070_r9.json` | 20261226-0018-2p-po-b57-d070-r9 (P&O). 144 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r8`. |
| `run_20261226_0018_2p_incond_b57_d070_r9.json` | 20261226-0018-2p-incond-b57-d070-r9 (InCond). 143 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r8`. |
| `run_P_O_20261226_0018_2p_po_b57_d035_r10.json` | 20261226-0018-2p-po-b57-d035-r10 (P&O). 143 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r9`. |
| `run_20261226_0018_2p_aee_b57_r10.json` | 20261226-0018-2p-aee-b57-r10 (AEE). 143 steps, held 1.67 W, reference `curve_20261226_0018_2p_sweep_b57_after_r9`. |
| `run_20261226_0018_2p_fuzzy_b57_d035_r10.json` | 20261226-0018-2p-fuzzy-b57-d035-r10 (Fuzzy). 143 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r9`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d035_r10.json` | 20261226-0018-2p-apo-b57-d035-r10 (Adaptive P&O). 143 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r9`. |
| `run_20261226_0018_2p_incond_b57_d035_r10.json` | 20261226-0018-2p-incond-b57-d035-r10 (InCond). 143 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r9`. |
| `run_20261226_0018_2p_pso_b57_r10.json` | 20261226-0018-2p-pso-b57-r10 (PSO). 141 steps, held 1.65 W, reference `curve_20261226_0018_2p_sweep_b57_after_r9`. |
| `run_Scan_Track_20261226_0018_2p_scan_b57_r10.json` | 20261226-0018-2p-scan-b57-r10 (Scan&Track). 143 steps, held 1.67 W, reference `curve_20261226_0018_2p_sweep_b57_after_r9`. |
| `run_20261226_0018_2p_pso_b57_r11.json` | 20261226-0018-2p-pso-b57-r11 (PSO). 143 steps, held 1.65 W, reference `curve_20261226_0018_2p_sweep_b57_after_r10`. |
| `run_P_O_20261226_0018_2p_po_b57_d050_r11.json` | 20261226-0018-2p-po-b57-d050-r11 (P&O). 143 steps, held 1.35 W, reference `curve_20261226_0018_2p_sweep_b57_after_r10`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d050_r11.json` | 20261226-0018-2p-apo-b57-d050-r11 (Adaptive P&O). 143 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_b57_after_r10`. |
| `run_20261226_0018_2p_aee_b57_r11.json` | 20261226-0018-2p-aee-b57-r11 (AEE). 144 steps, held 1.67 W, reference `curve_20261226_0018_2p_sweep_b57_after_r10`. |
| `run_Scan_Track_20261226_0018_2p_scan_b57_r11.json` | 20261226-0018-2p-scan-b57-r11 (Scan&Track). 144 steps, held 1.64 W, reference `curve_20261226_0018_2p_sweep_b57_after_r10`. |
| `run_20261226_0018_2p_fuzzy_b57_d050_r11.json` | 20261226-0018-2p-fuzzy-b57-d050-r11 (Fuzzy). 142 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r10`. |
| `run_20261226_0018_2p_incond_b57_d050_r11.json` | 20261226-0018-2p-incond-b57-d050-r11 (InCond). 144 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_b57_after_r10`. |
| `run_20261226_0018_2p_pso_dyn57_r1.json` | 20261226-0018-2p-pso-dyn57-r1 (PSO). 458 steps, held 1.39 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_20261226_0018_2p_pso_dyn57_r2.json` | 20261226-0018-2p-pso-dyn57-r2 (PSO). 459 steps, held 1.41 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_20261226_0018_2p_fuzzy_dyn57_r3.json` | 20261226-0018-2p-fuzzy-dyn57-r3 (Fuzzy). 459 steps, held 1.32 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_20261226_0018_2p_incond_dyn57_r2.json` | 20261226-0018-2p-incond-dyn57-r2 (InCond). 456 steps, held 1.33 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_20261226_0018_2p_incond_dyn57_r3.json` | 20261226-0018-2p-incond-dyn57-r3 (InCond). 456 steps, held 1.44 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_20261226_0018_2p_incond_dyn57_r1.json` | 20261226-0018-2p-incond-dyn57-r1 (InCond). 459 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_dyn57_r3.json` | 20261226-0018-2p-apo-dyn57-r3 (Adaptive P&O). 453 steps, held 1.40 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_dyn57_r2.json` | 20261226-0018-2p-apo-dyn57-r2 (Adaptive P&O). 458 steps, held 1.39 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_20261226_0018_2p_aee_dyn57_r2.json` | 20261226-0018-2p-aee-dyn57-r2 (AEE). 457 steps, held 1.47 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_P_O_20261226_0018_2p_po_dyn57_r2.json` | 20261226-0018-2p-po-dyn57-r2 (P&O). 459 steps, held 1.46 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_Scan_Track_20261226_0018_2p_scan_dyn57_r1.json` | 20261226-0018-2p-scan-dyn57-r1 (Scan&Track). 459 steps, held 1.31 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_20261226_0018_2p_aee_dyn57_r3.json` | 20261226-0018-2p-aee-dyn57-r3 (AEE). 454 steps, held 1.48 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_P_O_20261226_0018_2p_po_dyn57_r3.json` | 20261226-0018-2p-po-dyn57-r3 (P&O). 459 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_dyn57_r1.json` | 20261226-0018-2p-apo-dyn57-r1 (Adaptive P&O). 456 steps, held 1.46 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_Scan_Track_20261226_0018_2p_scan_dyn57_r2.json` | 20261226-0018-2p-scan-dyn57-r2 (Scan&Track). 453 steps, held 1.36 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_20261226_0018_2p_fuzzy_dyn57_r1.json` | 20261226-0018-2p-fuzzy-dyn57-r1 (Fuzzy). 457 steps, held 1.48 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_20261226_0018_2p_pso_dyn57_r3.json` | 20261226-0018-2p-pso-dyn57-r3 (PSO). 458 steps, held 1.44 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_20261226_0018_2p_fuzzy_dyn57_r2.json` | 20261226-0018-2p-fuzzy-dyn57-r2 (Fuzzy). 451 steps, held 1.39 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_P_O_20261226_0018_2p_po_dyn57_r1.json` | 20261226-0018-2p-po-dyn57-r1 (P&O). 449 steps, held 1.48 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_Scan_Track_20261226_0018_2p_scan_dyn57_r3.json` | 20261226-0018-2p-scan-dyn57-r3 (Scan&Track). 452 steps, held 1.37 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_20261226_0018_2p_aee_dyn57_r1.json` | 20261226-0018-2p-aee-dyn57-r1 (AEE). 458 steps, held 1.49 W, reference `curve_20261226_0018_2p_sweep_dyn57_before_l100`. |
| `run_Scan_Track_20261226_0018_2p_scan_b90_r1.json` | 20261226-0018-2p-scan-b90-r1 (Scan&Track). 144 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_before`. |
| `run_20261226_0018_2p_incond_b90_d035_r1.json` | 20261226-0018-2p-incond-b90-d035-r1 (InCond). 142 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_before`. |
| `run_20261226_0018_2p_pso_b90_r1.json` | 20261226-0018-2p-pso-b90-r1 (PSO). 141 steps, held 3.02 W, reference `curve_20261226_0018_2p_sweep_b90_before`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b90_d035_r1.json` | 20261226-0018-2p-apo-b90-d035-r1 (Adaptive P&O). 143 steps, held 3.05 W, reference `curve_20261226_0018_2p_sweep_b90_before`. |
| `run_20261226_0018_2p_fuzzy_b90_d035_r1.json` | 20261226-0018-2p-fuzzy-b90-d035-r1 (Fuzzy). 142 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_before`. |
| `run_20261226_0018_2p_aee_b90_r1.json` | 20261226-0018-2p-aee-b90-r1 (AEE). 142 steps, held 3.03 W, reference `curve_20261226_0018_2p_sweep_b90_before`. |
| `run_P_O_20261226_0018_2p_po_b90_d035_r1.json` | 20261226-0018-2p-po-b90-d035-r1 (P&O). 143 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_before`. |
| `run_20261226_0018_2p_pso_b90_r2.json` | 20261226-0018-2p-pso-b90-r2 (PSO). 143 steps, held 3.01 W, reference `curve_20261226_0018_2p_sweep_b90_after_r1`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b90_d050_r2.json` | 20261226-0018-2p-apo-b90-d050-r2 (Adaptive P&O). 142 steps, held 3.03 W, reference `curve_20261226_0018_2p_sweep_b90_after_r1`. |
| `run_20261226_0018_2p_incond_b90_d050_r2.json` | 20261226-0018-2p-incond-b90-d050-r2 (InCond). 139 steps, held 2.98 W, reference `curve_20261226_0018_2p_sweep_b90_after_r1`. |
| `run_P_O_20261226_0018_2p_po_b90_d050_r2.json` | 20261226-0018-2p-po-b90-d050-r2 (P&O). 142 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r1`. |
| `run_Scan_Track_20261226_0018_2p_scan_b90_r2.json` | 20261226-0018-2p-scan-b90-r2 (Scan&Track). 143 steps, held 3.01 W, reference `curve_20261226_0018_2p_sweep_b90_after_r1`. |
| `run_20261226_0018_2p_aee_b90_r2.json` | 20261226-0018-2p-aee-b90-r2 (AEE). 142 steps, held 3.03 W, reference `curve_20261226_0018_2p_sweep_b90_after_r1`. |
| `run_20261226_0018_2p_fuzzy_b90_d050_r2.json` | 20261226-0018-2p-fuzzy-b90-d050-r2 (Fuzzy). 144 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r1`. |
| `run_Scan_Track_20261226_0018_2p_scan_b90_r3.json` | 20261226-0018-2p-scan-b90-r3 (Scan&Track). 140 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r2`. |
| `run_20261226_0018_2p_pso_b90_r3.json` | 20261226-0018-2p-pso-b90-r3 (PSO). 134 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r2`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b90_d070_r3.json` | 20261226-0018-2p-apo-b90-d070-r3 (Adaptive P&O). 142 steps, held 3.02 W, reference `curve_20261226_0018_2p_sweep_b90_after_r2`. |
| `run_P_O_20261226_0018_2p_po_b90_d070_r3.json` | 20261226-0018-2p-po-b90-d070-r3 (P&O). 141 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r2`. |
| `run_20261226_0018_2p_fuzzy_b90_d070_r3.json` | 20261226-0018-2p-fuzzy-b90-d070-r3 (Fuzzy). 141 steps, held 2.98 W, reference `curve_20261226_0018_2p_sweep_b90_after_r2`. |
| `run_20261226_0018_2p_aee_b90_r3.json` | 20261226-0018-2p-aee-b90-r3 (AEE). 144 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r2`. |
| `run_20261226_0018_2p_incond_b90_d070_r3.json` | 20261226-0018-2p-incond-b90-d070-r3 (InCond). 141 steps, held 2.98 W, reference `curve_20261226_0018_2p_sweep_b90_after_r2`. |
| `run_Scan_Track_20261226_0018_2p_scan_b90_r4.json` | 20261226-0018-2p-scan-b90-r4 (Scan&Track). 143 steps, held 2.98 W, reference `curve_20261226_0018_2p_sweep_b90_after_r3`. |
| `run_20261226_0018_2p_aee_b90_r4.json` | 20261226-0018-2p-aee-b90-r4 (AEE). 143 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_after_r3`. |
| `run_P_O_20261226_0018_2p_po_b90_d035_r4.json` | 20261226-0018-2p-po-b90-d035-r4 (P&O). 142 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r3`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b90_d035_r4.json` | 20261226-0018-2p-apo-b90-d035-r4 (Adaptive P&O). 141 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r3`. |
| `run_20261226_0018_2p_pso_b90_r4.json` | 20261226-0018-2p-pso-b90-r4 (PSO). 141 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r3`. |
| `run_20261226_0018_2p_fuzzy_b90_d035_r4.json` | 20261226-0018-2p-fuzzy-b90-d035-r4 (Fuzzy). 143 steps, held 2.98 W, reference `curve_20261226_0018_2p_sweep_b90_after_r3`. |
| `run_20261226_0018_2p_incond_b90_d035_r4.json` | 20261226-0018-2p-incond-b90-d035-r4 (InCond). 143 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_after_r3`. |
| `run_20261226_0018_2p_fuzzy_b90_d050_r5.json` | 20261226-0018-2p-fuzzy-b90-d050-r5 (Fuzzy). 142 steps, held 2.98 W, reference `curve_20261226_0018_2p_sweep_b90_after_r4`. |
| `run_Scan_Track_20261226_0018_2p_scan_b90_r5.json` | 20261226-0018-2p-scan-b90-r5 (Scan&Track). 143 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r4`. |
| `run_20261226_0018_2p_pso_b90_r5.json` | 20261226-0018-2p-pso-b90-r5 (PSO). 142 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r4`. |
| `run_20261226_0018_2p_incond_b90_d050_r5.json` | 20261226-0018-2p-incond-b90-d050-r5 (InCond). 143 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_after_r4`. |
| `run_P_O_20261226_0018_2p_po_b90_d050_r5.json` | 20261226-0018-2p-po-b90-d050-r5 (P&O). 143 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r4`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b90_d050_r5.json` | 20261226-0018-2p-apo-b90-d050-r5 (Adaptive P&O). 140 steps, held 3.01 W, reference `curve_20261226_0018_2p_sweep_b90_after_r4`. |
| `run_20261226_0018_2p_aee_b90_r5.json` | 20261226-0018-2p-aee-b90-r5 (AEE). 143 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r4`. |
| `run_20261226_0018_2p_fuzzy_b90_d070_r6.json` | 20261226-0018-2p-fuzzy-b90-d070-r6 (Fuzzy). 143 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r5`. |
| `run_20261226_0018_2p_incond_b90_d070_r6.json` | 20261226-0018-2p-incond-b90-d070-r6 (InCond). 143 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r5`. |
| `run_20261226_0018_2p_aee_b90_r6.json` | 20261226-0018-2p-aee-b90-r6 (AEE). 141 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r5`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b90_d070_r6.json` | 20261226-0018-2p-apo-b90-d070-r6 (Adaptive P&O). 141 steps, held 3.01 W, reference `curve_20261226_0018_2p_sweep_b90_after_r5`. |
| `run_Scan_Track_20261226_0018_2p_scan_b90_r6.json` | 20261226-0018-2p-scan-b90-r6 (Scan&Track). 139 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r5`. |
| `run_20261226_0018_2p_pso_b90_r6.json` | 20261226-0018-2p-pso-b90-r6 (PSO). 141 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r5`. |
| `run_P_O_20261226_0018_2p_po_b90_d070_r6.json` | 20261226-0018-2p-po-b90-d070-r6 (P&O). 143 steps, held 2.98 W, reference `curve_20261226_0018_2p_sweep_b90_after_r5`. |
| `run_Scan_Track_20261226_0018_2p_scan_b90_r7.json` | 20261226-0018-2p-scan-b90-r7 (Scan&Track). 140 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r6`. |
| `run_20261226_0018_2p_incond_b90_d035_r7.json` | 20261226-0018-2p-incond-b90-d035-r7 (InCond). 142 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_after_r6`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b90_d035_r7.json` | 20261226-0018-2p-apo-b90-d035-r7 (Adaptive P&O). 143 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r6`. |
| `run_20261226_0018_2p_fuzzy_b90_d035_r7.json` | 20261226-0018-2p-fuzzy-b90-d035-r7 (Fuzzy). 143 steps, held 2.98 W, reference `curve_20261226_0018_2p_sweep_b90_after_r6`. |
| `run_20261226_0018_2p_aee_b90_r7.json` | 20261226-0018-2p-aee-b90-r7 (AEE). 142 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r6`. |
| `run_P_O_20261226_0018_2p_po_b90_d035_r7.json` | 20261226-0018-2p-po-b90-d035-r7 (P&O). 143 steps, held 2.98 W, reference `curve_20261226_0018_2p_sweep_b90_after_r6`. |
| `run_20261226_0018_2p_pso_b90_r7.json` | 20261226-0018-2p-pso-b90-r7 (PSO). 142 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_after_r6`. |
| `run_20261226_0018_2p_pso_b90_r8.json` | 20261226-0018-2p-pso-b90-r8 (PSO). 141 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_after_r7`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b90_d050_r8.json` | 20261226-0018-2p-apo-b90-d050-r8 (Adaptive P&O). 144 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r7`. |
| `run_Scan_Track_20261226_0018_2p_scan_b90_r8.json` | 20261226-0018-2p-scan-b90-r8 (Scan&Track). 143 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_after_r7`. |
| `run_20261226_0018_2p_aee_b90_r8.json` | 20261226-0018-2p-aee-b90-r8 (AEE). 143 steps, held 3.01 W, reference `curve_20261226_0018_2p_sweep_b90_after_r7`. |
| `run_P_O_20261226_0018_2p_po_b90_d050_r8.json` | 20261226-0018-2p-po-b90-d050-r8 (P&O). 143 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r7`. |
| `run_20261226_0018_2p_fuzzy_b90_d050_r8.json` | 20261226-0018-2p-fuzzy-b90-d050-r8 (Fuzzy). 140 steps, held 2.96 W, reference `curve_20261226_0018_2p_sweep_b90_after_r7`. |
| `run_20261226_0018_2p_incond_b90_d050_r8.json` | 20261226-0018-2p-incond-b90-d050-r8 (InCond). 141 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r7`. |
| `run_Scan_Track_20261226_0018_2p_scan_b90_r9.json` | 20261226-0018-2p-scan-b90-r9 (Scan&Track). 143 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_after_r8`. |
| `run_20261226_0018_2p_aee_b90_r9.json` | 20261226-0018-2p-aee-b90-r9 (AEE). 142 steps, held 3.01 W, reference `curve_20261226_0018_2p_sweep_b90_after_r8`. |
| `run_20261226_0018_2p_fuzzy_b90_d070_r9.json` | 20261226-0018-2p-fuzzy-b90-d070-r9 (Fuzzy). 142 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r8`. |
| `run_20261226_0018_2p_pso_b90_r9.json` | 20261226-0018-2p-pso-b90-r9 (PSO). 143 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r8`. |
| `run_20261226_0018_2p_incond_b90_d070_r9.json` | 20261226-0018-2p-incond-b90-d070-r9 (InCond). 144 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_after_r8`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b90_d070_r9.json` | 20261226-0018-2p-apo-b90-d070-r9 (Adaptive P&O). 143 steps, held 3.01 W, reference `curve_20261226_0018_2p_sweep_b90_after_r8`. |
| `run_P_O_20261226_0018_2p_po_b90_d070_r9.json` | 20261226-0018-2p-po-b90-d070-r9 (P&O). 143 steps, held 2.96 W, reference `curve_20261226_0018_2p_sweep_b90_after_r8`. |
| `run_20261226_0018_2p_aee_b90_r10.json` | 20261226-0018-2p-aee-b90-r10 (AEE). 144 steps, held 3.01 W, reference `curve_20261226_0018_2p_sweep_b90_after_r9`. |
| `run_20261226_0018_2p_pso_b90_r10.json` | 20261226-0018-2p-pso-b90-r10 (PSO). 144 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r9`. |
| `run_20261226_0018_2p_fuzzy_b90_d035_r10.json` | 20261226-0018-2p-fuzzy-b90-d035-r10 (Fuzzy). 142 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_after_r9`. |
| `run_Scan_Track_20261226_0018_2p_scan_b90_r10.json` | 20261226-0018-2p-scan-b90-r10 (Scan&Track). 143 steps, held 3.00 W, reference `curve_20261226_0018_2p_sweep_b90_after_r9`. |
| `run_20261226_0018_2p_incond_b90_d035_r10.json` | 20261226-0018-2p-incond-b90-d035-r10 (InCond). 141 steps, held 2.98 W, reference `curve_20261226_0018_2p_sweep_b90_after_r9`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b90_d035_r10.json` | 20261226-0018-2p-apo-b90-d035-r10 (Adaptive P&O). 143 steps, held 3.01 W, reference `curve_20261226_0018_2p_sweep_b90_after_r9`. |
| `run_P_O_20261226_0018_2p_po_b90_d035_r10.json` | 20261226-0018-2p-po-b90-d035-r10 (P&O). 143 steps, held 2.96 W, reference `curve_20261226_0018_2p_sweep_b90_after_r9`. |
| `run_20261226_0018_2p_fuzzy_b90_d050_r11.json` | 20261226-0018-2p-fuzzy-b90-d050-r11 (Fuzzy). 143 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r10`. |
| `run_20261226_0018_2p_incond_b90_d050_r11.json` | 20261226-0018-2p-incond-b90-d050-r11 (InCond). 143 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r10`. |
| `run_Scan_Track_20261226_0018_2p_scan_b90_r11.json` | 20261226-0018-2p-scan-b90-r11 (Scan&Track). 143 steps, held 2.99 W, reference `curve_20261226_0018_2p_sweep_b90_after_r10`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_b90_d050_r11.json` | 20261226-0018-2p-apo-b90-d050-r11 (Adaptive P&O). 143 steps, held 3.01 W, reference `curve_20261226_0018_2p_sweep_b90_after_r10`. |
| `run_20261226_0018_2p_aee_b90_r11.json` | 20261226-0018-2p-aee-b90-r11 (AEE). 139 steps, held 3.01 W, reference `curve_20261226_0018_2p_sweep_b90_after_r10`. |
| `run_P_O_20261226_0018_2p_po_b90_d050_r11.json` | 20261226-0018-2p-po-b90-d050-r11 (P&O). 142 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r10`. |
| `run_20261226_0018_2p_pso_b90_r11.json` | 20261226-0018-2p-pso-b90-r11 (PSO). 143 steps, held 2.97 W, reference `curve_20261226_0018_2p_sweep_b90_after_r10`. |
| `run_Scan_Track_20261226_0018_2p_scan_dyn90_r1.json` | 20261226-0018-2p-scan-dyn90-r1 (Scan&Track). 450 steps, held 2.49 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_fuzzy_dyn90_r1.json` | 20261226-0018-2p-fuzzy-dyn90-r1 (Fuzzy). 454 steps, held 2.59 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_fuzzy_dyn90_r3.json` | 20261226-0018-2p-fuzzy-dyn90-r3 (Fuzzy). 455 steps, held 1.95 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_aee_dyn90_r1.json` | 20261226-0018-2p-aee-dyn90-r1 (AEE). 454 steps, held 2.57 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_Scan_Track_20261226_0018_2p_scan_dyn90_r2.json` | 20261226-0018-2p-scan-dyn90-r2 (Scan&Track). 455 steps, held 2.43 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_P_O_20261226_0018_2p_po_dyn90_r2.json` | 20261226-0018-2p-po-dyn90-r2 (P&O). 454 steps, held 2.42 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_incond_dyn90_r3.json` | 20261226-0018-2p-incond-dyn90-r3 (InCond). 454 steps, held 1.82 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_dyn90_r2.json` | 20261226-0018-2p-apo-dyn90-r2 (Adaptive P&O). 459 steps, held 2.45 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_Scan_Track_20261226_0018_2p_scan_dyn90_r3.json` | 20261226-0018-2p-scan-dyn90-r3 (Scan&Track). 457 steps, held 2.51 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_dyn90_r1.json` | 20261226-0018-2p-apo-dyn90-r1 (Adaptive P&O). 454 steps, held 2.62 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_pso_dyn90_r1.json` | 20261226-0018-2p-pso-dyn90-r1 (PSO). 456 steps, held 2.48 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_pso_dyn90_r2.json` | 20261226-0018-2p-pso-dyn90-r2 (PSO). 456 steps, held 2.38 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_P_O_20261226_0018_2p_po_dyn90_r1.json` | 20261226-0018-2p-po-dyn90-r1 (P&O). 455 steps, held 1.72 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_pso_dyn90_r3.json` | 20261226-0018-2p-pso-dyn90-r3 (PSO). 445 steps, held 2.60 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_incond_dyn90_r2.json` | 20261226-0018-2p-incond-dyn90-r2 (InCond). 454 steps, held 2.47 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_incond_dyn90_r1.json` | 20261226-0018-2p-incond-dyn90-r1 (InCond). 422 steps, held 2.60 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_aee_dyn90_r3.json` | 20261226-0018-2p-aee-dyn90-r3 (AEE). 454 steps, held 2.43 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_Adaptive_P_O_20261226_0018_2p_apo_dyn90_r3.json` | 20261226-0018-2p-apo-dyn90-r3 (Adaptive P&O). 452 steps, held 1.90 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_P_O_20261226_0018_2p_po_dyn90_r3.json` | 20261226-0018-2p-po-dyn90-r3 (P&O). 458 steps, held 1.49 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_fuzzy_dyn90_r2.json` | 20261226-0018-2p-fuzzy-dyn90-r2 (Fuzzy). 452 steps, held 2.58 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |
| `run_20261226_0018_2p_aee_dyn90_r2.json` | 20261226-0018-2p-aee-dyn90-r2 (AEE). 458 steps, held 2.57 W, reference `curve_20261226_0018_2p_sweep_dyn90_before_l100`. |

Each file uses the record format in `mpp_sdk/curves/record.py`,
`mpp_sdk/runs/record.py` and `mpp_sdk/sessions/record.py`.

## What was removed

- Time stamps are cut to the date. Labels and ids are rewritten as file names.
- Session ids are null, and the session id is `session`.
- The `source` field keeps only its kind.
- Text with an e-mail, URL, address, path, serial or position is replaced by a marker.
- The operator field is empty.
- Replaced text: 0 item(s). Check them in the files.
- Dropped unknown keys: 306 (names and values are not kept).
