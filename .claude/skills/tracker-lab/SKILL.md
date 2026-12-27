---
name: tracker-lab
description: Propose a new MPPT tracker, or change or retune an existing one, and prove it with the same method as the others - written hypothesis, portable code, tests, Quint model, simulation, equal-budget tuning, freeze, pre-written bench plan, paired statistics. Use when the user wants to add an algorithm, fix a tracker weakness, tune parameters, or ask whether a change is really better.
---

# Tracker lab

The repo is a framework to test trackers. A change counts when it passes these
steps in order. Do not skip a step to get a better number.

## 0. Write the claim first

In a new GitHub issue, before any code:

- What fails today, with the test, simulation or run that shows it.
- What the change does, in two or three sentences.
- The number that must move, and what result would reject the idea.

Search for prior work. Say what is already published. Do not claim "first".

## 1. Code

- Rules of `AGENTS.md`: `step(V, I) -> D`, no numpy or scipy inside `step`, small
  state, no import of models or converters.
- A behaviour change to a tracker that has bench data is a **new name** (a new
  class or a new variant), not an edit. The old results must stay reproducible.
- Make the new idea switchable (as AEE `memory_size=0`), so it can be measured
  with and without it.
- Register it in every place of "Add an algorithm" in `AGENTS.md`.

## 2. Check the logic

```sh
uv run pytest tests/test_tracker_invariants.py tests/test_quint_replay.py tests/test_quint_findings.py
```

- First add its default settings to `BENCH_TUNING["params"]` in
  `harness/common.py`. Step 4 replaces them.
- Add the tracker to `CLASSES` and to `LOCAL` or `GLOBAL` in
  `tests/test_tracker_invariants.py`. A global one also needs a branch in
  `_search_bound`. The test covers several start duties, duty limits, steps,
  ramps, moving shade and long runs.
- For a new search or state machine, add a model in `quint/mppt/`. List it in
  `TRACES` and `CHECKS` of `scripts/quint_mppt.py` and add its replay to
  `tests/test_quint_replay.py`, or nothing checks it. Then run
  `uv run python scripts/quint_mppt.py traces` and
  `uv run python scripts/quint_mppt.py check` (needs `quint`). Read
  `quint/mppt/README.md`.
- A defect that you do not fix gets a strict xfail test and a box in the issue.
- "Holds" means that no violation was found. It is not a proof.
- A new `.qnt` file changes the model hash, so `traces` rewrites every committed trace. This is expected.
- The invariant counts in `BAD` are exact. Change them only after step 4 froze the settings.

## 3. Simulate

- Changing shade exists only in simulation: `uv run python scripts/shade_sim.py --out-dir <folder>`
  (without `--out-dir` it refuses a new tracker, to keep the published results).
- Run clear light first and shaded first, and a case where the low-voltage peak
  is the best one. Use several seeds, with sensor noise.
- Check the model against a measured case before you trust it. A constant load
  gave wrong results here: the load that the panel sees depends on the duty.
  `tune_trackers.py` still uses a constant load.

## 4. Tune, then freeze

```sh
uv run python scripts/tune_trackers.py --curves <folder> --tune A.json B.json --test C.json D.json
```

The curve names are relative to `--curves`. The command and the curve files behind
`BENCH_TUNING` are in `data/bench/tuning_20261225/run.sh`. Use them (add `--only` and
`--out`) to give a new tracker the same data and budget as the published ones.

- Add the tracker to `SPACES` (and to `SEARCH` if it is global) in
  `scripts/tune_trackers.py`. Without this it is skipped.
- Same budget for every tracker that you compare. If the new one gets a new
  search, the others get one too.
- Tune curves and test curves are different files. Never pick settings from the
  test set or from bench results.
- Write the chosen settings to `BENCH_TUNING` in `harness/common.py`. From here
  they are frozen until the bench data is analysed.

A firmware port is optional at this stage. Copy the pattern of `firmware/mppt-aee`: a `no_std` integer crate, a
`scripts/gen_*_traces.py` that writes Python traces, and tests that replay them. See "Add an algorithm" in
`AGENTS.md` for the CI entries.

## 5. Bench plan, written before the first run

Post it in the issue:

- Arms: the new tracker, the same without the new idea, the best rivals, one
  simple baseline.
- One primary comparison and one primary metric. All others are secondary (Holm).
- Number of rounds, each arm once per round, in random order.
- What makes a run or a round drop out.
- A control where the idea should not help.

Check the size first: with fewer than 6 rounds, an exact two-sided Wilcoxon test
cannot reach 0.05. Size the test from the differences that you expect.

For each arm, give the simulation result. If the simulation says the idea will
not win on the bench, say so before you use lamp time.

## 6. Bench

Use the `assisted-measurement` skill. A preset is in
`mpp_sdk/sessions/protocol.py`. The lamp is on mains: follow its safety rules.

## 7. Report

- Copy the data, export it with `mpp-sdk session-export`, add it with
  `git add -f` under `data/bench/`, and count the files on `origin/main`.
- Write a `GUIDE.md`: why the set exists, what it shows, what it does not show.
- A result that is not significant stays "not significant". Do not add rounds to
  a finished test. A new test needs its own plan.
- If the settings or the analysis rules changed after you saw the data, say so.
- Open a GitHub issue for each confirmed weakness.
