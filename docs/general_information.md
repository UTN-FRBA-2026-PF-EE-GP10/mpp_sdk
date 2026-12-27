# General Information

Start here if you are new to the project.

## What this project is

`mpp-sdk` is a Python SDK to **design, compare and deploy MPPT algorithms** for photovoltaic (PV) systems.
It is the base of an Electronics Engineering thesis. The final deliverable is an algorithm that runs on a
microcontroller, validated by the same code that compares it with classic methods.

**The same controller code runs in simulation and on real hardware.** Only the source changes.

## The physical system

```text
  PV panels  ──►  SEPIC converter  ──►  load
   (Luxen + Solartec (DC-DC stage,        (resistor /
    in series)       duty cycle D)         battery)
        ▲                  ▲
        │ V, I             │ PWM duty
        └──────────────────┴──► RP2040 (firmware, Rust)
                                    │ SPI
                                    ▼
                            Host SBC (Python SDK)
```

- **Panels:** a Luxen LN-10P and a Solartec SOL10-36-M (10 W each) in series.
- **SEPIC converter:** the duty cycle $D$ sets the panel operating point.
  The panel MPP voltage can be above or below the load voltage, with the same circuit.
- **RP2040 (Pi Pico):** drives the PWM, reads V and I (INA229 over SPI, plus an INA281 into the on-chip ADC
  as a cross-check), and talks to the host over SPI. It is also the deployment target.
- **Host SBC:** runs the SDK, and the algorithm in hardware-in-the-loop tests.

## The four SDK pillars

| Pillar | Package | Content |
| --- | --- | --- |
| **Models** | `mpp_sdk.models` | Panel I-V models (ideal, pvlib, string) |
| **Converters** | `mpp_sdk.converters` | Power-stage model (`SEPICConverter`) |
| **Algorithms** | `mpp_sdk.algorithms` | MPPT controllers |
| **IO** | `mpp_sdk.io` | `SignalSource` hardware seam |

An algorithm only calls `read() → (V, I)` and `write(D)`. It cannot tell simulation from a real board.

## PV theory

The I-V relation of a panel follows the **single-diode model**:

$$I(V) = I_\text{ph} - I_0\left(e^{V/(n V_t)} - 1\right) - \frac{V + I R_s}{R_{sh}},$$

where $I_\text{ph}$ is the photocurrent, $I_0$ the diode saturation current, $R_s, R_{sh}$ the series and shunt
resistances and $V_t$ the thermal voltage.

- **Short circuit** ($V=0$): $I \approx I_\text{sc}$, proportional to irradiance.
- **Open circuit** ($I=0$): $V = V_\text{oc}$, falls with temperature.
- **Maximum power point (MPP):** the $(V_\text{mp}, I_\text{mp})$ where $P = VI$ peaks.
  MPPT finds and holds it when light and temperature change.

Under uniform light, $P(V)$ has one peak. The peak moves with conditions, so the tracker must be closed loop.

## What pvlib contributes

[`pvlib`](https://pvlib-python.readthedocs.io/) is the usual open library for PV performance modelling.

- It has validated single- and two-diode solvers, temperature and irradiance models, and `bishop88`
  partial shading.
- It has no closed-loop controllers, no time-stepping control simulation and no hardware layer.
- `PvlibPanelModel` wraps it behind `PanelModel`. The De Soto 5-parameter model is fitted from datasheet
  values (Voc, Isc, Vmp, Imp, temperature coefficients).

## Why series (partial shading)

- Two panels in series share one current. A bypass diode conducts when one panel is shaded.
- This gives a **multi-peak** P-V curve.
- Local trackers (P&O, InCond, fuzzy) can stay on a local maximum and lose power.
- A global method (scan-and-track or PSO) is necessary.
- Parallel panels would keep one peak and hide the effect.

Series string label values: $V_\text{oc} = 45.1$ V, $I_\text{sc} = 0.57$ A.
The SEPIC is designed for $\le 40$ V and $\le 1$ A. A cold open string is above 40 V.
Under the lamp it read up to about 43 V. See the
[voltage check](hardware_v1/panel_wiring.md#voltage-check).

## Next steps

- Install and run: see the [README](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/blob/main/README.md).
- Measurement methods and metrics: [methodology.md](methodology.md).
- One page per algorithm: see the Algorithms section of this site.
- Design reasons: [rationale.md](rationale.md).
- Bench work: [measurement_quickstart.md](measurement_quickstart.md) and
  [measurement_procedure.md](measurement_procedure.md).

Comparison scripts (install first with `uv sync --all-extras`):

```bash
uv run harness/compare_static.py              # full sun vs partial shade
uv run harness/animate.py --shade --duty 0.1  # watch the local-maximum trap
uv run harness/compare_cyclic.py              # ranking measurement (chaotic shading)
uv run harness/compare_bank.py                # sim-to-real test-case bank
uv run harness/compare_noise.py               # robustness vs measurement noise
uv run mpp-sdk compare-measured               # grade against your own captured curves in data/curves
uv run mpp-sdk compare-anova                  # two-way ANOVA (needs the stats extra)
uv run mpp-sdk thesis-results                 # thesis figures and tables from data/bench
uv run pytest
```

Every `compare_*` script prints a guide to the metrics before its table.
