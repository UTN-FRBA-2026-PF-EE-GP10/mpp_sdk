# Add a tracker (simulation)

The short path to compare a new tracker in simulation. A tracker that goes to the bench also needs
a written claim, a Quint model if it has a state machine, and a bench plan written before the first run.

The example below adds a tracker with the label `Mine`.

## 1. Write the class

Add `mpp_sdk/algorithms/mine.py`. Subclass `MPPTAlgorithm`.

- `step(V, I)` returns the duty. Raising the duty lowers the panel voltage.
- Add `reset()`.
- Accept `initial_duty`, `min_duty` and `max_duty`.
- Keep the state small. No numpy, scipy or pandas in `step`.

## 2. Export it

Add the class to `mpp_sdk/algorithms/__init__.py` and to `mpp_sdk/__init__.py`.

## 3. Add it to the harness

In `algorithm_specs` of `harness/common.py`, add one line to `specs`:

```text
_spec("Mine", "tab:olive", mpp_sdk.Mine, step_size=step),
```

Then add its settings to `BENCH_TUNING["params"]`, with the same label:

```python
"Mine": {"step_size": 0.005},
```

Without this entry the compare and shade scripts print an `UNTUNED` warning.

## 4. Tune it

Add its search ranges to `SPACES` in `scripts/tune_trackers.py`:

```python
"Mine": {"step_size": _STEP},
```

For a global tracker, also add the label to `SEARCH`.

Run the tuning with the same curves and budget as the published trackers. The command is in
`data/bench/tuning_20261225/run.sh`:

```bash
sh data/bench/tuning_20261225/run.sh --only Mine --out /tmp/mine.json
```

Copy the chosen settings from the output to `BENCH_TUNING`. Do not edit them by hand after that.

## 5. Simulate changing shade

```bash
uv run python scripts/shade_sim.py --out-dir /tmp/shade
```

Without `--out-dir` the script keeps the published tables, so it leaves the new tracker out.

## 6. Update the tests

Run `uv run pytest`. These tests pin the list of trackers:

- `tests/test_harness_common.py`: add the label to the expected list.
- `tests/test_tracker_invariants.py`: add the class to `CLASSES` and to `LOCAL` or `GLOBAL`.
  A global tracker also needs a branch in `_search_bound`.

To run the tracker on the bench or port it, see the other places in
`AGENTS.md` ("Add an algorithm"), then
[compare on the rig](methodology.md#compare-a-new-tracker-on-the-rig).
