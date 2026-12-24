# Hardware Runs Compared With Simulation

This page compares the 15 closed-loop runs in
`data/bench/two_panels_50R_20261017/` with a simulation of the same curve.
To make the table again:

```bash
uv run mpp-sdk compare-hardware
```

## Method

- The panel is `MeasuredPanel` on the reference curve of each run.
- The converter is the ideal `SEPICConverter` with the 50 Ohm load. It has no
  losses. No parameter is fitted to the hardware results.
- The simulation uses the same algorithm settings, start duty and number of
  control steps. It has no settling lag, because the firmware waits for a
  settled reading. It rounds V and I to 1 mV and 1 mA.
- The algorithms count steps, not time. Thus the control period does not change
  the simulated result.
- Each value is the mean of the last 30 % of the run.
- Efficiency (eta) is the power divided by the best sweep point of the curve.

The recorded `(V, I)` samples, given to the same algorithm, give the recorded
duty again in all 15 runs. Thus the algorithm and the start duty match, and the
differences come from the panel and converter model.

## Tolerance

A run passes when all three differences are inside these limits:

| Value | Limit |
|-------|-------|
| Efficiency | 5 percentage points |
| Settled voltage | 5 % of the curve Voc (about 1.75 V) |
| Settled duty | 0.02 (ten steps of 0.002) |

## Result

| Run | eta hw | eta sim | V hw | V sim | D hw | D sim | Result |
|-----|-------:|--------:|-----:|------:|-----:|------:|--------|
| fuzzy_B45 | 92.3 % | 94.3 % | 14.4 V | 14.0 V | 0.446 | 0.496 | fail: D |
| fuzzy_B90 | 100.1 % | 99.9 % | 29.9 V | 29.7 V | 0.349 | 0.398 | fail: D |
| incond_B45 | 93.5 % | 94.1 % | 13.9 V | 14.1 V | 0.458 | 0.494 | fail: D |
| incond_B90 | 100.1 % | 99.8 % | 29.2 V | 29.9 V | 0.355 | 0.396 | fail: D |
| po_B45_d020 | 106.0 % | 99.4 % | 31.5 V | 32.1 V | 0.258 | 0.306 | fail: eta, D |
| po_B45_d025 | 106.5 % | 99.4 % | 31.5 V | 32.1 V | 0.259 | 0.306 | fail: eta, D |
| po_B45_d035 | 106.4 % | 99.4 % | 31.5 V | 32.1 V | 0.259 | 0.306 | fail: eta, D |
| po_B45_d045 | 93.3 % | 94.1 % | 13.7 V | 14.1 V | 0.460 | 0.494 | fail: D |
| po_B45_d050_30s | 93.7 % | 94.1 % | 13.8 V | 14.1 V | 0.459 | 0.494 | fail: D |
| po_B90 | 100.4 % | 99.8 % | 29.6 V | 29.9 V | 0.352 | 0.396 | fail: D |
| pso_B45 | 94.1 % | 99.6 % | 13.8 V | 32.2 V | 0.459 | 0.306 | fail: eta, V, D |
| pso_B45_20s | 94.6 % | 99.6 % | 13.7 V | 32.2 V | 0.462 | 0.306 | fail: eta, V, D |
| pso_B90 | 100.6 % | 99.9 % | 29.2 V | 29.9 V | 0.356 | 0.396 | fail: D |
| scan_track_B45 | 106.4 % | 99.4 % | 31.5 V | 32.1 V | 0.259 | 0.306 | fail: eta, D |
| scan_track_B90 | 100.2 % | 99.8 % | 29.6 V | 29.9 V | 0.352 | 0.396 | fail: D |

No run passes all three limits. Efficiency passes in 9 of 15 runs, voltage in
13 and duty in 0.

## Why runs fail

- **Duty (all runs).** On the same peak, the simulated duty is about 0.034 to
  0.050 higher than the hardware duty. The real converter has losses. The
  measured input resistance (V / I) is only about 56 % to 73 % of the ideal
  `R_load * ((1 - D) / D)^2`. This ratio changes with the operating point, so
  one fixed correction does not remove it. Do not use the ideal model to predict
  a duty on hardware.
- **Efficiency on the high-voltage peak of B45** (P&O from 0.20, 0.25 and 0.35,
  and Scan&Track). The hardware gives more than 100 %. The 20-point sweep has no
  point between 32.2 V and 16.0 V, so the captured curve does not contain the top
  of this peak. The simulation cannot give more power than the curve. A sweep
  with more points is necessary.
- **PSO on B45 (both runs).** The simulation finds the global peak. The hardware
  stays on the local peak. PSO tries fixed duty values, and on the real
  converter the same duty gives a different voltage. This is the only case where
  the simulation predicts a different peak.

For all other runs, the simulation predicts the correct peak, and the settled
voltage and efficiency are inside the limits.
