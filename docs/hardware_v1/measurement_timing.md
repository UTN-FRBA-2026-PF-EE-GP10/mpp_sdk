# Measurement timing

How a duty command becomes one settled reading, and why the timing is what it is.

## The problem

The SPI reply is loaded before the transaction. Without care, the host reads data that belongs to the previous
duty $D_{k-1}$. The panel voltage then drifts toward $V_\text{oc}$ and the tracker fails.

## Handshake

```mermaid
sequenceDiagram
    participant Pi
    participant Pico
    Pi->>Pico: set duty D
    Note over Pico: clear MEAS_*, clear DUTY_SETTLED, update PWM
    Note over Pi: wait 15 ms
    Note over Pico: wait 2 ms, watch Vin, sample 20 ms
    Pi->>Pico: CMD_READ_MEASUREMENT (0x02)
    Pico-->>Pi: is_settled = 1, V, I, Vout
```

1. The Pi sends $D$. The Pico clears its results and updates the PWM.
2. The Pi waits 15 ms, then polls every 4 ms, at most 150 ms. It resends once. Then `read()` returns NaN.
3. The Pico waits 2 ms. It watches Vin in an 8-sample window until the drift is below 50 mV (at most 20 ms).
4. It takes 25 samples, 800 µs apart. It drops the 4 lowest and 4 highest and averages the other 17.
5. It holds one result and sets `DUTY_SETTLED`. The Pi reads it with `0x02`. The flag then clears.

The host does no filtering. In `MppTracker` mode the sensor tasks run only on a trigger.

## Why 20 ms of samples

- A lamp on 50 Hz mains gives 100 Hz light ripple, about ±30 to 50 mV on the panel.
- 25 samples × 800 µs = 20 ms covers two ripple periods, so the ripple cancels.
- The trimmed mean removes switching spikes.

## Settling time

- A 1000 µF input capacitor made the settling take about 100 ms.
- The fix: a 22 µF low-ESR input capacitor (22 to 100 µF is enough).
- `settling_time_s` (default 0.03) above 0 waits for the settled flag. `0.0` is raw mode, used by
  `scripts/sepic_step_response.py` (every 3 ms).
- With $\Delta D = 0.002$, P&O holds $V_\text{mpp} \approx 14.30$ V with less than 0.6% error,
  a swing of about 1.0 V.

Measured settling times with the notch, 10 Ω load:

| Duty | 0.40 | 0.45 | 0.50 | 0.55 | 0.60 | 0.70 |
| --- | --- | --- | --- | --- | --- | --- |
| Time (ms) | 41.1 | 45.6 | 42.0 | 44.5 | 42.1 | 42.0 |

Mean 42.9 ms: 22.9 ms power stage plus 20 ms window.
At $D = 0.50$ and Vin 13.74 V the output peaks at 14.53 V, about 21.1 W.

## ADC range comparison

| Range | Divider | Full scale | LSB | Ripple (mV pp, three points) |
| --- | --- | --- | --- | --- |
| Full | 23.5× | 75.6 V | 23.5 mV | 94 / 212 / 517 |
| Low | 8.5× | 27.3 V | 8.5 mV | 43 / 51 / 77 |

See [ADC calibration](calibration.md) to change the range.
