# mpp-sdk documentation

A Python SDK to design, compare and deploy **MPPT** algorithms for photovoltaic systems.

## Start here

| You want to | Read |
| --- | --- |
| Understand the system | [General information](general_information.md), then [rationale](rationale.md) |
| Measure on the bench | [Quickstart](measurement_quickstart.md) |
| Build or wire the hardware | [Hardware](hardware_v1/README.md) |
| Compare or write a tracker | [Algorithms](algorithms/README.md), then [methodology](methodology.md) |

## All pages

Each page owns its topic. Put a fact in one page and link to it from the others.

### Concepts

- [General information](general_information.md): system, pillars, PV theory.
- [Rationale](rationale.md): design decisions.
- [Methodology](methodology.md): harnesses, metrics, noise, sim-to-real protocol.

### Measure

- [Measurement quickstart](measurement_quickstart.md): a session from the web page.
- [Measurement procedure](measurement_procedure.md): curves and runs by hand.
- [Measurement protocol](hardware_v1/measurement_protocol.md): presets and scenarios.
- [Automated session](hardware_v1/automated_session.md): the two-panel campaign and `scripts/bench.py`.
- [Session report](hardware_v1/session_report.md): the PDF report.
- [Live view and camera](hardware_v1/live_view.md): Measure tab, video and data use.

### Hardware

- [Raspberry Pi setup](pi_setup.md): SPI, install, wiring, server, lamp, boot service.
- [BeagleBone Black setup](beaglebone_setup_guide.md): flash, SPI1 overlay, wiring, SWD.
- [Test rig](hardware_v1/test_rig.md): the physical setup.
- [Panel wiring](hardware_v1/panel_wiring.md): panel values, series wiring, voltage check.
- [ADC calibration](hardware_v1/calibration.md): calibration and range setting.
- [Measurement timing](hardware_v1/measurement_timing.md): telemetry and settling time.
- [Dimmer link](hardware_v1/dimmer_link.md): protocol, wiring, lamp limits.
- [Dimmer bench tests](hardware_v1/dimmer_bench.md): safety rules and test order.
  [Tests 0 and 1](hardware_v1/dimmer_bench_link.md), [tests 2 and 3](hardware_v1/dimmer_bench_mains.md).
- [Dimmer update over Wi-Fi](hardware_v1/dimmer_ota.md): disabled.

### Algorithms

- [Perturb & Observe](algorithms/perturb_observe.md): local.
- [Adaptive Perturb & Observe](algorithms/adaptive_perturb_observe.md): local, variable step.
- [Incremental Conductance](algorithms/incremental_conductance.md): local.
- [Fuzzy Logic](algorithms/fuzzy_logic.md): local, graded steps.
- [Scan-and-Track](algorithms/scan_and_track.md): global.
- [Particle Swarm](algorithms/particle_swarm.md): global.
- [Ant Explore-Exploit](algorithms/explore_exploit.md): global, remembers peaks.
- [Probe and Track](algorithms/probe_and_track.md): global, three probes then P&O. Simulation only.
- [Restart policy](algorithms/restart_policy.md): when a global tracker searches again.
- [Model checking with Quint](quint.md): formal models of the trackers.
- [Add a tracker](adding_a_tracker.md): the simulation path, from class to shade test.
- [Port a tracker to the Pico](porting.md): from the Python class to the RP2040.

### Results

- [Two-peak curve comparison](results/two_peak_compare.md).
- [Shade cases in simulation](results/shade_sim.md).
- [Opt-in tracker fixes](results/tracker_fixes.md), simulation only.
- [Sensitivity of the static comparison](results/sensitivity.md), simulation only.
- [Probe&Track](results/probe_and_track.md): hypothesis and results, simulation only.
- [Figures of the paper](results/paper/README.md) and its [tables](results/paper/tables.md).
- [Hardware vs simulation](hardware_v1/hardware_vs_simulation.md).
- [Bench session metrics](hardware_v1/bench_session_metrics.md).
- [Metrics summary](metrics/metrics_summary.md), [metrics analysis](metrics/metrics_analysis.md).
- [Two-way ANOVA](metrics/anova_analysis.md).
- [MPPT standards](metrics/mppt_standards.md).

## Outside this site

- Firmware: the `README.md` in each folder of `firmware/`. The SPI frame layout is in
  `firmware/pipico_board/README.md`.
- Board safety: `hardware/dimmer/README.md`.
- Rules for code changes: `AGENTS.md`.

---

Source and roadmap: [github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk).
