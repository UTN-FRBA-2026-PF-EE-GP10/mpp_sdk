# Comparison methodology

How the harness measures MPPT performance, what each number means, and how
the simulation results will be reproduced on PLECS and on the bench. For
the system overview see `general_information.md`; for design decisions,
`rationale.md`.

## One idea behind every metric

At every instant the panel has a best possible power, $P_\text{mpp}$: the
global maximum of the P-V curve for the current irradiance and
temperature. Every metric compares what the controller actually captured
against that ideal. The reference comes from the same panel model the
simulation runs on (`TabulatedPanel.mpp()`). So the simulated world and
the grading curve are identical, by construction.

## The harnesses and their questions

| Harness | Question | Replicable on hardware? |
| --- | --- | --- |
| `compare_cyclic.py` | Which algorithm is better under realistic, changing shading? | No, and it does not need to be (sim-only ranking) |
| `compare_bank.py` | Does the simulation predict reality? | Yes: simple scenarios and one shade cloth, plus sim-only cases (see below) |
| `compare_noise.py` | How fast does each algorithm degrade with measurement noise? | Indirectly (the bench has a fixed noise floor) |
| `compare_rescan.py` | What is the right rescan period? | No (sim-only, feeds the trigger-policy figure) |
| `compare_seeds.py` | How seed-sensitive is the stochastic tracker? | No (sim-only) |
| `compare_bench_like.py` | What happens when decisions are faster than the converter settles? | No (sim-only model of the bench) |

`compare_bank.py` also has sim-only cases:

- **Isolated ramps** (irradiance down and up) and **noise** cases.
- **3 panels** at 1000, 600 and 300 W/m2 (3 P-V peaks). Its open-circuit voltage is above the board limit.
- **Sample rate** table: the same cases with control periods of 0.5, 2, 10 and 100 ms.

The split matters. A rich, chaotic, seeded schedule is ideal for
*ranking*, but impossible to reproduce with a real sun. Bench scenarios
must stay simple. One experiment cannot do both jobs well.

`compare_static.py`, `compare_dynamic.py` and `animate.py` predate the
methodology and remain as smoke tests and demos.

## The metrics

- **eta energy** $= \sum_k P_k \,/\, \sum_k P_{\text{mpp},k}$: captured
  energy over ideally-available energy across the whole run, with a
  time-varying reference (`metrics.energy_efficiency`). This is the
  headline energy bill. It is *energy-weighted*: deep-shade segments
  offer little energy, so failing them barely dents this number. Always
  read it together with the trap columns.
- **success / trapped**: how many held conditions (plateaus) ended within
  5 % of $P_\text{mpp}$, and for the trapped ones, the settled fraction of
  available power (mean and worst). This is the honest pain number: when
  trapped, the controller delivers X % of what the panel could give.
- **re-acquisition**: time from a condition change until the power returns
  inside the 5 % band and stays there. Local trackers re-acquire in ~10 ms,
  or never (trapped). Global trackers always re-acquire, but pay their
  search time, bounded by the rescan period.
- Building blocks in `mpp_sdk.metrics`: `tracking_efficiency`,
  `final_efficiency`, `settling_time`, `steady_state_ripple`,
  `overshoot`, `trap_depth`. Each harness prints a plain-language guide
  before its table.

## Why global trackers need a trigger policy

A global search (full duty sweep, or a PSO pass) physically drives the
converter across its range. Exploration costs energy, so it cannot run
continuously. After the search, a local P&O holds the found peak. The
open question is *when to search again* - it moves the results more than
the choice of search itself does. Two mechanisms, both on the controller
side and both fed only by $(V, I)$:

1. **Step detector** (`PowerChangeDetector`, on by default): restart when
   $|\Delta P|/P > 20\,\%$ for 3 consecutive control steps. The reference
   follows the power while it stays in band. It arms only once the power
   is stable after a search, so the converter's own recovery transient
   (the input capacitor recharging, panel-current-limited at low
   irradiance) cannot cause a restart loop. It fires on *steps* only.
2. **Periodic backstop** (`rescan_period`): re-search every $N$ tracking
   steps, unconditionally. This covers the step detector's blind spot:
   changes that reshape the curve without moving the tracked power,
   which includes every *slow ramp* into partial shading. Its cost is one
   search per period (a few percent of energy at 1 s). Its benefit is
   bounding the worst-case trapped time to the period.

Measured on the cyclic schedule: local trackers trap in roughly half the
shaded plateaus, at 44-66 % of available power. The configured global
trackers cut traps to a handful, at the price of up to ~1 s
re-acquisition when only the backstop can free them. The deployed period
(1000 steps) is not a guess: an expected-loss model derives an optimum
$P^\star \approx 1035$, which lands on the empirically measured best (eta
peaks at 95.0 % at period 1000). See `algorithms/restart_policy.md` for
the full derivation.

## Measurement noise

Real sense chains are noisy, and clean-sim numbers flatter the simple
methods. `NoisySource` adds seeded Gaussian noise to the $(V, I)$ samples
the controller sees. The plant stays clean; grading uses true power. The
noise is specified as a fraction of the hardware full scale (40 V / 1 A).

Why the cliff happens: fixed-step P&O decides direction from the *sign*
of the power change across a duty perturbation. Near the MPP that change
is tiny. Once per-sample noise exceeds it, the decision is a coin flip
and the tracker random-walks away (the classical step-size design
constraint, Femia et al. 2005). On this rig the cliff sits between
0.25 % and 0.5 % of full scale. Global searches keep a ~60 % floor at
levels that reduce P&O to ~19 %, because each sweep yanks the operating
point back near the peak.

## Sim-to-real: the three-layer comparison

Closed-loop waveforms from different environments are never compared
directly. The claim is split, so a disagreement points at the broken
layer:

1. **Plant vs plant** (validates `DynamicSimulatedSource` against the
   PLECS switched model): replay the *same recorded duty sequence*
   open-loop into both and compare $V(t), I(t)$. The panel enters PLECS
   as a lookup table exported by `scripts/export_iv_plecs.py`, so both
   simulators share the same curve by construction.
2. **Controller vs controller** (validates a port, PLECS C-Script or the
   RP2040 firmware, against the Python reference): replay recorded
   $(V, I)$ traces through both and compare the emitted duty sequences
   step by step. Deterministic algorithms only.
3. **Closed loop**: run the test-case bank in each environment and compare
   the metrics tables within documented tolerances.

`compare_bank.py` dumps a $(t, V, I, D)$ CSV per run, to feed layers 1 and
2. On the bench, the scenarios map to one shade cloth of ~30 %
transmission (cover on, cover off, steady shade), plus the controller's
configured start duty for the Voc-side trap case. The ground truth
$P_\text{mpp}$ comes from a calibration duty sweep with the condition
held - the rig is its own instrument.

## Measured curves: replaying real panel data

`mpp_sdk.curves` captures I-V sweeps from the curve tracer. RP2040
firmware sweeps the bench panel's whole voltage range and streams the
result to the Pi over SPI (see `frontend/README.md` for the web
workbench). `MeasuredPanel` implements the same `PanelModel` interface as
any synthetic model. So the comparison harness (`mpp-sdk
compare-measured`) runs the full algorithm bank against an actual
captured curve, with **zero algorithm changes**. This goes a step past
layer 1's "same curve, both simulators" claim above: it replaces the
panel model with what the panel actually did, not a model of it.

This lets partial-shading scenarios (one panel physically tilted or
shaded relative to the other) be graded against the array's real P-V
shape, instead of an inferred multi-modal curve, before any algorithm is
committed to firmware. See `docs/measurement_procedure.md` for the bench
capture checklist, including the tilt convention and closed-loop hardware
runs (`RunRecord`, `mpp-sdk run-algorithm`).

## The numbers the simulation assumes

| Quantity | Value | Where |
| --- | --- | --- |
| Control loop | 1 kHz (1 ms per step) | `panel_config.CONTROL_PERIOD_MS`, RP2040 target |
| Input capacitance | 100 uF | `DynamicSimulatedSource` default |
| Load | 10 Ohm resistive | harness scripts |
| Hardware full scale | 40 V / 1 A | `panel_config.V_IN_MAX`, `I_MAX` (PCB limits) |
| Panel string | 2x Hissuma PSF10MONO in series | `panel_config.shaded_string` |
| Shade cloth | ~30 % transmission | `compare_bank.CLOTH_TRANSMISSION` |

## Reproducibility

Every stochastic element is seeded: the cyclic schedule, the PSO swarm,
the noise stream. Re-running any harness reproduces its numbers exactly.
Changing a seed is a deliberate, visible act. Every figure in the paper must be
regenerable from a command.
Stochastic algorithms are reported as mean ± std over 30 seeds
(`compare_seeds.py`), never a single seed.
