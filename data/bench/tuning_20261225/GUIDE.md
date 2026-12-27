<!-- markdownlint-disable MD013 -->
# Tuning run behind the frozen tracker settings

`BENCH_TUNING` in `harness/common.py` came from this run. It is a simulation on curves captured before the
bench comparison. No result of the comparison was used.

- `curves/`: the 15 captured curves. Some build the training cases, the others the test cases.
- `run.sh`: the exact command. It takes about 12 minutes on 8 cores.
- `tune.log`: its output. The table gives energy harvested with default and tuned settings.

```sh
sh data/bench/tuning_20261225/run.sh --out tuned.json
```

A second run of this command gave the same settings and the same scores as the first.

Limits of the method:

- Each tracker got 240 trials over its own search space. The spaces differ in size.
- The simulated load is fixed at 26.3 ohm. The bench load seen by the converter goes from about 10 to 46 ohm.
- Voltage noise 0.2 V, current noise 1 mA, settling times 50 and 100 ms.
