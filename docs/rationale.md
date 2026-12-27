# Rationale

Why the project is designed this way. How it works: [general information](general_information.md).
What each algorithm does: `docs/algorithms/`.

## Why a control SDK

The Python PV world has a strong **modelling** library (`pvlib`) but no shared **control** library. Most MPPT
comparisons use MATLAB/Simulink, code that is rarely released and metrics that differ per paper.
`mpp-sdk` gives one `MPPTAlgorithm.step(V, I) → D` interface and one comparison harness.

## Why the hardware seam

An algorithm only sees `read() → (V, I)` and `write(D)`. This gives:

1. **Sim-to-real parity.** The same code runs on a simulated panel and on the real SEPIC board.
2. **Independent verification.** Each pillar is tested alone. A test that needs two pillars at once means the
   abstraction leaks. Fix the seam, not the test.
3. **A natural MCU target.** For the Pi, the RP2040 *is* a `SignalSource`.

## Why SEPIC

- A SEPIC steps the panel voltage **up or down** with no change in topology.
- The panel MPP voltage can be on either side of the load voltage.
- The reflected input resistance $R_\text{eff}(D) = R_\text{load}\left(\tfrac{1-D}{D}\right)^2$ is monotonic in $D$,
  so each duty gives one operating point.

### Continuous vs discontinuous conduction (CCM/DCM)

In ideal CCM, $V_\text{out} = V_\text{in} \cdot \frac{D}{1-D}$. At light load the bench converter runs in DCM:
the inductor current falls to zero in each cycle and the output goes above the ideal ratio.

Measured at bring-up with $D = 0.5$ and $V_\text{in} = 3.3$ V:

| Load | $V_\text{out}$ | Regime |
| --- | --- | --- |
| 10 Ω | ~3.3 V | ideal CCM |
| 10 kΩ | ~6.0 V | DCM boost |
| open | ~7.0 V | DCM ceiling |

### Firmware operating modes

The RP2040 firmware has two modes (`FIRMWARE_MODE`):

- **`MppTracker`:** the RP2040 is a hardware I/O proxy. The host reads $(V, I)$ and commands $D$ over SPI.
  A link watchdog sets $D = 0$ if SPI stops for more than 500 ms.
- **`PowerSupply`:** an autonomous bench supply. It regulates $V_\text{out}$ to `POWER_SUPPLY_VOUT_MV` (5 V)
  from the on-chip ADC (`MEAS_ADC_VOUT_MV`) and keeps running if SPI drops.

See the
[firmware README, "Operating Modes"](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/blob/main/firmware/pipico_board/README.md#operating-modes).

## Why these algorithms, in this order

1. **P&O:** the baseline of every MPPT paper. Small state, easy to port.
2. **Incremental Conductance:** an explicit at-the-MPP test reduces steady-state oscillation.
3. **Fuzzy logic:** a *local* tracker with a graded step. It eases the speed/oscillation trade-off without a
   panel model. It is **not** global.
4. **Scan-and-track** and **PSO:** **global** methods for partial shading. Scan-and-track is deterministic and
   easy to bound in RAM, so it is the main candidate for the MCU port. PSO is the popular alternative.

Each algorithm needs an earlier one to compare against.

## Why a dynamic source

A static simulation jumps to the operating point. To see settling time, overshoot and oscillation, the
source models the SEPIC input capacitor:

$$C\frac{dV}{dt} = I_\text{panel}(V) - \frac{V}{R_\text{eff}(D)}.$$

`DynamicSimulatedSource` integrates this each step. It has no switching ripple. `data/plecs/` has a switching
model with P&O, but its results were not compared with the SDK or the board, so it validates nothing yet.

## Why a restart policy

After a global search, the local stage is blind to new peaks, so something must decide when to search again.

- A step detector on $|\Delta P|/P$ for abrupt changes.
- A periodic re-search for what the detector cannot see (slow ramps, power-preserving peak moves).

With $(V, I)$ at one point, a gradual curve change is invisible, so a bounded-cost backstop is the right tool.
Both need only a few scalars. See [methodology](methodology.md).

## Why noise lives in a source wrapper

Noise belongs to the acquisition chain. `NoisySource` wraps any `SignalSource` and perturbs only what the
controller *sees*. Noise level is an explicit, seeded parameter. It also checks the bench: measure the real
sense sigma, run the harness at that level, and the simulated loss should bracket the measured one.

## Why curves and runs record their source

A replayed or simulated record looks like a real one in JSON. `CurveRecord.source` is `hardware`,
`firmware-replay`, `simulated` or `unknown`. `RunRecord.source` is `hardware`, `simulated` or `unknown`.
The web server sets it and never takes it from a client request.

## Why tabulated panels

`PvString` solves a nested bisection through pvlib, too slow for thousands of calls. `TabulatedPanel` samples
the curve once and interpolates. The physics the algorithm sees does not change.

## Use of AI

LLM assistance is used on purpose, with rules in the README ("On the use of AI"). Every change is reviewed and
tested by a person, who is accountable. This leaves the team's hours for hardware design, analysis and tests.
