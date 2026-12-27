<!-- written by mpp-sdk session-export -->
<!-- markdownlint-disable MD013 -->

# recall-57

Read [GUIDE.md](GUIDE.md) first: why this dataset exists and what it does not show.

4 curve-tracer sweeps, 35 closed-loop runs and the session checklist, from the session of 2026-12-26. Exported by `mpp-sdk session-export`.

## Setup

- Panel A: Luxen LN-10P, 10 W
- Panel B: Solartec SOL10-36-M, 10 W
- Load: 50 Ohm
- ADC range: Mid
- Template `full-setup-characterization` v8, 39 of 39 measurements done (sweeps and runs).

## Results

### Recall test, panel B at Full tilt (about 57 degrees): lamp at 59 % and 35 % in turn, 5 s each

AEE minus AEE no memory: median +2.6 points of energy over 7 paired rounds, exact Wilcoxon p = 0.219 (main test). AEE minus PSO: median -1.3 points of energy over 7 paired rounds, exact Wilcoxon p = 0.812 (secondary, Holm). AEE minus P&O: median +5.1 points of energy over 7 paired rounds, exact Wilcoxon p = 0.594 (secondary, Holm). AEE minus Scan&Track: median +7.3 points of energy over 7 paired rounds, exact Wilcoxon p = 0.234 (secondary, Holm). With a light that repeats, the median energy was 79.5 to 87.0 % of a perfect tracker. The medians alone do not compare the methods. Return visits to 35 % that got back to 95 %: AEE 7 of 7, AEE no memory 3 of 7, PSO 4 of 7, P&O 4 of 7, Scan&Track 5 of 7. These counts depend on the assumed lamp timing.

| Algorithm | Energy harvested [% of a perfect tracker] | Back at 95 % after light 35 %, first visit [s] | Back at 95 % after light 35 %, return visits [s] | Runs counted | Runs left out |
|---|---|---|---|---|---|
| AEE | 87.0 (76.0 - 89.7) | 2.7 (1.9 - never), back in 4 of 7 | 2.0 (1.6 - 2.5) | 7 | 0 |
| AEE no memory | 84.4 (73.8 - 86.1) | 2.7 (1.4 - never), back in 4 of 7 | never in most runs (best 1.9), back in 3 of 7 | 7 | 0 |
| PSO | 83.9 (78.5 - 88.7) | never in most runs (best 2.0), back in 2 of 7 | 2.2 (1.5 - never), back in 4 of 7 | 7 | 0 |
| P&O | 82.4 (80.7 - 83.8) | never, back in 0 of 7 | 2.1 (0.0 - never), back in 4 of 7 | 7 | 0 |
| Scan&Track | 79.5 (75.9 - 86.6) | 2.3 (1.6 - never), back in 5 of 7 | 2.2 (1.6 - never), back in 5 of 7 | 7 | 0 |

- Recall test: the light repeats on purpose, which favours trackers that remember. The duty floor is 0.05. Do not compare these numbers with the other blocks. Each light lasts 5 s, so a recovery slower than about 3 s shows as never. Only the lower light is compared: first visit is the first time a run sees it, return visits pool all later times.

How to read the numbers:

- 100 % is the best power the panels could give: the best point of the reference curve. The curve is measured before and after each group of runs, and the value is taken between the two at the planned time of the run. For changing light it is the mean of the two.
- More than 100 % does not mean a better method. The light was a little brighter in the run than when the curve was measured.
- Time to 95 %: from the start until the power stays at 95 % of the best power, or more, for 2 s. Dips shorter than 0.25 s are ignored. A scan that only passes over the peak does not count. A run that stays on a lower peak has no time, even if that peak gives 95 % or more.
- Power kept: the mean of the last 30 % of the run.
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
| `curve_20261226_0343_2p_sweep_rec57_before_l100.json` | 20261226-0343-2p-sweep-rec57-before-l100. 40 points, best 1.85 W. |
| `curve_20261226_0343_2p_sweep_rec57_before_l060.json` | 20261226-0343-2p-sweep-rec57-before-l060. 40 points, best 0.85 W. |
| `curve_20261226_0343_2p_sweep_rec57_after_l100.json` | 20261226-0343-2p-sweep-rec57-after-l100. 40 points, best 1.82 W. |
| `curve_20261226_0343_2p_sweep_rec57_after_l060.json` | 20261226-0343-2p-sweep-rec57-after-l060. 40 points, best 0.82 W. |
| `run_AEE_no_memory_20261226_0343_2p_aeenm_rec57_r1.json` | 20261226-0343-2p-aeenm-rec57-r1 (AEE no memory). 239 steps, held 1.12 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_pso_rec57_r1.json` | 20261226-0343-2p-pso-rec57-r1 (PSO). 235 steps, held 1.10 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_aee_rec57_r1.json` | 20261226-0343-2p-aee-rec57-r1 (AEE). 231 steps, held 1.48 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_P_O_20261226_0343_2p_po_rec57_r1.json` | 20261226-0343-2p-po-rec57-r1 (P&O). 234 steps, held 1.27 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_Scan_Track_20261226_0343_2p_scan_rec57_r1.json` | 20261226-0343-2p-scan-rec57-r1 (Scan&Track). 240 steps, held 1.29 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_pso_rec57_r2.json` | 20261226-0343-2p-pso-rec57-r2 (PSO). 239 steps, held 1.47 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_P_O_20261226_0343_2p_po_rec57_r2.json` | 20261226-0343-2p-po-rec57-r2 (P&O). 237 steps, held 1.43 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_Scan_Track_20261226_0343_2p_scan_rec57_r2.json` | 20261226-0343-2p-scan-rec57-r2 (Scan&Track). 233 steps, held 1.28 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_AEE_no_memory_20261226_0343_2p_aeenm_rec57_r2.json` | 20261226-0343-2p-aeenm-rec57-r2 (AEE no memory). 239 steps, held 1.36 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_aee_rec57_r2.json` | 20261226-0343-2p-aee-rec57-r2 (AEE). 239 steps, held 1.41 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_pso_rec57_r3.json` | 20261226-0343-2p-pso-rec57-r3 (PSO). 238 steps, held 1.50 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_aee_rec57_r3.json` | 20261226-0343-2p-aee-rec57-r3 (AEE). 234 steps, held 1.43 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_P_O_20261226_0343_2p_po_rec57_r3.json` | 20261226-0343-2p-po-rec57-r3 (P&O). 234 steps, held 1.45 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_Scan_Track_20261226_0343_2p_scan_rec57_r3.json` | 20261226-0343-2p-scan-rec57-r3 (Scan&Track). 236 steps, held 1.29 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_AEE_no_memory_20261226_0343_2p_aeenm_rec57_r3.json` | 20261226-0343-2p-aeenm-rec57-r3 (AEE no memory). 239 steps, held 1.40 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_aee_rec57_r4.json` | 20261226-0343-2p-aee-rec57-r4 (AEE). 233 steps, held 1.44 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_Scan_Track_20261226_0343_2p_scan_rec57_r4.json` | 20261226-0343-2p-scan-rec57-r4 (Scan&Track). 240 steps, held 1.45 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_P_O_20261226_0343_2p_po_rec57_r4.json` | 20261226-0343-2p-po-rec57-r4 (P&O). 232 steps, held 1.46 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_AEE_no_memory_20261226_0343_2p_aeenm_rec57_r4.json` | 20261226-0343-2p-aeenm-rec57-r4 (AEE no memory). 239 steps, held 1.35 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_pso_rec57_r4.json` | 20261226-0343-2p-pso-rec57-r4 (PSO). 236 steps, held 1.42 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_Scan_Track_20261226_0343_2p_scan_rec57_r5.json` | 20261226-0343-2p-scan-rec57-r5 (Scan&Track). 236 steps, held 1.35 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_AEE_no_memory_20261226_0343_2p_aeenm_rec57_r5.json` | 20261226-0343-2p-aeenm-rec57-r5 (AEE no memory). 239 steps, held 1.33 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_P_O_20261226_0343_2p_po_rec57_r5.json` | 20261226-0343-2p-po-rec57-r5 (P&O). 236 steps, held 1.49 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_pso_rec57_r5.json` | 20261226-0343-2p-pso-rec57-r5 (PSO). 238 steps, held 1.30 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_aee_rec57_r5.json` | 20261226-0343-2p-aee-rec57-r5 (AEE). 235 steps, held 1.23 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_P_O_20261226_0343_2p_po_rec57_r6.json` | 20261226-0343-2p-po-rec57-r6 (P&O). 232 steps, held 1.36 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_AEE_no_memory_20261226_0343_2p_aeenm_rec57_r6.json` | 20261226-0343-2p-aeenm-rec57-r6 (AEE no memory). 237 steps, held 1.30 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_aee_rec57_r6.json` | 20261226-0343-2p-aee-rec57-r6 (AEE). 236 steps, held 1.35 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_Scan_Track_20261226_0343_2p_scan_rec57_r6.json` | 20261226-0343-2p-scan-rec57-r6 (Scan&Track). 230 steps, held 1.27 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_pso_rec57_r6.json` | 20261226-0343-2p-pso-rec57-r6 (PSO). 237 steps, held 1.28 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_AEE_no_memory_20261226_0343_2p_aeenm_rec57_r7.json` | 20261226-0343-2p-aeenm-rec57-r7 (AEE no memory). 234 steps, held 1.10 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_aee_rec57_r7.json` | 20261226-0343-2p-aee-rec57-r7 (AEE). 236 steps, held 1.03 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_P_O_20261226_0343_2p_po_rec57_r7.json` | 20261226-0343-2p-po-rec57-r7 (P&O). 237 steps, held 1.45 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_Scan_Track_20261226_0343_2p_scan_rec57_r7.json` | 20261226-0343-2p-scan-rec57-r7 (Scan&Track). 238 steps, held 1.04 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |
| `run_20261226_0343_2p_pso_rec57_r7.json` | 20261226-0343-2p-pso-rec57-r7 (PSO). 239 steps, held 1.39 W, reference `curve_20261226_0343_2p_sweep_rec57_before_l100`. |

Each file uses the record format in `mpp_sdk/curves/record.py`,
`mpp_sdk/runs/record.py` and `mpp_sdk/sessions/record.py`.

## What was removed

- Time stamps are cut to the date. Labels and ids are rewritten as file names.
- Session ids are null, and the session id is `session`.
- The `source` field keeps only its kind.
- Text with an e-mail, URL, address, path, serial or position is replaced by a marker.
- The operator field is empty.
- Replaced text: 0 item(s). Check them in the files.
- Dropped unknown keys: 48 (names and values are not kept).
