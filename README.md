<div align="center">

# <img src="docs/assets/banner.svg" alt="mpp-sdk" width="480">

[![Hardware preview](https://img.shields.io/badge/hardware-open%20in%20KiCanvas-2b6cb0?logo=kicad&logoColor=white)](https://kicanvas.org/?github=https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/tree/main/hardware)

</div>

A Python SDK to design, compare and deploy **Maximum Power Point Tracking** (MPPT) algorithms for
photovoltaic systems. The same controller code runs in simulation and on a real SEPIC converter.

- Rules for contributors: [`AGENTS.md`](./AGENTS.md).
- Overview and theory: [`docs/general_information.md`](docs/general_information.md).
- Design reasons: [`docs/rationale.md`](docs/rationale.md).

## Why

pvlib gives panel physics but no shared **control** library. Most MPPT comparisons use MATLAB or Simulink code
that is rarely released [Subudhi & Pradhan 2013]. `mpp-sdk` adds:

1. **One interface.** `MPPTAlgorithm.step(V, I) -> D`. A new controller is one class ([how to add it](docs/adding_a_tracker.md)).
2. **A hardware seam.** `SignalSource` runs the same algorithm on a `SimulatedSource` or on a real board.
3. **An MCU target.** A Pi Pico (RP2040) drives the power stage and talks to the host over SPI.
4. **A reproducible harness.** Dynamic irradiance profiles, shared metrics and figures made from code.

The thesis deliverable is an algorithm that fits a Pico-class chip. This favours fixed-step, small-state methods.

`mpp-sdk` complements [`pvlib-python`](https://pvlib-python.readthedocs.io/):

- pvlib owns solar resource, irradiance and panel physics, including the `bishop88` partial-shading solver
  [Anderson et al. 2023]. It returns the MPP. It has no closed-loop controllers.
- `mpp-sdk` owns the controllers, the SEPIC model, the `SignalSource` seam and the harness.
- `PvlibPanelModel` puts any pvlib model in the same pipeline.

## Installation

The package is not on PyPI. Install it from GitHub:

```bash
# panel models, SEPIC, algorithms, SimulatedSource
uv add "mpp-sdk @ git+https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk"
# PvlibPanelModel
uv add "mpp-sdk[pvlib] @ git+https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk"
# SpiMcuSource (SPI)
uv add "mpp-sdk[hardware] @ git+https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk"
# curve-tracer web backend
uv add "mpp-sdk[web] @ git+https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk"
# statsmodels, for compare-anova
uv add "mpp-sdk[stats] @ git+https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk"
# everything
uv add "mpp-sdk[all] @ git+https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk"
```

```python
import mpp_sdk

panel = mpp_sdk.IdealSingleDiode()
conv = mpp_sdk.SEPICConverter()
src = mpp_sdk.SimulatedSource(panel, conv, load_resistance=10.0)
ctl = mpp_sdk.PerturbAndObserve(initial_duty=src.duty, min_duty=0.1, max_duty=0.9)

for _ in range(500):
    v, i = src.read()
    src.write(ctl.step(v, i))
```

## Quickstart (development)

```bash
git clone https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk.git
cd mpp_sdk
uv sync
uv run main.py
uv run pytest            # tests that need an extra are skipped; add --all-extras to run all
```

This runs P&O on the ideal panel model and plots the I-V and P-V curves, the MPP and the trajectory.

One dispatcher reaches the main scripts in `harness/`, `examples/` and `scripts/`.
The `compare-*` scripts need `uv sync --all-extras`:

```bash
uv sync --all-extras
uv run mpp-sdk --help              # list every script
uv run mpp-sdk compare-dynamic     # harness/compare_dynamic.py
uv run mpp-sdk animate --shade     # extra flags go to the script
```

Each script also runs directly, for example `uv run harness/compare_dynamic.py`.

### Web workbench

A React frontend and a FastAPI backend to capture, browse and replay real I-V curves.
See [`frontend/README.md`](frontend/README.md). Try it without hardware:

```bash
uv sync --extra web
uv run mpp-sdk curve-tracer-web --demo   # in the UI, pick "Demo" for runs: without a board only simulated runs work
# open http://localhost:8000/
```

The demo server listens on this machine only. To try a full session fast, put `MPP_DEMO_TIME_SCALE=0.02`
before the command.

Export a committed bench set without hardware:

```bash
uv run mpp-sdk session-export --from-dir data/bench/two_panels_50R_20261226_comparison --out /tmp/export
```

With a Raspberry Pi and RP2040 board, add `--extra hardware` and drop `--demo`. The server then listens on the
network, has no login and can switch the lamp. Keep it on the bench network.
See [`docs/pi_setup.md`](docs/pi_setup.md) and [`docs/measurement_quickstart.md`](docs/measurement_quickstart.md).

### Closed-loop runs

This needs real hardware (`--extra hardware`). It sweeps a reference curve, runs the algorithm on the board
and records `(t, V, I, D)`. It uses the default settings of each algorithm, not the tuned
settings of the workbench (`BENCH_TUNING`), so do not compare the two:

```bash
uv run mpp-sdk run-algorithm --algorithm "P&O" --duration-s 10 --label bench-check
uv run mpp-sdk plot-run
```

## Layout

```text
mpp_sdk/
├── models/         # Panel I-V models (ideal, pvlib, string, tabulated, measured)
├── converters/     # Power-stage models (SEPICConverter)
├── algorithms/     # MPPT controllers (P&O, adaptive P&O, InCond, fuzzy, scan, PSO, AEE, probe)
├── io/             # SignalSource: simulated, dynamic, noisy, bench-like, SPI to the Pico
├── curves/         # Captured I-V curves (CurveRecord, feeds MeasuredPanel)
├── runs/           # Captured closed-loop runs (RunRecord)
├── reports/        # PDF session report (LaTeX)
├── sessions/       # Bench session checklists and templates
├── panels/         # Panel model library (label values)
├── metrics.py      # Comparison metrics
├── nonparametric.py # Paired rank tests (Friedman, Wilcoxon, Holm)
└── visualization.py

examples/           # Small demos
harness/            # Comparison scripts (static, dynamic, live, cyclic ranking, sim-to-real bank)
scripts/            # Bench tools and the workbench server (FastAPI)
frontend/           # Workbench UI (React); its build is committed to scripts/curve_tracer_web/
firmware/           # RP2040 and ESP32-C3 dimmer firmware (Rust), shared crates, host-tested checks
hardware/           # KiCad board; hardware/dimmer/ is the lamp dimmer board
design_sepic/       # SEPIC design script and LTspice simulation
quint/              # Formal models of the trackers
tests/              # Python tests
data/               # Bench data (see data/README.md)
docs/               # Documentation
```

The control variable is the SEPIC **duty cycle**. The measured values are panel **voltage** and **current**.
Panel models may use temperature, irradiance or a measured curve. The controller never sees them.

## Status

- **Shipped:** panel models (ideal, pvlib, string, measured), eight algorithms, the harness, the curve tracer,
  the web workbench, and the Pi + Pico firmware.
- **On hardware:** curves are good. Seven trackers ran in closed loop and were compared
  (data in `data/bench/two_panels_50R_20261226_comparison`). AEE v2 also ran. Probe&Track was added later and
  did not run on the bench.
- **Open:** a comparison with the tracker on the Pico. AEE ran there once, for 20 s
  (`data/bench/aee_on_pico_20261227`). The comparison data ran it on the Pi.

## Context

This SDK supports an Electronics Engineering thesis on MPPT algorithm comparison.
The thesis and paper drafts are in a private repository of the team.
**Each part must work and be verified in isolation** before integration
(see [`AGENTS.md`](./AGENTS.md), "Definition of done").

The MIT licence (see [`LICENSE`](./LICENSE)) covers redistribution. It is not a warranty.
If you connect this code to real hardware, you are responsible for electrical safety and for checking
the code against your own measurements.

## On the use of AI

The project uses LLMs (Claude, ChatGPT, Copilot) as a deliberate choice.
The thesis has no external funding and the team has limited hours. Rules:

- **Disclose.** The thesis names the LLMs and the tasks.
- **Verify.** A person reads and tests every LLM-assisted change.
- **Cite.** A reproduced algorithm or formula cites its primary source.
- **Author.** A person authors and owns every commit.
- **Data.** Measured data comes from the bench. An LLM does not write or edit it.
- **Check.** An LLM can draft text and analysis. The authors check the numbers,
  claims and conclusions before they submit or publish them.

## References

Working set of cited sources.

### Reference Python framework

- **[Anderson et al. 2023]** Anderson, K. S., Hansen, C. W., Holmgren,
  W. F., Jensen, A. R., Mikofski, M. A., & Driesse, A. (2023). *pvlib
  python: 2023 project update.* Journal of Open Source Software,
  **8**(92), 5994. <https://doi.org/10.21105/joss.05994>
- **[Holmgren et al. 2018]** Holmgren, W. F., Hansen, C. W., & Mikofski,
  M. A. (2018). *pvlib python: a python package for modeling solar
  energy systems.* Journal of Open Source Software, **3**(29), 884.
  <https://doi.org/10.21105/joss.00884>

### Panel modelling

- **[De Soto et al. 2006]** De Soto, W., Klein, S. A., & Beckman, W. A.
  (2006). *Improvement and validation of a model for photovoltaic array
  performance.* Solar Energy, **80**(1), 78-88. (Single-diode model
  parameter extraction.)

### MPPT algorithm reviews and canonical methods

- **[Andriniriniaimalaza et al. 2025]** Andriniriniaimalaza, F. P., Murad,
  N. M., Balan, G., Bilal, H., Randriatefison, N., Khoodaruth, A.,
  Andrianirina, C. B., & Ravelo, B. (2025). *Hybrid Fuzzy Logic and
  Shading-Aware Particle Swarm Optimization for Dynamic Photovoltaic
  Shading Faults Mitigation.* arXiv. <https://doi.org/10.48550/arXiv.2512.08419>
- **[Subudhi & Pradhan 2013]** Subudhi, B., & Pradhan, R. (2013). *A
  comparative study on maximum power point tracking techniques for
  photovoltaic power systems.* IEEE Transactions on Sustainable Energy,
  **4**(1), 89-98.
- **[Hussein et al. 1995]** Hussein, K. H., Muta, I., Hoshino, T., &
  Osakada, M. (1995). *Maximum photovoltaic power tracking: an
  algorithm for rapidly changing atmospheric conditions.* IEE
  Proceedings - Generation, Transmission and Distribution, **142**(1),
  59-64. (Incremental Conductance reference implementation.)
- **[Femia et al. 2005]** Femia, N., Petrone, G., Spagnuolo, G., &
  Vitelli, M. (2005). *Optimization of perturb and observe maximum
  power point tracking method.* IEEE Transactions on Power Electronics,
  **20**(4), 963-973. (P&O step-size design.)
- **[Kobayashi et al. 2006]** Kobayashi, K., Takano, I., & Sawada, Y.
  (2006). *A study of a two stage maximum power point tracking control of
  a photovoltaic system under partially shaded insolation conditions.*
  Solar Energy Materials and Solar Cells, **90**(18), 2975-2988.

### Partial shading and Global MPPT

- **[Patel & Agarwal 2008]** Patel, H., & Agarwal, V. (2008). *Maximum
  power point tracking scheme for PV systems operating under partially
  shaded conditions.* IEEE Transactions on Industrial Electronics,
  **55**(4), 1689-1698.
- **[Miyatake et al. 2011]** Miyatake, M., Veerachary, M., Toriumi, F.,
  Fujii, N., & Ko, H. (2011). *Maximum power point tracking of multiple
  photovoltaic arrays: a PSO approach.* IEEE Transactions on Aerospace
  and Electronic Systems, **47**(1), 367-380.
- **[Liu et al. 2012]** Liu, Y.-H., Huang, S.-C., Huang, J.-W., & Liang,
  W.-C. (2012). *A particle swarm optimization-based maximum power
  point tracking algorithm for PV systems operating under partially
  shaded conditions.* IEEE Transactions on Energy Conversion, **27**(4),
  1027-1035.

### Standards and benchmarking

- **[EN 50530]** CENELEC EN 50530:2010+A1:2013. *Overall efficiency of
  grid connected photovoltaic inverters.* (Defines static and dynamic
  MPPT efficiency. The project borrows the idea, not the test profiles:
  see [`docs/metrics/mppt_standards.md`](docs/metrics/mppt_standards.md).)

### Statistical analysis

- **[Friedman 1937]** Friedman, M. (1937). *The use of ranks to avoid the
  assumption of normality implicit in the analysis of variance.* Journal
  of the American Statistical Association, **32**(200), 675-701.
- **[Wilcoxon 1945]** Wilcoxon, F. (1945). *Individual comparisons by
  ranking methods.* Biometrics Bulletin, **1**(6), 80-83.
- **[Holm 1979]** Holm, S. (1979). *A simple sequentially rejective
  multiple test procedure.* Scandinavian Journal of Statistics, **6**(2),
  65-70.
- **[Hodges & Lehmann 1963]** Hodges, J. L., Jr., & Lehmann, E. L. (1963).
  *Estimates of location based on rank tests.* Annals of Mathematical
  Statistics, **34**(2), 598-611.
  <https://doi.org/10.1214/aoms/1177704172>
- **[Clopper & Pearson 1934]** Clopper, C. J., & Pearson, E. S. (1934).
  *The use of confidence or fiducial limits illustrated in the case of
  the binomial.* Biometrika, **26**(4), 404-413.
  <https://doi.org/10.1093/biomet/26.4.404>
- **[Schuirmann 1987]** Schuirmann, D. J. (1987). *A comparison of the two
  one-sided tests procedure and the power approach for assessing the
  equivalence of average bioavailability.* Journal of Pharmacokinetics
  and Biopharmaceutics, **15**(6), 657-680.
  <https://doi.org/10.1007/BF01068419>
- **[Hollander et al. 2014]** Hollander, M., Wolfe, D. A., & Chicken, E.
  (2014). *Nonparametric Statistical Methods* (3rd ed.). Wiley. (Tie
  corrections and the exact interval of the Hodges-Lehmann estimator.)
