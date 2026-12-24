# Board checks without light, 2026-12-24

Real Pi, Pico and dimmer board. Lamp mains unplugged. Panels not lit.

## Dimmer Test 0

`scripts/dimmer_bench.py --auto-only`: all 8 checks passed. Results: `dimmer_test0.json`.
The checks that need a person (unplug, reset) were not run.

## Firmware SPI watchdogs

State read back from the Pico (`SpiMcuSource.output_state`) while it drove 0.3 duty:

| Action from the Pi | Gate held at 0 |
| --- | --- |
| Drive 0.3 | no |
| Write duty 0 | yes |
| 1 s without any SPI frame | yes |
| 1 s of frames with a bad CRC (49 frames) | yes |
| 0.2 s of frames with a bad CRC | no |

After each case, a new valid duty drove the gate again.

## Closed loop and sweeps

- P&O for 10 s: ran to the end, 214 samples, saved.
- P&O, Stop after 3 s: ended as `stopped` within 1 s. Duty after Stop was not read back.
- Demo sweep on the Pico, 3 times: 40 points each, 10.6 to 11.3 s.
- Real sweep, dark: no points (expected, the open-circuit voltage is too low).
- Automatic campaign: paused on the first reference curve with
  "the dimmer did not fire the lamp", as expected with no mains.

## Not covered

SPI cable pull, INA229 failure, relay release time, everything with light or mains.
