<!-- written by scripts/shade_sim.py: do not edit by hand -->
<!-- markdownlint-disable MD013 -->

# Shade cases in simulation

These are simulations, not bench runs. The bench cannot change the shade during a run.

Remake the figures, the CSV and this page:

```sh
uv run python scripts/shade_sim.py
```

Data: `data/bench/two_panels_50R_20261226_comparison`. Every run: [shade_sim.csv](shade_sim.csv).
Trackers use the frozen `BENCH_TUNING` of `harness/common.py`. Noise seeds: 0 to 4.
Local trackers start at duty 0.35, 0.50 and 0.70. Global trackers start at 0.50.

- **Energy**: energy of the whole run against a perfect tracker.
- **Kept**: mean power of the last 30% of a segment, against the best power.
- **Hits**: runs that keep at least 95% of the best power.

## Changing shade

Four segments of 12 s: panel B at 90, 57, 90 and 57 degrees.
Each segment is one measured sweep of the two panels in series (the first static sweep of its block).

- B90: one peak, 2.98 W at 32.4 V.
- B57: two peaks, 1.38 W at 15.2 V and 1.64 W at 33.8 V.

![Power of each tracker while the shade changes](shade_sim_changing.png)

| Tracker | Runs | Energy [%] | Kept 1: B90 [%] (hits) | Kept 2: B57 [%] (hits) | Kept 3: B90 [%] (hits) | Kept 4: B57 [%] (hits) |
|---|---|---|---|---|---|---|
| P&O | 15 | 89.8 | 96.5 (15/15) | 94.9 (8/15) | 96.2 (15/15) | 94.9 (7/15) |
| Adaptive P&O | 15 | 91.4 | 97.2 (15/15) | 92.6 (0/15) | 97.2 (15/15) | 91.8 (1/15) |
| InCond | 15 | 89.9 | 96.5 (15/15) | 95.3 (8/15) | 96.4 (15/15) | 95.1 (8/15) |
| Fuzzy | 15 | 90.2 | 96.6 (15/15) | 94.3 (10/15) | 96.4 (15/15) | 95.4 (12/15) |
| Scan&Track | 5 | 87.8 | 97.8 (5/5) | 82.2 (0/5) | 97.8 (5/5) | 84.8 (0/5) |
| PSO | 5 | 92.1 | 98.0 (5/5) | 96.8 (4/5) | 97.3 (5/5) | 93.9 (4/5) |
| AEE | 5 | 92.1 | 97.9 (5/5) | 97.8 (5/5) | 98.1 (5/5) | 98.3 (5/5) |

## Low-voltage peak is the best

No curve of the session has its best point at low voltage, so this curve is **made**.
The voltage of the 90 degree sweep is halved to get one half panel.
Two half panels are put in series. The second one gets 30% of the current.
Best points: 1.43 W at 15.5 V (best), 0.98 W at 35.1 V. Run length: 15 s.

![Power of each tracker on the made curve](shade_sim_low_peak.png)

| Tracker | Runs | Energy [%] | Kept 1: made [%] (hits) |
|---|---|---|---|
| P&O | 15 | 87.3 | 96.7 (14/15) |
| Adaptive P&O | 15 | 90.0 | 95.0 (14/15) |
| InCond | 15 | 87.4 | 96.8 (15/15) |
| Fuzzy | 15 | 88.0 | 97.1 (15/15) |
| Scan&Track | 5 | 91.7 | 96.8 (4/5) |
| PSO | 5 | 90.8 | 97.3 (5/5) |
| AEE | 5 | 88.3 | 90.7 (3/5) |

## Assumptions and limits

- A shade change is an instant switch between two measured curves. No curve between them is made up.
  A real shadow moves gradually, and this does not show that.
- The shade is a tilt of panel B (less light on it), not an object that covers cells.
- The best point of both measured curves is at high voltage. The changing case moves the peaks,
  but the best one does not jump to low voltage.
- The made curve assumes two identical panels that share the voltage equally. The real panels are
  different models. It also assumes that current scales with light, that Voc does not change,
  and an ideal bypass diode of 0.7 V.
- Plant: ideal SEPIC with a 26.3 Ohm load seen by the converter, 105 ms per step,
  a first-order lag of 50 or 100 ms and sensor noise. These values come from `scripts/tune_trackers.py`.
  The bench load was 50 Ohm; the lower value was fitted to bench runs.
- The tuner also makes shaded curves with the same half-panel method. So the low-voltage case
  is not a fully independent test of the frozen settings.
- Temperature is not modelled. The lamp watts are not comparable with sunlight.
