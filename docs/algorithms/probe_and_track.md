# Probe and Track (global MPPT)

**Simulation only. This tracker did not run on any converter.** Results:
[Probe&Track: a three-point probe, then P&O](../results/probe_and_track.md).

## Idea

Partial shading gives several maxima. A full search costs many steps. Probe&Track measures only a few fixed duties,
keeps the best one and climbs from there with P&O.

## Steps

1. **Probe.** Command 0.15, 0.35 and 0.55, one after the other, clamped to the duty limits. After a jump of more
   than 0.1 in duty, wait one extra control period before the reading.
2. **Track.** Jump to the probe with the most power and run fixed-step P&O from it.
3. **Restart.** Probe again when the power changes by more than 30 % for 2 steps. The rule and its code are shared
   with the other global trackers: see [Restart policy](restart_policy.md).

The first search takes 7 control steps with the default probes: a first step, three probes and the waits.

## Where it fails

The tracker finds the best peak only if P&O can climb to it from the best probe. It fails in two cases:

- No probe is in the basin of the best peak.
- A probe is in that basin, but low on its flank, and a probe on a lower hill reads more power.

The probes are duties, not voltages. With another load or another string, the same duty is another voltage. Set
`probe_duties` for the hardware, and check it with `scripts/probe_basins.py`.

## Implementation

`mpp_sdk.ProbeAndTrack(initial_duty, probe_duties, track_step, min_duty, max_duty, rescan_period,
restart_threshold, restart_samples)`.

State: the number of probes sent, a wait flag, the best duty and power, the embedded P&O and the restart detector.
It does not grow with the search.

- Integer port for the Pico: `firmware/mppt-probe`. It did not run on a Pico.
- Model: `quint/mppt/probe_and_track.qnt`.

## References

The idea of a coarse first stage and a local second stage is not new. See the prior work in the
[results page](../results/probe_and_track.md).
