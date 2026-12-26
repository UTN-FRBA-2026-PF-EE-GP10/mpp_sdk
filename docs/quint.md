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
| `tests/test_quint_replay.py` | Python classes (P&O also in Rust) | replay of 17 saved traces | yes |
| `tests/test_quint_findings.py` | Python classes | hand-written cases from counterexamples | yes |
| `tests/test_tracker_invariants.py` | Python classes | every case of small scenario sets, and seeded random long runs | yes |

- The models are a hand-written copy of the trackers. A Quint result is a result about the model.
- The replay links model and code only on the saved traces. It compares decisions, with small tolerances for AEE.
- Counterexamples are **not** replayed automatically. A person writes a test on the Python class.
- There is **no exhaustive model checking** (`quint verify` is not used).
- "Exhaustive" below means every case of one small scenario set. It does not cover all states, panels or times.
- None of this is a proof.

## Invariants by tracker

The results below are for the Python classes with the bench settings, from `tests/test_tracker_invariants.py`.
Panels are the integer tables of the models. Scenario sets:

- **Steps:** every change between 10 lights (3 shadings at 100, 60, 20 %, and dark), at each tick from 0 to 29.
- **Ramps:** dawn and dusk in small steps, 4 lengths, 3 shadings, from the start or after 80 ticks.
- **Moving shade:** the best peak moves from one voltage to the other, both ways, 3 levels, 4 speeds.
- **Long:** 20 seeded random runs of about 5200 ticks or more (steps, drift, shade, dark).

| Invariant | P&O | Adaptive P&O | InCond | Fuzzy | Scan&Track | PSO | AEE |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Duty stays within its limits | holds | holds | holds | holds | holds | holds | holds |
| Step stays within its limits | - | holds | - | - | - | - | - |
| A search ends in a bounded number of steps | - | - | - | - | holds | holds | holds |
| Memory and point list stay bounded | - | - | - | - | - | - | holds |
| No restart in steady light | - | - | - | - | holds | holds | holds |
| Near the peak after light steps | holds (1) | holds (1) | holds (1) | holds (1) | fails 363/2430 | fails 415/2430 | fails 412/2430 |
| Near the peak after ramps | holds (1) | holds (1) | holds (1) | holds (1) | fails 8/72 | fails 5/72 | fails 2/72 |
| Near the peak after a moving shade | (2) | (2) | (2) | (2) | fails 24/24 | fails 24/24 | fails 24/24 |
| Near the peak after a long run | holds (1) | holds (1) | holds (1) | holds (1) | holds | holds | fails 1/20 |
| Leaves a duty limit (no noise) | fails (3) | fails (3) | fails (3) | not tested | - | - | - |

"Near the peak" means at least 85 % of the best power in each of the last 20 of 200 ticks of steady light.
"Holds" means no violation in these sets. The counts depend on the sets. They are not field failure rates.

1. Judged only where the last light has one peak. A local tracker does not search for another peak.
2. Not judged: the panel has two peaks.
3. From `tests/test_quint_findings.py`, one case at the upper limit.

Each "fails" is a strict xfail. The reasons seen:

- Light steps: the change comes during a search, or the restart detector does not fire.
  AEE also accepts a remembered point away from the peak.
- Moving shade: no tracker starts a new search.
- Long run: AEE accepts a remembered point away from the peak.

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
- Long runs in the models are 3000 steps, for the safety invariants only.

The trackers are meant for real PV systems, so these gaps matter. A result from the
models does not replace a simulation on real curves or a bench measurement.
