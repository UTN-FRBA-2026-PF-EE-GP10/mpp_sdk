# mpp-sdk documentation

A Python SDK to design, compare and deploy **MPPT** algorithms for photovoltaic systems.

## Start here

- [General Information](general_information.md): system, pillars, PV theory.
- [Rationale](rationale.md): design decisions.
- [Methodology](methodology.md): harnesses, metrics, restart policy, noise, sim-to-real protocol.
- [Measurement quickstart](measurement_quickstart.md): run a session from the web UI.
- [Measurement procedure](measurement_procedure.md): curves and runs by hand.

## Hardware and boards

- [Raspberry Pi setup](pi_setup.md): SPI, install, wiring, server, lamp, boot service.
- [BeagleBone Black setup](beaglebone_setup_guide.md): flash, SPI1 overlay, wiring, SWD, board differences.
- [Measurement timing](hardware_v1/measurement_timing.md): telemetry protocol and settling time.
- [ADC calibration](hardware_v1/calibration.md): calibration and range setting.
- [Panel wiring](hardware_v1/panel_wiring.md).
- [Live view and camera](hardware_v1/live_view.md): what the Measure tab shows, video and data use.
- [Dimmer link](hardware_v1/dimmer_link.md), [dimmer update over Wi-Fi (disabled)](hardware_v1/dimmer_ota.md) and
  [dimmer bench tests](hardware_v1/dimmer_bench.md).

## Algorithms

One page each, with equations and references:

- [Perturb & Observe](algorithms/perturb_observe.md): classic hill climbing.
- [Adaptive Perturb & Observe](algorithms/adaptive_perturb_observe.md): variable step.
- [Incremental Conductance](algorithms/incremental_conductance.md): explicit MPP test.
- [Fuzzy Logic](algorithms/fuzzy_logic.md): graded steps.
- [Scan-and-Track](algorithms/scan_and_track.md): global (scan, then local refine).
- [Particle Swarm](algorithms/particle_swarm.md): global (population search).
- [Restart Policy](algorithms/restart_policy.md): when a global tracker searches again.

Scan-and-Track and Particle Swarm are **global**. The others are **local** and can stay on a local maximum
under partial shading.

---

Source and roadmap: [github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk).
