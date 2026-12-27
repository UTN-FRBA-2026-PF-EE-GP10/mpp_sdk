<!-- written by mpp-sdk session-export -->
<!-- markdownlint-disable MD013 -->

# replication-57

Read [GUIDE.md](GUIDE.md) first: why this dataset exists and what it does not show.

9 curve-tracer sweeps, 32 closed-loop runs and the session checklist, from the session of 2026-12-26. Exported by `mpp-sdk session-export`.

## Setup

- Panel A: Luxen LN-10P, 10 W
- Panel B: Solartec SOL10-36-M, 10 W
- Load: 50 Ohm
- ADC range: Mid
- Template `full-setup-characterization` v8, 41 of 41 measurements done (sweeps and runs).

## Results

### Panel B at Full tilt (about 57 degrees)

AEE and Scan&Track are the fastest to 95 % of the best power (1.1 to 1.8 s; PSO: 2.4 s). The time of P&O depends on the start duty: 0.12 needs 0.2 s; it is never reached from 0.35, from 0.50, from 0.70. AEE, PSO and Scan&Track keep the most power afterwards (98.4 to 99.9 % of the best; P&O: 74.6 %). P&O often stopped on a lower peak.

| Algorithm | Time to 95 % [s] | Power kept [% of best] | Energy harvested [% of a perfect tracker] | Runs counted | Runs left out |
|---|---|---|---|---|---|
| AEE | 1.1 (1.1 - 1.3) | 99.9 (98.6 - 100.8) | 96.2 (95.0 - 97.1) | 8 | 0 |
| PSO | 2.4 (1.7 - 2.4) | 98.6 (98.4 - 99.5) | 94.4 (93.8 - 95.0) | 8 | 0 |
| Scan&Track | 1.8 (1.7 - 2.7) | 98.4 (97.3 - 100.0) | 92.7 (91.7 - 93.7) | 8 | 0 |
| P&O | never in most runs (best 0.2) | 74.6 (73.9 - 98.8) | 72.0 (62.2 - 98.7) | 8 | 0 |

- P&O: stuck on a local peak near 15 V in 6 of 8 runs.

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
| `curve_20261226_0412_2p_sweep_b57_before.json` | 20261226-0412-2p-sweep-b57-before. 40 points, best 1.78 W. |
| `curve_20261226_0412_2p_sweep_b57_after_r1.json` | 20261226-0412-2p-sweep-b57-after-r1. 40 points, best 1.81 W. |
| `curve_20261226_0412_2p_sweep_b57_after_r2.json` | 20261226-0412-2p-sweep-b57-after-r2. 40 points, best 1.79 W. |
| `curve_20261226_0412_2p_sweep_b57_after_r3.json` | 20261226-0412-2p-sweep-b57-after-r3. 40 points, best 1.76 W. |
| `curve_20261226_0412_2p_sweep_b57_after_r4.json` | 20261226-0412-2p-sweep-b57-after-r4. 40 points, best 1.76 W. |
| `curve_20261226_0412_2p_sweep_b57_after_r5.json` | 20261226-0412-2p-sweep-b57-after-r5. 40 points, best 1.75 W. |
| `curve_20261226_0412_2p_sweep_b57_after_r6.json` | 20261226-0412-2p-sweep-b57-after-r6. 40 points, best 1.77 W. |
| `curve_20261226_0412_2p_sweep_b57_after_r7.json` | 20261226-0412-2p-sweep-b57-after-r7. 40 points, best 1.77 W. |
| `curve_20261226_0412_2p_sweep_b57_after_r8.json` | 20261226-0412-2p-sweep-b57-after-r8. 40 points, best 1.78 W. |
| `run_20261226_0412_2p_pso_b57_r1.json` | 20261226-0412-2p-pso-b57-r1 (PSO). 140 steps, held 1.76 W, reference `curve_20261226_0412_2p_sweep_b57_before`. |
| `run_Scan_Track_20261226_0412_2p_scan_b57_r1.json` | 20261226-0412-2p-scan-b57-r1 (Scan&Track). 141 steps, held 1.79 W, reference `curve_20261226_0412_2p_sweep_b57_before`. |
| `run_P_O_20261226_0412_2p_po_b57_d012_r1.json` | 20261226-0412-2p-po-b57-d012-r1 (P&O). 142 steps, held 1.78 W, reference `curve_20261226_0412_2p_sweep_b57_before`. |
| `run_20261226_0412_2p_aee_b57_r1.json` | 20261226-0412-2p-aee-b57-r1 (AEE). 143 steps, held 1.80 W, reference `curve_20261226_0412_2p_sweep_b57_before`. |
| `run_20261226_0412_2p_aee_b57_r2.json` | 20261226-0412-2p-aee-b57-r2 (AEE). 140 steps, held 1.80 W, reference `curve_20261226_0412_2p_sweep_b57_after_r1`. |
| `run_Scan_Track_20261226_0412_2p_scan_b57_r2.json` | 20261226-0412-2p-scan-b57-r2 (Scan&Track). 141 steps, held 1.76 W, reference `curve_20261226_0412_2p_sweep_b57_after_r1`. |
| `run_P_O_20261226_0412_2p_po_b57_d035_r2.json` | 20261226-0412-2p-po-b57-d035-r2 (P&O). 144 steps, held 1.34 W, reference `curve_20261226_0412_2p_sweep_b57_after_r1`. |
| `run_20261226_0412_2p_pso_b57_r2.json` | 20261226-0412-2p-pso-b57-r2 (PSO). 144 steps, held 1.76 W, reference `curve_20261226_0412_2p_sweep_b57_after_r1`. |
| `run_20261226_0412_2p_aee_b57_r3.json` | 20261226-0412-2p-aee-b57-r3 (AEE). 142 steps, held 1.78 W, reference `curve_20261226_0412_2p_sweep_b57_after_r2`. |
| `run_P_O_20261226_0412_2p_po_b57_d050_r3.json` | 20261226-0412-2p-po-b57-d050-r3 (P&O). 142 steps, held 1.31 W, reference `curve_20261226_0412_2p_sweep_b57_after_r2`. |
| `run_20261226_0412_2p_pso_b57_r3.json` | 20261226-0412-2p-pso-b57-r3 (PSO). 143 steps, held 1.75 W, reference `curve_20261226_0412_2p_sweep_b57_after_r2`. |
| `run_Scan_Track_20261226_0412_2p_scan_b57_r3.json` | 20261226-0412-2p-scan-b57-r3 (Scan&Track). 137 steps, held 1.73 W, reference `curve_20261226_0412_2p_sweep_b57_after_r2`. |
| `run_Scan_Track_20261226_0412_2p_scan_b57_r4.json` | 20261226-0412-2p-scan-b57-r4 (Scan&Track). 142 steps, held 1.74 W, reference `curve_20261226_0412_2p_sweep_b57_after_r3`. |
| `run_20261226_0412_2p_aee_b57_r4.json` | 20261226-0412-2p-aee-b57-r4 (AEE). 144 steps, held 1.77 W, reference `curve_20261226_0412_2p_sweep_b57_after_r3`. |
| `run_P_O_20261226_0412_2p_po_b57_d070_r4.json` | 20261226-0412-2p-po-b57-d070-r4 (P&O). 141 steps, held 1.31 W, reference `curve_20261226_0412_2p_sweep_b57_after_r3`. |
| `run_20261226_0412_2p_pso_b57_r4.json` | 20261226-0412-2p-pso-b57-r4 (PSO). 136 steps, held 1.73 W, reference `curve_20261226_0412_2p_sweep_b57_after_r3`. |
| `run_P_O_20261226_0412_2p_po_b57_d012_r5.json` | 20261226-0412-2p-po-b57-d012-r5 (P&O). 141 steps, held 1.71 W, reference `curve_20261226_0412_2p_sweep_b57_after_r4`. |
| `run_20261226_0412_2p_pso_b57_r5.json` | 20261226-0412-2p-pso-b57-r5 (PSO). 136 steps, held 1.75 W, reference `curve_20261226_0412_2p_sweep_b57_after_r4`. |
| `run_Scan_Track_20261226_0412_2p_scan_b57_r5.json` | 20261226-0412-2p-scan-b57-r5 (Scan&Track). 143 steps, held 1.74 W, reference `curve_20261226_0412_2p_sweep_b57_after_r4`. |
| `run_20261226_0412_2p_aee_b57_r5.json` | 20261226-0412-2p-aee-b57-r5 (AEE). 138 steps, held 1.76 W, reference `curve_20261226_0412_2p_sweep_b57_after_r4`. |
| `run_P_O_20261226_0412_2p_po_b57_d035_r6.json` | 20261226-0412-2p-po-b57-d035-r6 (P&O). 139 steps, held 1.31 W, reference `curve_20261226_0412_2p_sweep_b57_after_r5`. |
| `run_20261226_0412_2p_pso_b57_r6.json` | 20261226-0412-2p-pso-b57-r6 (PSO). 141 steps, held 1.74 W, reference `curve_20261226_0412_2p_sweep_b57_after_r5`. |
| `run_20261226_0412_2p_aee_b57_r6.json` | 20261226-0412-2p-aee-b57-r6 (AEE). 144 steps, held 1.76 W, reference `curve_20261226_0412_2p_sweep_b57_after_r5`. |
| `run_Scan_Track_20261226_0412_2p_scan_b57_r6.json` | 20261226-0412-2p-scan-b57-r6 (Scan&Track). 140 steps, held 1.73 W, reference `curve_20261226_0412_2p_sweep_b57_after_r5`. |
| `run_20261226_0412_2p_aee_b57_r7.json` | 20261226-0412-2p-aee-b57-r7 (AEE). 138 steps, held 1.78 W, reference `curve_20261226_0412_2p_sweep_b57_after_r6`. |
| `run_Scan_Track_20261226_0412_2p_scan_b57_r7.json` | 20261226-0412-2p-scan-b57-r7 (Scan&Track). 142 steps, held 1.74 W, reference `curve_20261226_0412_2p_sweep_b57_after_r6`. |
| `run_P_O_20261226_0412_2p_po_b57_d050_r7.json` | 20261226-0412-2p-po-b57-d050-r7 (P&O). 143 steps, held 1.31 W, reference `curve_20261226_0412_2p_sweep_b57_after_r6`. |
| `run_20261226_0412_2p_pso_b57_r7.json` | 20261226-0412-2p-pso-b57-r7 (PSO). 142 steps, held 1.75 W, reference `curve_20261226_0412_2p_sweep_b57_after_r6`. |
| `run_P_O_20261226_0412_2p_po_b57_d070_r8.json` | 20261226-0412-2p-po-b57-d070-r8 (P&O). 141 steps, held 1.31 W, reference `curve_20261226_0412_2p_sweep_b57_after_r7`. |
| `run_20261226_0412_2p_pso_b57_r8.json` | 20261226-0412-2p-pso-b57-r8 (PSO). 143 steps, held 1.74 W, reference `curve_20261226_0412_2p_sweep_b57_after_r7`. |
| `run_20261226_0412_2p_aee_b57_r8.json` | 20261226-0412-2p-aee-b57-r8 (AEE). 140 steps, held 1.75 W, reference `curve_20261226_0412_2p_sweep_b57_after_r7`. |
| `run_Scan_Track_20261226_0412_2p_scan_b57_r8.json` | 20261226-0412-2p-scan-b57-r8 (Scan&Track). 142 steps, held 1.73 W, reference `curve_20261226_0412_2p_sweep_b57_after_r7`. |

Each file uses the record format in `mpp_sdk/curves/record.py`,
`mpp_sdk/runs/record.py` and `mpp_sdk/sessions/record.py`.

## What was removed

- Time stamps are cut to the date. Labels and ids are rewritten as file names.
- Session ids are null, and the session id is `session`.
- The `source` field keeps only its kind.
- Text with an e-mail, URL, address, path, serial or position is replaced by a marker.
- The operator field is empty.
- Replaced text: 0 item(s). Check them in the files.
- Dropped unknown keys: 60 (names and values are not kept).
