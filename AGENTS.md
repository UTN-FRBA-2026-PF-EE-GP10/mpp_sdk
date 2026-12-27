# AGENTS.md

Rules for AI coding agents (and humans) who change **mpp-sdk**.
Read this before any structural change.

## The project

- `mpp-sdk` is a Python SDK for MPPT (Maximum Power Point Tracking) algorithms for photovoltaic systems.
- The same controller code runs in simulation and on a real **SEPIC** converter.
- The converter is driven by a host SBC (Raspberry Pi or BeagleBone Black; the bench uses a Pi 400)
  and an RP2040 (Pi Pico) over SPI.
- The RP2040 firmware is **Rust**. The chosen algorithm will run on the RP2040. That is the thesis deliverable.

Read also:

- `docs/index.md`: the map of all pages. Each page owns one topic.
- `docs/rationale.md`: design reasons.
- `docs/general_information.md`: system overview and PV theory.

Add new work as a GitHub issue. Do not add plan files to the repo.

## Repositories

The team (`UTN-FRBA-2026-PF-EE-GP10`) has three repositories. Keep them in sibling folders.

| Repository | Visibility | Holds |
| --- | --- | --- |
| `mpp_sdk` (this one) | public | SDK, firmware, hardware, measured data, user docs |
| `mpp_entregables` | private | thesis and paper drafts, deliverables, meeting minutes |
| `.github-private` | private | organisation profile for members, workspace setup, team prompt |

Never copy text or PDFs from `mpp_entregables` into this repository.
Changes here go through a branch and a pull request (squash merge).

## Architectural pillars

Keep these four concerns apart.

```text
mpp_sdk/
├── models/         # Solar-panel I-V models   (PanelModel ABC)
├── converters/     # Power-stage models       (SEPICConverter)
├── algorithms/     # MPPT controllers         (MPPTAlgorithm ABC)
├── io/             # Hardware abstraction     (SignalSource ABC)
├── curves/         # Captured I-V curves      (CurveRecord, feeds MeasuredPanel)
├── runs/           # Captured closed-loop runs (RunRecord)
├── sessions/       # Bench session checklists (SessionRecord, templates)
├── reports/        # PDF session report (LaTeX, needs system TeX Live)
├── panels/         # Panel model library (label values)
├── metrics.py      # Comparison metrics
├── nonparametric.py # Paired rank tests (Friedman, Wilcoxon, Holm)
└── visualization.py
```

Hard rules:

- **Algorithms never import models or converters.** They read `(V, I)` from a `SignalSource` and return a duty `D`.
- **Models never know about converters or algorithms.** A `PanelModel` answers: what current at this voltage?
- **The source is the glue.** `SimulatedSource` and `DynamicSimulatedSource` combine panel, converter and load.

## Modelling conventions

- **Control variable:** the duty cycle `D` in `(D_min, D_max)`. Algorithms return `D`, never `V_ref` or `I_ref`.
- **Measured quantities:** panel voltage `V` and current `I` only.
- Algorithms must not read irradiance, temperature or model parameters.
  Those live on the model (`model.irradiance`, `model.temperature`). The simulation loop updates them.
- **SEPIC sign:** `V_out = V_in · D/(1−D)` and `R_in = R_load · ((1−D)/D)²`.
  **Raising `D` lowers the panel voltage.** Flip the sign when you port a `V_ref` algorithm.
- Model `current()` accepts scalars and arrays (`numpy.asarray`).

## Models (`mpp_sdk/models/`)

| Model | Notes |
| --- | --- |
| `IdealSingleDiode` | Closed-form `I(V)`. No losses, no temperature. |
| `SingleDiodeWithLosses` | Adds `R_s`/`R_sh`. Own safeguarded Newton/bisection solver. |
| `PvlibPanelModel` | Needs `mpp-sdk[pvlib]`. De Soto model. `from_datasheet()`, `hissuma_psf10mono()`. |
| `PvString` | N panels in series with bypass diodes. Partial shading gives several maxima. |
| `TabulatedPanel` | Caches any model on a grid for fast lookups. |
| `MeasuredPanel` | Wraps a captured sweep (`mpp_sdk.curves.CurveRecord`). |

A new model needs a smoke test that pins its MPP (and, for arrays, the count and place of local maxima).

## Algorithms (`mpp_sdk/algorithms/`)

All implement `MPPTAlgorithm.step(V, I) -> D` and own their state.

- Local: `PerturbAndObserve`, `AdaptivePerturbAndObserve`, `IncrementalConductance`, `FuzzyLogic`.
- Global (escape local maxima under partial shading): `ScanAndTrack`, `ParticleSwarm`,
  `AntExploreExploit` (remembers past peaks), `ProbeAndTrack` (three fixed probes; simulation only).
- `firmware/mppt-po` is the `no_std` integer port of P&O. A fixture test cross-checks it against Python.
- `firmware/mppt-aee` is the same for AEE. After a change to AEE, rerun `scripts/gen_aee_traces.py`.
- `firmware/mppt-probe` is the same for Probe&Track. After a change to it, rerun `scripts/gen_probe_traces.py`.
- `quint/mppt/` holds models of the trackers. After a tracker change, update its model (`docs/quint.md`).

**Algorithms must stay portable to a Pico-class MCU.**

- No numpy, scipy or pandas inside `step`.
- Keep the state small: a few scalars.
- Prefer fixed steps and few branches.
- This rule does not apply to models, sources, harness or visualisation.

### Add an algorithm

To propose, change or retune a tracker, follow the `tracker-lab` skill (`.claude/skills/tracker-lab/SKILL.md`).

The published presets and results are frozen. Do not add a new tracker to the `COMPARISON_*` or `MEMORY_*` lists
of `mpp_sdk/sessions/protocol.py`: make a new preset with a new name. Tests that pin the roster or its size:
`tests/test_harness_common.py`, `tests/test_tracker_invariants.py`.

Register it in all of these places:

- `mpp_sdk/algorithms/__init__.py` and `mpp_sdk/__init__.py`: export.
- `harness/common.py`: comparison spec and, if it needs it, `BENCH_TUNING`.
- `mpp_sdk/sessions/naming.py`: name. The export allows the run labels of named trackers only.
- `mpp_sdk/sessions/protocol.py`: a new preset, if it must run in a session
  (see "Add a preset" in `docs/hardware_v1/measurement_protocol.md`).
- `scripts/curve_tracer/run_exec.py`: parameters the server accepts.
- `frontend/src/lib/chartConfig.ts`: chart colour. Rebuild the web bundle.
- `docs/algorithms/`: one page. Add it to `docs/index.md`, `docs/algorithms/README.md` and `mkdocs.yml`.
- `tests/`: one test file, and the entries in `tests/test_tracker_invariants.py` (`tracker-lab`, step 2).
- `scripts/tune_trackers.py`: `SPACES`, and `SEARCH` if it is global. A tracker that is missing is skipped.
- `quint/mppt/` and `scripts/quint_mppt.py`: a model, if it has a search or a state machine.
- A firmware crate, if you port it (`docs/porting.md`): a job in `.github/workflows/firmware.yml` and an entry in
  `.github/dependabot.yml`.

## Coding conventions

- Python `>= 3.14`. Type hints on public APIs.
- Subpackages re-export their main classes. The top-level `__init__.py` re-exports the most-used symbols.
- Use `numpy`. Use `scipy` only when a hand-made solver would be awkward.
- **Import heavy or optional packages inside the function or module that needs them**
  (`matplotlib`, `pvlib`, `spidev`, `fastapi`, `uvicorn`).
  Gate them behind `mpp-sdk[pvlib]`, `[hardware]`, `[web]`. The base install needs none of them.
- Comments explain *why*, only when the reason is not obvious. Public classes get a docstring.
- Tests use `pytest` in `tests/`, one file per module, on the public API.
  pvlib tests call `importorskip` first.
- Run all tests with `uv run pytest` (4 workers). Run them in one process with `uv run pytest -n 0`.
  A plain `uv sync` skips the tests that need an extra. Use `uv sync --all-extras` to run all.
- CI runs `uv run ruff check .` and `uv run ruff format --check .`.
- Rebuild the web bundle with `pnpm install && pnpm build` in `frontend/`.

## Hardware target

- **Host SBC:** runs the SDK, the harness and, in HIL mode, the algorithm. No hard real-time work.
- **RP2040:** Rust firmware on Embassy (`embassy-rp`). Reads `(V, I)`, drives the SEPIC PWM, SPI slave.
  See `firmware/pipico_board/README.md` for build, flash and calibration.
- MCU firmware lives outside `mpp_sdk/`.

Two phases:

1. **HIL (working).** `SpiMcuSource` (`mpp_sdk/io/`, extra `hardware`) wraps the SPI protocol.
   The firmware does the curve sweep and drives the SEPIC. The algorithm runs on the host.
   Seven algorithms have one paired comparison on the bench (`data/bench/two_panels_50R_20261226_comparison`):
   one night, two panels, one load. P&O, AEE and Probe&Track have `no_std` ports,
   outside that comparison. Only AEE ran on the board, once.
2. **Deployed.** Port the validated algorithm to the firmware.
   Cross-check it against Python on recorded `(V, I, D)` traces.

**Switching `SimulatedSource` to `SpiMcuSource`, or porting an algorithm to firmware, must need no algorithm
code change.** If it does, fix the base class first.

## Lamp dimmer

A 220 Vac halogen lamp lights the panels. The chain is Pi, SPI, Pico, I2C, dimmer (ESP32-C3 slave).

| Part | Where |
| --- | --- |
| Board | `hardware/dimmer/` |
| Firmware | `firmware/esp32c3-dimmer/` |
| I2C wire format | `firmware/dimmer-link` (shared by both firmwares) |
| Protocol, wiring, safety | `docs/hardware_v1/dimmer_link.md` |
| Wi-Fi firmware update (disabled) | `docs/hardware_v1/dimmer_ota.md`, `scripts/dimmer_ota.py`, `scripts/dimmer_update.sh` |
| Python | `SpiMcuSource.set_dimmer_alpha`, `scripts/dimmer_set.py` |
| Server | `/api/dimmer`, `lamp` option on sweeps and runs, Lamp card in the web UI (`docs/pi_setup.md`) |
| Automated session | `scripts/curve_tracer/auto_session.py` (lamp off in `finally`), `docs/hardware_v1/automated_session.md` |

Safety rules:

- Wi-Fi is off: the firmware update over Wi-Fi is disabled. Flash the dimmer over USB, with mains disconnected.
- If Wi-Fi is enabled again, it does firmware updates only. **Never add lamp control to it.**
- The workbench server on the Pi can switch the lamp (`/api/dimmer`) and has no login. Keep it on the bench network.
- The lamp is open loop. Idle is OFF (180 degrees; 0 degrees is full on). It is on only inside a bounded window.
- Every lamp-on call has a deadline (`max_on_s`, at most 120 s).
- The dimmer firmware trips at 120 s of continuous on time. It needs an explicit OFF to re-arm.
- The on-time counter cools 4 s per second off, so 30 s of rest empties it (long-run duty up to 80 percent).
  No thermal test backs this: stay in the room during long sessions and be able to cut the mains.
- The lamp is off after boot and turns off when commands stop.
- The lamp is 1500 W. The dimmer never fires earlier than 30 degrees, also for full on:
  about 1470 W and 6.8 A at 220 V (P ~ Vrms^1.55 estimate, confirm with a meter).
  **This is ABOVE the 1000 W board rating and the 6.3 A fuse.**
- The server cap is `LAMP_MAX_POWER` (0.97116, resistive-load fraction).
- The firmware soft-starts the lamp (150 degrees to the target in about 0.8 s).
- The Pi keepalive is 0.2 s: the Pico turns the lamp off after about 0.5 s without SPI traffic.
- The bench procedure is `docs/hardware_v1/dimmer_bench.md`.
  To run a measurement session, use the `assisted-measurement` skill and `scripts/bench.py`.
  The board switches mains: read `hardware/dimmer/README.md` before any bench work.
- Bench status: the lamp has run on mains. The link, timeout and 120 s trip checks passed with mains
  disconnected. A measurement session of about 70 min ran as a rough soak, before the shorter rest.
  The heatsink temperature and the lamp power are not measured.

## What not to commit

This repo is public. Keep these out of the tree, commit messages and docs:

- Credentials: keys, tokens, passwords, Wi-Fi data in firmware.
- Personal or institutional data: lab paths, internal hostnames, test-site GPS, serial numbers tied to a place.
  Use a no-reply commit email.
- Binary metadata: strip EXIF/GPS from photos (`exiftool -all=`) and serials/IPs from scope captures.
- Datasheets, third-party schematics or panel models without a redistribution licence. Cite them instead.
- Raw measurement files with location or serial data. Measured data lives in `data/` (see `data/README.md`).
- Internal session identifiers (for example an AI-tool session URL).

`.gitignore` covers the usual patterns. Before you commit, grep the staged diff for `API_KEY`, `password`,
`token`, `secret`. If a secret enters history: rotate it, rewrite history with `git filter-repo`, force-push.

## Process

- Read this file before structural changes. If a change breaks a pillar, say so.
- Prefer additive changes. Ship the new model or algorithm next to the old one. Deprecate before you remove.
- Demos and the harness are living documentation. Add each new algorithm to `harness/`, and to `examples/`
  when useful. `main.py` is the quickstart.

### Definition of done for a new module

1. Unit tests in `tests/`: public API in isolation.
2. A demo in `examples/` (or a harness entry) that makes one plot.
3. Integration in the comparison harness.
