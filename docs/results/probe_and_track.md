# Probe&Track: a three-point probe, then P&O

**Simulation only. Probe&Track did not run on any converter.**

## Hypothesis

Written before the code and before any run. Do not edit this section.

**What fails today.** On the two-peak bench runs, the local trackers stopped on a lower peak and the three global
trackers did not ([comparison data](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/tree/main/data/bench/two_panels_50R_20261226_comparison)).
A P&O run from the right start duty was as good as the global trackers
([replication](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/tree/main/data/bench/two_panels_50R_20261226_replication)).
So on the bench, global search bought independence from the start duty.

**The change.** Probe three fixed duties (0.15, 0.35, 0.55), keep the best one, then run fixed-step P&O from it.
Probe again when the power changes by more than 30 % for 2 steps. This gets most of the gain of a global search
with fewer steps and less state than Scan&Track or PSO.

**The expected failure.** It fails when the best peak sits in a basin that no probe falls in.

**Numbers that must move.** Test set of `scripts/tune_trackers.py`, tuned settings, same budget as the published
trackers. "Energy" is the mean fraction of the maximum power. G is the mean energy of Scan&Track and PSO.

1. `(Probe&Track - P&O) >= 0.75 * (G - P&O)`. This is what "most of the gain" means. If not, reject the idea.
2. A first search takes fewer control steps than with Scan&Track or PSO.
3. Where no probe is in the basin of the best peak, it ends below 95 % of the best power.

**Prior work.** This is not new. Two-stage trackers (coarse samples, then P&O) are common. [Patel and Agarwal (2008)](https://doi.org/10.1109/tie.2008.917118)
step through voltages near multiples of 0.8 Voc.
[Ishaque and Salam (2013)](https://doi.org/10.1109/tie.2012.2200223) start a deterministic PSO from fixed duty
positions. Only the records of these two were checked, not their text. A published
[accelerated PSO with P&O](https://doi.org/10.3390/en12040623) starts its particles at duties 0.2, 0.5 and 0.8.

**Control arm.** P&O is the same tracker without the probe.

## Result

**Simulation only. Probe&Track did not run on any converter.** The three predictions held. The mechanism is weaker
than the numbers say, and there is a second way to lose that the hypothesis did not predict.

| Prediction | Result | Held |
| --- | --- | --- |
| 1. `(Probe&Track - P&O) >= 0.75 * (G - P&O)` | 88.2 - 78.7 = 9.5 points, needed 5.4 (G = 85.95) | yes |
| 2. Fewer steps in the first search | 7 steps, Scan&Track 11, PSO 19, AEE 11 to 13 | yes |
| 3. Below 95 % where no probe is in the best basin | 77.4 % (one case) | yes |

The smaller state holds by design: Scan&Track stores a power for each grid point and PSO stores its particles.
Probe&Track stores one best point.

## Tuned scores

Command, with the same curves, budget (240 trials), noise and seeds as the
[published run](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/blob/main/data/bench/tuning_20261225/GUIDE.md).
It does not touch the published files.

```sh
sh data/bench/tuning_20261225/run.sh --only "Probe&Track" "P&O" "Scan&Track" "PSO" \
  --out docs/results/probe_and_track_tuned.json
```

Test set, tuned settings, percent of the maximum power. The P&O, Scan&Track and PSO rows came out equal to the
published ones. The AEE row is the published one
([log](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/blob/main/data/bench/tuning_20261225/tune.log)).

| Tracker | Energy | End | Worst end | Steady |
| --- | --- | --- | --- | --- |
| P&O | 78.7 | 90.6 | 62.0 | 94.3 |
| Scan&Track | 83.9 | 89.1 | 72.4 | 95.9 |
| PSO | 88.0 | 94.6 | 76.0 | 96.4 |
| AEE | 89.3 | 96.4 | 89.7 | 96.9 |
| **Probe&Track** | **88.2** | **94.3** | **74.5** | **96.6** |

Frozen settings: `track_step` 0.0069, `restart_threshold` 0.3, `restart_samples` 2. The probe duties are part of the
design and were not tuned. So Probe&Track searched a smaller space than the others with the same number of trials.

## Where it loses

```sh
PYTHONPATH=. uv run python scripts/probe_basins.py
```

Static light, frozen settings, fixed 26.3 ohm load, percent of the maximum power at the end of 15 s.
`shade F` is the two-panel curve with half of it at F of the light. "P&O" is the mean of the starts 0.35, 0.5
and 0.7. The last column is a control that was added **after** the results: P&O that starts on the first probe.
These are selected rows. The script prints all of them.

| Case | Best D | Probes | P&O | Scan&Track | PSO | AEE | Probe&Track | P&O from 0.15 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| sweep b90, 20261225-0156 | 0.21 | found | 95.2 | 97.3 | 97.5 | 97.5 | 98.2 | 95.6 |
| lamp 0.35 | 0.16 | found | 94.4 | 96.3 | 96.7 | 97.8 | 96.7 | 94.3 |
| lamp 0.25 | 0.13 | found | 91.3 | 94.8 | 96.6 | 95.8 | 96.4 | 87.7 |
| ref57 lamp 0.59 | 0.16 | found | 78.3 | 79.4 | 93.6 | 94.9 | 94.5 | 94.3 |
| ref57 lamp 0.35 | 0.13 | found | 78.3 | 92.4 | 94.0 | 96.1 | 94.8 | 91.5 |
| ref57 lamp 0.25 | 0.10 | no probe in the basin | 74.8 | 92.9 | 83.6 | 91.9 | 77.4 | 79.3 |
| shade 0.15 to 0.3 | 0.28 | found | 96.1 | 92.5 | 97.4 to 97.9 | 96.5 | 95.0 | 40.6 to 63.7 |
| shade 0.35 | 0.28 | a probe in it, another reads more | 96.1 | 92.5 | 87.8 | 96.5 | 75.0 | 72.2 |
| shade 0.4 | 0.28 | a probe in it, another reads more | 96.1 | 92.5 | 92.6 | 96.6 | 87.2 | 82.0 |
| shade 0.55 | 0.17 | found | 78.1 | 75.2 | 95.4 | 95.6 | 95.7 | 94.1 |
| shade 0.7 | 0.19 | found | 84.1 | 93.4 | 96.6 | 95.8 | 96.1 | 94.2 |

- **No probe in the basin** (predicted). The best duty is at the lower duty limit, 0.10.
- **A probe in the basin, but another probe reads more** (not predicted). The probe in the best basin is on a flank
  of the hill. A probe near the top of a lower hill wins, and P&O climbs the lower hill.
- **The test curves are a weak test of the idea.** The best duty of every one is between 0.10 and 0.28, so the probe
  0.15 does most of the work. P&O that starts at 0.15 is within 4 points of Probe&Track on five of the six static
  test curves. The other probes matter when the best peak moves: on `shade 0.15` to `0.3`, P&O from 0.15 loses and
  Probe&Track does not.
- **The invariant tests agree.** In `tests/test_tracker_invariants.py`, one made-up shade curve has its best peak
  where no probe reaches it. Probe&Track ends near 70 % of the peak there, from every start.

## Shade cases

```sh
uv run python scripts/shade_sim.py --out-dir /tmp/shade
```

Frozen settings, fitted load that changes with duty, five seeds. Energy in percent of the maximum.
The cases are explained in [shade_sim.md](shade_sim.md).

| Tracker | Clear first | Shaded first | Low-voltage peak is best |
| --- | --- | --- | --- |
| P&O | 91.3 | 91.7 | 74.0 |
| Adaptive P&O | 92.5 | 91.8 | 73.9 |
| InCond | 91.3 | 91.7 | 74.0 |
| Fuzzy | 91.7 | 91.9 | 74.2 |
| Scan&Track | 91.5 | 90.3 | 83.9 |
| PSO | 93.5 | 90.4 | 89.1 |
| AEE | 89.9 | 82.7 | 81.7 |
| **Probe&Track** | **89.7** | **92.1** | **90.3** |

It is last when the light starts clear, first by 0.2 points when it starts shaded, and first by 1.2 points when the
low-voltage peak is best.

## Limits

- No bench run. A bench plan is not written. Bench results were not used to tune it.
- The hypothesis came from bench observations. The test curves come from the same bench and lamp.
- The tuning load is fixed at 26.3 ohm. The bench load goes from about 10 to 46 ohm.
- The probe duties suit this pair of panels and this load range. With another load, the same duty is another voltage.

## Checks

- `quint/mppt/probe_and_track.qnt` holds the duty limit, search length, state size and no-restart invariants in
  simulation. See [Model checking](../quint.md) for the bounded proof.
- `firmware/mppt-probe` replays Python and Quint traces and returns the same duties. It did not run on a Pico.
