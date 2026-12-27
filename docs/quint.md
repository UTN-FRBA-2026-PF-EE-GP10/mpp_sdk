# Model checking with Quint

## What it is

[Quint](https://quint-lang.org) is a language to write a small model of a program and
state what must always be true. The tool then runs the model through many sequences of
events and looks for one that breaks a statement. That sequence is a **counterexample**.

This repo has Quint models of the MPPT trackers in
[`quint/mppt/`](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/tree/main/quint/mppt).
A model is a second, smaller copy of a tracker: the same decisions, with integers and
small panel tables instead of real curves. Fuzzy logic has no model.

## What is checked, and how

| Check | Runs on | Kind | In CI |
| --- | --- | --- | --- |
| `quint_mppt.py check` | the hand-written models | random simulation, fixed seed | no |
| `quint_mppt.py verify` | the hand-written models | bounded model checking (Apalache), 10 to 20 steps | no |
| `tests/test_quint_replay.py` | Python classes (P&O and Probe&Track also in Rust) | replay of 21 saved traces | yes |
| `tests/test_quint_findings.py` | Python classes | hand-written cases from counterexamples | yes |
| `tests/test_tracker_invariants.py` | Python classes | every case of small scenario sets, and seeded random long runs | yes |

- The models are a hand-written copy of the trackers. A Quint result is a result about the model.
- The replay links model and code only on the saved traces. It compares decisions, with small tolerances for AEE.
- Counterexamples are **not** replayed automatically. A person writes a test on the Python class.
- Only the bounded checks below cover every execution, and only for a few steps.
- "Exhaustive" below means every case of one small scenario set. It does not cover all states, panels or times.
- None of this is a proof.

## Bounded checks

`uv run python scripts/quint_mppt.py verify` uses the Apalache checker. It needs Java. It looks at **every**
execution up to the number of steps in the table. In these instances the readings are any values of a small set,
not a panel.

| Instance | Trackers | Invariants | Steps | Time on a laptop |
| --- | --- | --- | --- | --- |
| `local_chaos` | P&O, InCond, adaptive P&O | duty and adaptive step in bounds | 10 | 14 s |
| `scan_chaos` | Scan&Track | duty in bounds, search ends, sizes bounded | 12 | 227 s |
| `pso_chaos` | PSO | duty in bounds, search ends, sizes bounded | 20 | 77 s |
| `probe_chaos` | Probe&Track | duty in bounds, search ends, sizes bounded | 10 | 16 s |

No violation was found. As a test of the checker, we removed the duty limit from the P&O model: it found the
violation in about 10 s.

The number of steps must be larger than what the property is about. A whole search is 10 steps in Scan&Track, 18
in PSO and 6 in Probe&Track. With 10 steps, "search ends" could not fail for the first two. We broke both models
so that the search never ends: the check fails at 12 and 20 steps and passes on the real models.

Not covered:

- More steps: `local_chaos` with 20 steps did not finish in 10 minutes.
- `probe_chaos` with 30 steps, duty limit only, did not finish in 7 minutes (29 steps checked, no violation).
- AEE: 3 steps of `aee_chaos` did not finish in 25 minutes. AEE has random simulation and Python tests only.
- The instances with a panel: `local_panel` with 10 steps did not finish in 10 minutes.

## Invariants by tracker

The results below are for the Python classes with the bench settings, from `tests/test_tracker_invariants.py`.
Panels are the integer tables of the models. Scenario sets:

- **Steps:** every change from one of 10 lights (3 shadings at 100, 60, 20 %, and dark) to another lit one, at each
  tick from 0 to 29. Changes into dark are left out, because a dark panel has no peak.
- **Ramps:** dawn and dusk in small steps, 4 lengths, 3 shadings, from the start or after 80 ticks.
- **Moving shade:** the best peak moves from one voltage to the other, both ways, 3 levels, 4 speeds.
- **Long:** 20 seeded random runs of 5200 ticks or more (steps, drift, shade, dark).

Global trackers start at duty 0.5. Local trackers start at 0.1, 0.3, 0.5, 0.7 and 0.9, and are judged only where
the last light has one peak: 810 step cases, 24 ramp cases and 10 long runs for each start.

"No restart in steady light" uses 9 lit lights, 5 starts and 600 ticks each.
"Duty stays within its limits" also has a made-up source that pushes each local tracker to each limit.
From 0.9 it cannot reach the lower limit, for the reason given below (strict xfail).

| Invariant | P&O | Adaptive P&O | InCond | Fuzzy | Scan&Track | PSO | AEE | Probe&Track |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Duty stays within its limits | holds | holds | holds | holds | holds | holds | holds | holds |
| Step stays within its limits | - | holds | - | - | - | - | - | - |
| A search ends in a bounded number of steps | - | - | - | - | holds | holds | holds | holds |
| Memory and point list stay bounded | - | - | - | - | - | - | holds | - |
| No restart in steady light | - | - | - | - | holds | holds | holds | holds |
| Near the peak after light steps | (1) | (1) | (1) | (1) | fails 363/2430 | fails 415/2430 | fails 412/2430 | fails 755/2430 |
| Near the peak after ramps | (1) | (1) | (1) | (1) | fails 8/72 | fails 5/72 | fails 2/72 | fails 17/72 |
| Near the peak after a moving shade | (2) | (2) | (2) | (2) | fails 24/24 | fails 24/24 | fails 24/24 | fails 12/24 |
| Near the peak after a long run | (1) | (1) | (1) | (1) | holds | holds | fails 1/20 | fails 5/20 |

(1) See the next table. (2) Not judged: the panel has two peaks.

Local trackers, one peak:

| Scenario set and start | P&O | Adaptive P&O | InCond | Fuzzy |
| --- | --- | --- | --- | --- |
| Steps, start 0.1 to 0.7 | holds | holds | holds | holds |
| Steps, start 0.9 | fails 723/810 | fails 723/810 | fails 288/810 | fails 723/810 |
| Ramps, start 0.1 to 0.7 | holds | holds | holds | holds |
| Ramps, start 0.9 | fails 24/24 | fails 24/24 | fails 8/24 | fails 24/24 |
| Long, all 5 starts | holds | holds | holds | holds |

"Near the peak" means at least 85 % of the best power in each of the last 20 of 200 ticks of steady light.
"Holds" means no violation in these sets. The counts depend on the sets. They are not field failure rates.
The tests assert each count.

Each "fails" is a strict xfail. The reasons seen:

- Local trackers, start 0.9: the first step is clamped to the start, so the power does not change (dP = 0)
  and the duty never moves. No sensor noise is modelled.
- Light steps: the change comes during a search, or the restart detector does not fire.
  AEE also accepts a remembered point away from the peak.
- Ramps: light in small steps is missed. Some failed runs start no new search, some start one.
- Moving shade: no tracker starts a new search.
- Long run: AEE accepts a remembered point away from the peak.
- Probe&Track, all sets: mostly no probe is in the basin of the best peak. This is the limit of its design.

## Why we use it

A unit test checks the sequences that a person thought of. A tracker fails on the
sequences that nobody thought of: the light changes during a search, two readings give
the same voltage, the panel goes dark and comes back.

The first run of the models found five defects that the tests did not show:

| Defect | State |
| --- | --- |
| AEE divides by zero on two readings at one voltage | fixed |
| AEE stores a point from a dark panel, which can then confirm a recall | fixed |
| AEE accepts a remembered point from another shading if it is brighter now | open |
| Scan&Track, PSO and AEE do not notice a light step during a search | open |
| P&O, InCond and Adaptive P&O can stay at a duty limit (seen without noise) | open |

Open defects are listed in the
[project tracker](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/issues/304).

## How it works

```mermaid
flowchart LR
    M[Quint model] -->|random runs| I{Invariants}
    I -->|violated| C[Counterexample] --> T[Test on the real class] --> F[Fix]
    M -->|traces| R[Replay on Python and Rust]
```

### 1. State what must hold

Such a statement is an **invariant**. This one, from `explore_exploit.qnt`, says that
when AEE accepts a remembered point, that point is near the peak of the present light:

```bluespec
val recall_near_peak = CHAOS or not(bad_handoff and handoff.accepted)
```

`bad_handoff` means that the search ended below 85 % of the best power. `CHAOS` turns
the statement off in the instances where the readings are arbitrary.

### 2. Search for a counterexample

```sh
npm install -g @informalsystems/quint
uv run python scripts/quint_mppt.py check
```

`check` runs all invariants and compares each result with the expected one. For one
invariant, with the counterexample on screen:

```sh
cd quint/mppt
quint run explore_exploit.qnt --main=aee_bench --invariants recall_near_peak \
    --seed=1 --max-samples=1000 --max-steps=400
```

### 3. Confirm it on the real code

A counterexample shows a fault in the **model**. It counts only after a test shows it on
the Python class. Those tests are in `tests/test_quint_findings.py`. An open defect is a
strict `xfail`, so the test fails when somebody fixes the defect and reminds them to
remove the mark.

### 4. Keep the model and the code equal

A model that drifts from the code proves nothing. So traces from the models are saved,
and the tests feed the same readings to the Python classes and to the Rust port of P&O.
Both must take the same decisions. This replay runs in CI and does not need Quint:

```sh
uv run pytest tests/test_quint_replay.py tests/test_quint_findings.py tests/test_tracker_invariants.py
cargo test --manifest-path firmware/mppt-po/Cargo.toml
```

The invariant `check` does **not** run in CI. Run it after a change to a tracker or a model.

## When you change a tracker

1. Change the Python class and its model.
2. Run `uv run python scripts/quint_mppt.py traces`. A test fails if a trace is older
   than the models.
3. Run `check`, then the replay tests.

For a new algorithm, follow the steps in the
[model README](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/blob/main/quint/mppt/README.md#add-a-new-algorithm).

## Limits

- "Holds" means that random runs found no violation. It is not a proof.
- The panels are small integer tables: one single peak, and a shade between two two-peak curves.
- Light changes in levels of 5 points or more in the models.
- No sensor noise, ripple, converter delay or float rounding.
- Long runs in the models are 3000 steps, for the safety invariants only. The light changes at most 40 times
  (`MAX_CHANGES`) and then holds, so most of each run is in steady light.

The trackers are meant for real PV systems, so these gaps matter. A result from the
models does not replace a simulation on real curves or a bench measurement.
