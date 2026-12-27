<!-- markdownlint-disable MD013 -->
# Figures and tables of the paper

Everything here is made from committed data. To build it again:

```bash
uv run python scripts/paper_figures.py               # PNG, this folder
uv run python scripts/paper_figures.py --format pdf --out-dir <folder>   # vector files
```

A test checks that `tables.md` matches the data.

## Data

| Short name | Folder |
| --- | --- |
| comparison | `data/bench/two_panels_50R_20261226_comparison` |
| recall | `data/bench/two_panels_50R_20261226_recall` |
| replication | `data/bench/two_panels_50R_20261226_replication` |
| AEE v2 | `data/bench/two_panels_50R_20261226_aee_v2` |
| simulation | `docs/results/shade_sim.csv` |

Read the `GUIDE.md` of each bench folder first. It says what the set does not show.

## Which runs feed each file

| File | Source | Runs |
| --- | --- | --- |
| `fig0_cycle.png` | none (diagram) | The stages of a tracker. |
| `fig0_system.png` | none (diagram) | The blocks of the bench. |
| `fig1_curves.png` | comparison | The 24 sweeps `curve_*_sweep_b90_*` and `curve_*_sweep_b57_*` (12 for each angle). |
| `fig2_example_runs.png` | comparison | One static run per tracker at 57 degrees, listed below. |
| `fig3_static.png` | comparison | All 154 static runs (`metrics.csv`, status `ok`). |
| `fig4_changing_light.png` | comparison, recall | Left and centre: the 42 runs `run_*_dyn90_*` and `run_*_dyn57_*`. Right: the 35 runs `run_*_rec57_*`. |
| `fig5_replication.png` | replication | All 32 runs (`metrics.csv`). |
| `tables.md` | comparison, recall, replication, AEE v2, simulation | The same runs, `stats.csv` for the paired tests, the AEE v2 session and the simulation. |

## Example runs of figure 2

Rule: start duty 0.50, panel B at 57 degrees, energy nearest to the median of the runs of that tracker with that start.

| Tracker | Run |
| --- | --- |
| AEE | `run_20261226_0018_2p_aee_b57_r6` |
| PSO | `run_20261226_0018_2p_pso_b57_r6` |
| Scan&Track | `run_Scan_Track_20261226_0018_2p_scan_b57_r9` |
| Adaptive P&O | `run_Adaptive_P_O_20261226_0018_2p_apo_b57_d050_r5` |
| InCond | `run_20261226_0018_2p_incond_b57_d050_r5` |
| Fuzzy | `run_20261226_0018_2p_fuzzy_b57_d050_r5` |
| P&O | `run_P_O_20261226_0018_2p_po_b57_d050_r8` |

## Read with care

- 100 % is the best point of the sweeps before and after the run. The light drifts, so a run can be above 100 %.
- The rule for the time to 95 % was corrected after the comparison data was seen. The tables use the corrected rule for all trackers.
- In the comparison, local trackers started at duty 0.35, 0.50 and 0.70. The replication shows that the start decides which peak P&O finds.
- Changing light in the comparison has three runs per cell: no test.
- The recall set uses another duty floor (0.05) and shorter steps. Do not compare its panel in figure 4 with the other two.
- The memory test is not significant.
- Changing shade is simulation only.
