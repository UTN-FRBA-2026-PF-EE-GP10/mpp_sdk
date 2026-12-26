<!-- written by scripts/shade_sim.py: do not edit by hand -->
<!-- markdownlint-disable MD013 -->

# Shade cases in simulation

These are simulations, not bench runs. The bench cannot change the shade during a run.

Remake the figures, the CSV and this page:

```sh
uv run python scripts/shade_sim.py
```

Data: `data/bench/two_panels_50R_20261226_comparison`.
Every run of the three cases: [shade_sim.csv](shade_sim.csv).
Trackers use the frozen `BENCH_TUNING` of `harness/common.py`. Noise seeds: 0 to 4.
In the changing cases local trackers start at duty 0.35, 0.50 and 0.70.
Global trackers always start at 0.50.

- **Energy**: energy of the whole run against a perfect tracker.
- **Kept**: mean power of the last 30% of a segment, against the best power.
  It includes the loss from ripple.
- **Hits**: runs whose mean voltage in that window is on the side of the best peak.
  A curve with one peak has no hit count.

## Load of the plant

The load that the converter shows is not constant. It comes from the bench runs:
`R = V/I * (D/(1-D))^2`, median per duty bin, linear between the points.
Only the 90 degree static runs are used, so the 57 degree runs can check the result.

| Duty | 0.100 | 0.110 | 0.158 | 0.178 | 0.206 | 0.219 | 0.232 | 0.280 | 0.320 | 0.373 | 0.425 | 0.474 | 0.520 | 0.575 | 0.648 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Ohm | 10.3 | 12.1 | 19.2 | 21.6 | 24.8 | 26.1 | 27.5 | 30.3 | 32.9 | 35.7 | 38.1 | 39.9 | 41.6 | 43.6 | 45.9 |

## Check against the bench

Static run, panel B at 57 degrees. Median of the power kept, and hits.
The last column uses a constant load of 26.3 Ohm.
The bench values use the power available at the time of each run.

| Tracker | Bench kept [%] (hits) | Sim, fitted load | Sim, constant load |
|---|---|---|---|
| P&O | 82.5 (0/11) | 82.9 (1/15) | 82.4 (0/15) |
| Adaptive P&O | 83.2 (0/11) | 82.6 (4/15) | 82.5 (5/15) |
| InCond | 82.7 (0/11) | 83.0 (1/15) | 82.4 (0/15) |
| Fuzzy | 82.3 (0/11) | 82.8 (3/15) | 82.2 (1/15) |
| Scan&Track | 99.6 (11/11) | 98.7 (5/5) | 82.7 (0/5) |
| PSO | 99.4 (11/11) | 98.3 (4/5) | 97.6 (5/5) |
| AEE | 100.6 (11/11) | 99.3 (5/5) | 97.7 (5/5) |

The frozen settings were tuned with the constant load, not with the fitted one.

## Changing shade

Four segments of 12 s. Each segment is one measured sweep of the two
panels in series (the first static sweep of its block). The order matters, so both are shown.

- B90: one peak, 2.98 W at 32.4 V.
- B57: two peaks, 1.38 W at 15.2 V and 1.64 W at 33.8 V.

### Clear first: panel B at 90, 57, 90, 57 degrees

![Power of each tracker, clear first](shade_sim_changing.png)

| Tracker | Runs | Energy [%] | Kept 1: B90 [%] (hits) | Kept 2: B57 [%] (hits) | Kept 3: B90 [%] (hits) | Kept 4: B57 [%] (hits) |
|---|---|---|---|---|---|---|
| P&O | 15 | 91.3 | 97.7 | 97.4 (15/15) | 97.5 | 97.5 (15/15) |
| Adaptive P&O | 15 | 92.5 | 98.2 | 97.8 (15/15) | 98.4 | 97.6 (15/15) |
| InCond | 15 | 91.3 | 97.7 | 97.8 (15/15) | 97.7 | 97.7 (15/15) |
| Fuzzy | 15 | 91.7 | 98.0 | 97.9 (15/15) | 97.9 | 98.1 (15/15) |
| Scan&Track | 5 | 91.5 | 98.0 | 98.3 (5/5) | 98.1 | 94.9 (4/5) |
| PSO | 5 | 93.5 | 98.2 | 98.5 (5/5) | 98.6 | 99.1 (5/5) |
| AEE | 5 | 89.9 | 98.7 | 99.1 (5/5) | 92.6 | 98.9 (5/5) |

### Shaded first: panel B at 57, 90, 57, 90 degrees

![Power of each tracker, shaded first](shade_sim_reversed.png)

| Tracker | Runs | Energy [%] | Kept 1: B57 [%] (hits) | Kept 2: B90 [%] (hits) | Kept 3: B57 [%] (hits) | Kept 4: B90 [%] (hits) |
|---|---|---|---|---|---|---|
| P&O | 15 | 91.7 | 83.5 (1/15) | 97.6 | 97.6 (15/15) | 97.5 |
| Adaptive P&O | 15 | 91.8 | 85.3 (4/15) | 98.2 | 97.4 (15/15) | 98.5 |
| InCond | 15 | 91.7 | 83.5 (1/15) | 97.7 | 97.5 (15/15) | 97.5 |
| Fuzzy | 15 | 91.9 | 84.0 (3/15) | 97.8 | 98.0 (15/15) | 97.8 |
| Scan&Track | 5 | 90.3 | 98.3 (5/5) | 98.3 | 97.8 (5/5) | 97.8 |
| PSO | 5 | 90.4 | 95.4 (4/5) | 98.5 | 98.6 (5/5) | 98.5 |
| AEE | 5 | 82.7 | 98.7 (5/5) | 81.3 | 98.9 (5/5) | 86.2 |

## Low-voltage peak is the best

No curve of the session has its best point at low voltage, so this curve is **made**.
The voltage of the 90 degree sweep is halved to get one half panel.
Two half panels are put in series. The second one gets 30% of the current.
Best points: 1.43 W at 15.5 V (best), 0.98 W at 35.1 V.
Run length: 15 s. Local trackers start at duty 0.10, 0.12, 0.35, 0.50, 0.70.

![Power of each tracker on the made curve](shade_sim_low_peak.png)

| Tracker | Runs | Energy [%] | Kept 1: made [%] (hits) |
|---|---|---|---|
| P&O | 25 | 74.0 | 79.1 (15/25) |
| Adaptive P&O | 25 | 73.9 | 76.4 (15/25) |
| InCond | 25 | 74.0 | 79.1 (15/25) |
| Fuzzy | 25 | 74.2 | 78.6 (15/25) |
| Scan&Track | 5 | 83.9 | 87.2 (4/5) |
| PSO | 5 | 89.1 | 94.9 (5/5) |
| AEE | 5 | 81.7 | 80.1 (5/5) |

## Assumptions and limits

- A shade change is an instant switch between two measured curves. No curve between them is made up.
  A real shadow moves gradually, and this does not show that.
- The shade is a tilt of panel B (less light on it), not an object that covers cells.
- The best point of both measured curves is at high voltage. The changing cases move the peaks,
  but the best one does not jump to low voltage.
- The made curve assumes two identical panels that share the voltage equally. The real panels are
  different models. It also assumes that current scales with light, that Voc does not change,
  and an ideal bypass diode of 0.7 V.
- Plant: ideal SEPIC with the fitted load, 105 ms per step,
  a first-order lag of 50 or 100 ms and sensor noise (from `scripts/tune_trackers.py`).
- The load depends only on the duty here. On the bench it can also depend on the power.
- The tuner also makes shaded curves with the same half-panel method. So the low-voltage case
  is not a fully independent test of the frozen settings.
- Temperature is not modelled. The lamp watts are not comparable with sunlight.
- Differences of a few percent between the global trackers are within the model
  uncertainty. For AEE it is more: with the load scaled by 0.9 to 1.1 it gets
  84 to 90 % of the energy (clear first),
  and keeps 69 to 80 % in the low-voltage case.
- The load fit has no points between duty 0.110 and 0.158.

## Why AEE is weak in some cases

The main measured cause is the small `track_step` (0.0056) with sensor noise.
In a trace, AEE started no new search when the light rose: P&O walked to the new peak.
A lower `restart_threshold` alone did not fix the result.
Measured in this simulation (AEE, mean energy of the seeds):

| Case | Frozen settings | `track_step` 0.0112 | `restart_threshold` 0.15 | No sensor noise |
|---|---|---|---|---|
| Low-voltage peak | 81.7 | 93.2 | 81.7 | 95.4 |
| Shaded first | 82.7 | 94.1 | 83.6 | - |

These are checks only. The frozen settings are unchanged.
