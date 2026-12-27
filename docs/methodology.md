# Comparison methodology

How the harness measures MPPT performance, what each number means, and how the results are checked on PLECS
and on the bench.

## One idea behind every metric

At each instant the panel has a best possible power $P_\text{mpp}$: the global maximum of the P-V curve for
the present irradiance and temperature. Every metric compares captured power with it. The reference comes
from the same panel model as the simulation (`TabulatedPanel.mpp()`).

## The harnesses

| Harness | Question | Possible on hardware? |
| --- | --- | --- |
| `compare_cyclic.py` | Which algorithm is better under changing shading? | No (sim-only ranking) |
| `compare_bank.py` | Does the simulation predict reality? | Yes: simple scenarios and one shade cloth |
| `compare_noise.py` | How fast does each algorithm degrade with noise? | Indirectly (fixed noise floor) |
| `compare_rescan.py` | What is the right rescan period? | No (feeds the trigger-policy figure) |
| `compare_seeds.py` | How seed-sensitive is the stochastic tracker? | No |
| `compare_bench_like.py` | What if decisions are faster than the converter settles? | No (model of the bench) |

`compare_bank.py` also has sim-only cases:

- Isolated irradiance ramps (down and up) and noise cases.
- 3 panels at 1000, 600 and 300 W/m2 (3 P-V peaks). Its open-circuit voltage is above the board limit.
- A sample rate table: the same cases with control periods of 0.5, 2, 10 and 100 ms.

A rich seeded schedule is good for ranking but cannot be reproduced with the sun. Bench scenarios must be
simple. `compare_static.py`, `compare_dynamic.py` and `animate.py` are smoke tests and demos.

## The metrics

- **eta energy** $= \sum_k P_k \,/\, \sum_k P_{\text{mpp},k}$ (`metrics.energy_efficiency`): captured energy over
  available energy. Headline number. It is energy-weighted, so failures in deep shade barely show.
  Read it with the trap columns.
- **success / trapped:** how many plateaus ended within 5 % of $P_\text{mpp}$; for trapped ones, the settled
  fraction of available power (mean and worst).
- **re-acquisition:** time from a condition change until power is back inside the 5 % band and stays.
  Local trackers take ~10 ms or never. Global trackers always re-acquire but pay the search time, bounded by
  the rescan period.
- Building blocks in `mpp_sdk.metrics`: `tracking_efficiency`, `final_efficiency`, `settling_time`,
  `steady_state_ripple`, `overshoot`, `trap_depth`. Each harness prints a guide before its table.

## Trigger policy for global trackers

A global search drives the converter across its range and costs energy, so it cannot run all the time.
After it, a local P&O holds the peak. Two mechanisms decide when to search again, from $(V, I)$ only:

1. **Step detector** (`PowerChangeDetector`, on by default): restart when $|\Delta P|/P > 20\,\%$ for
   3 consecutive steps. It arms only after power is stable, so the recovery transient cannot loop.
   It sees steps only.
2. **Periodic backstop** (`rescan_period`): search again every $N$ steps. It catches slow ramps into partial
   shading, at the cost of one search per period (a few percent of energy at 1 s).

On the cyclic schedule, local trackers trap in about half the shaded plateaus, at 44-66 % of available power.
Global trackers cut traps to a handful, with up to ~1 s re-acquisition when only the backstop frees them.
An expected-loss model gives an optimum of $P^\star \approx 1271$ steps. The measured eta is flat from 1000 steps
to backstop off (Scan&Track 94.5 to 94.6 %), so the default of 1000 is a bound on trapped time, not an energy peak.
See [restart policy](algorithms/restart_policy.md).

## Measurement noise

- `NoisySource` adds seeded Gaussian noise to the $(V, I)$ the controller sees. Grading uses true power.
- Noise is a fraction of the hardware full scale (40 V / 1 A).
- Fixed-step P&O decides from the *sign* of the power change. Near the MPP the change is tiny, so noise makes
  it a coin flip (Femia et al. 2005). On this rig the cliff is between 0.25 % and 0.5 % of full scale.
- Global searches keep about 60 % at noise levels that reduce P&O to about 19 %.

## Sim-to-real: three-layer comparison

Closed-loop waveforms from different environments are never compared directly. Each layer isolates one part:

1. **Plant vs plant** (`DynamicSimulatedSource` vs the PLECS switched model): replay the same duty sequence
   open loop into both and compare $V(t), I(t)$. `scripts/export_iv_plecs.py` exports the panel as a lookup
   table.
2. **Controller vs controller** (PLECS C-Script or RP2040 firmware vs Python): replay recorded $(V, I)$ into
   both and compare duties step by step. Deterministic algorithms only.
3. **Closed loop:** run the test-case bank in each environment and compare the metric tables within
   documented tolerances.

`compare_bank.py` writes a $(t, V, I, D)$ CSV per run for layers 1 and 2. On the bench, one shade cloth
(~30 % transmission) gives cover on, cover off and steady shade; the start duty gives the Voc-side trap case.
The reference $P_\text{mpp}$ comes from a calibration duty sweep at the same condition.

## Measured curves

`mpp_sdk.curves` captures I-V sweeps from the curve tracer (the RP2040 sweeps and streams to the Pi).
`MeasuredPanel` implements `PanelModel`, so `mpp-sdk compare-measured` runs the algorithm bank on a real
curve with no algorithm change (`--curves DIR` picks another folder).
Partial-shading cases are then graded on the real P-V shape.
See the [measurement procedure](measurement_procedure.md) for the tilt convention and hardware runs.

## Compare a new tracker on the rig

1. Tune it with the same curves and the same number of trials as the other trackers
   (`scripts/tune_trackers.py`, `data/bench/tuning_20261225/run.sh`). Then freeze it in `BENCH_TUNING`.
2. Before the first run, write down the trackers that you compare, the main metric and the number of passes.
3. Run the new tracker and its rivals in the same session, by passes, in random order.
4. Use at least 6 passes per pair.
5. Use the paired test with the Holm correction. Report the result also when the new tracker loses.

## Assumed numbers

These numbers are for the simulation. The bench has other panels and a 50 Ohm load.

| Quantity | Value | Where |
| --- | --- | --- |
| Control loop | 1 kHz (1 ms per step) | `panel_config.CONTROL_PERIOD_MS`, RP2040 target |
| Input capacitance | 100 uF | `DynamicSimulatedSource` default |
| Load | 10 Ohm resistive | harness scripts |
| Hardware full scale | 40 V / 1 A | `panel_config.V_IN_MAX`, `I_MAX` (PCB limits) |
| Panel string | 2x Hissuma PSF10MONO in series | `panel_config.shaded_string` |
| Shade cloth | ~30 % transmission | `compare_bank.CLOTH_TRANSMISSION` |

## Reproducibility

- Every random part is seeded: schedule, PSO swarm, noise. A rerun gives the same numbers.
- Every paper figure comes from a command.
- Expected run times on a laptop: `compare-seeds` and `tracker_fixes_sim.py` about 5 min, `compare-noise` 3 min,
  `compare-rescan` and `compare-cyclic` 2 min, `compare-bank` and `sensitivity_sim.py` 80 s.
- Stochastic algorithms are reported as mean ± std over 30 seeds (`compare_seeds.py`), never one seed.
