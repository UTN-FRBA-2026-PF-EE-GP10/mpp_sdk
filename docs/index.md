# mpp-sdk documentation

A Python SDK for designing, comparing, and deploying **Maximum Power Point
Tracking** (MPPT) algorithms for photovoltaic systems.

## Start here

- **[General Information](general_information.md)** - what the system is, the
  four SDK pillars, minimum PV theory, what pvlib contributes, and why the
  panels are wired in series.
- **[Rationale](rationale.md)** - the design decisions behind the project.
- **[Methodology](methodology.md)** - how the harnesses measure MPPT
  performance, what each metric means, the restart trigger policy, noise
  robustness, and the sim-to-real (PLECS / bench) comparison protocol.
- **[Measurement Procedure](measurement_procedure.md)** - the checklist
  for capturing a curve, running a tilted series, and running a
  closed-loop run on the bench.

## Hardware & Boards

- **[Raspberry Pi Setup](pi_setup.md)** - enable SPI, install the SDK, wire the
  Pico, start the workbench server and install the boot service.
- **[Dual-Board Compatibility Guide](board_compatibility.md)** - how the codebase
  seamlessly runs on both Raspberry Pi 5 and BeagleBone Black with automatic SPI bus
  selection and cross-version compatibility.
- **[BeagleBone Black Setup Guide](beaglebone_setup_guide.md)** - step-by-step
  guide for flashing Debian 13 IoT, enabling the SPI1 overlay, wiring, and running
  `mpp-sdk` on the BeagleBone Black.
- **[ADC Calibration](hardware_v1/calibration.md)** - calibration procedure for
  the hardware analog frontend.

## Algorithm references

One page each, with the equations and references:

- [Perturb & Observe](algorithms/perturb_observe.md) - classical hill-climbing baseline
- [Adaptive Perturb & Observe](algorithms/adaptive_perturb_observe.md) - variable-step P&O
- [Incremental Conductance](algorithms/incremental_conductance.md) - explicit at-the-MPP test
- [Fuzzy Logic](algorithms/fuzzy_logic.md) - graduated-step local tracker
- [Scan-and-Track](algorithms/scan_and_track.md) - global MPPT (scan + local refine)
- [Particle Swarm](algorithms/particle_swarm.md) - global MPPT (population search)
- [Restart Policy](algorithms/restart_policy.md) - when a global tracker re-searches

Scan-and-Track and Particle Swarm are **global** methods. The other trackers are
**local**: they can stay on a local maximum under partial shading.

---

Source and full roadmap: [github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk).
