# Quint models of the MPPT trackers

[Quint](https://quint-lang.org) models of the control logic in `mpp_sdk/algorithms`.
The models check invariants. Traces from the models replay on the real code, so the
two stay the same. The modelling style follows [SLOP](https://github.com/slopfirst/SLOP).
For what this is and why, see [Model checking with Quint](../../docs/quint.md).

## Files

| File | Tracker |
| --- | --- |
| `env.qnt` | Units, integer panels (one peak, a shade moving between two peaks), light levels, small changes |
| `po.qnt`, `incond.qnt`, `adaptive_po.qnt`, `local_sys.qnt` | Local trackers |
| `restart.qnt` | Power change restart trigger |
| `scan_and_track.qnt`, `particle_swarm.qnt`, `explore_exploit.qnt`, `probe_and_track.qnt` | Global trackers |
| `traces/` | Committed ITF traces |

Units: duty in u16 counts (65536 is 1.0), voltage in mV, current in mA.
The search and restart settings are the bench ones (`harness/common.py`, `BENCH_TUNING`).

## Run

The replay does not need Quint:

```sh
uv run pytest tests/test_quint_replay.py tests/test_quint_findings.py tests/test_tracker_invariants.py
cargo test --manifest-path firmware/mppt-po/Cargo.toml
```

These need `quint` (tested with 0.35.0):

```sh
uv run python scripts/quint_mppt.py check    # all invariants, about 6 minutes
uv run python scripts/quint_mppt.py traces   # after a change to any .qnt file
```

A test fails if a trace is older than the models.

Instances of each global model:

- `bench`: the light holds for a long time between changes.
- `fast`: the light can change every few steps.
- `mid`: one light change, often during the first search.
- `chaos`: any reading. Only the safety invariants apply.
- `drift`: up to 40 small steps of level or shade, mixed with full changes, then the light holds.

`local_drift` is the drift instance of the local trackers.

## Invariants

| Invariant | Result |
| --- | --- |
| Duty stays in bounds (and each adaptive step) | holds |
| A search ends in a bounded number of steps | holds |
| Lists and memory stay bounded | holds |
| No restart without a light change | holds (not for arbitrary readings) |
| PSO keeps the best point it saw | holds |
| AEE hands off to a duty that it measured in this search, the best one | holds |
| AEE: a full search in steady light ends near the peak | holds |
| AEE: a dark panel is never stored | **violated** (no harm, see below) |
| AEE: an accepted recall ends near the peak | **violated** |
| Global trackers: settled near the peak (85 %) | **violated** |
| Local trackers: never stuck at a duty limit | **violated** (no noise) |

These are results for the models. "Holds" means that random simulation found no violation. It is not a proof.

`tests/test_quint_findings.py` shows each open defect on the real class, as a strict xfail.
Fixed in AEE, with a test that now passes: a division by zero on two readings at one
voltage, and a point from the dark that confirmed a recall in full light. A restart from
dark to dark can still store a dark point, but that point cannot confirm a recall.
One violation is a known limit and has no test: the restart trigger sees only the
power at the operating point. A shading change that keeps this power does not
restart a search.

## What the models cannot show

- Convergence on a real panel curve. The panels are small integer tables.
- Sensor noise, ADC steps, ripple.
- Converter dynamics and timing. A reading follows the duty at once.
- Float behaviour. Interpolations are truncated, so the AEE replay allows 4 counts.
- The PSO velocity update. The next particle positions are free inputs.
- Fuzzy logic (not modelled), periodic rescan, and settings other than the bench ones.

The replay reads some private attributes of the classes. A rename breaks it.

## Real use

The trackers are for real PV systems, not only for the lamp bench. Count a violation as a
defect even if the bench cannot trigger it.

The models do not cover noise or converter timing. Results on the Python classes under more scenarios are in
[Model checking with Quint](../../docs/quint.md#invariants-by-tracker).

## Add a new algorithm

1. Write `<name>.qnt` with a pure `advance(state, cfg, v, i)`.
   Do not name it `step`: that is the name of the Quint action.
2. In the same file, add `<name>_sys` with the actions `tick` and `change_light`,
   the variables `obs`, `cfg`, `s`, the invariants and the instances.
   A saved trace keeps only the variables listed in `KEEP` of `scripts/quint_mppt.py`. Add new names there.
3. Add the instances to `TRACES` and `CHECKS` in `scripts/quint_mppt.py`.
   Run `traces` and `check`. The traces of all models change, because they store one hash of all `.qnt` files.
4. Add a replay test to `tests/test_quint_replay.py`.
   Compare decisions (duty, mode, memory), not internal floats.
5. For a firmware port, write the `(v, i, duty)` rows of the traces to a CSV file and
   replay them in the crate, as `firmware/mppt-po/tests/quint_replay.rs` does.
