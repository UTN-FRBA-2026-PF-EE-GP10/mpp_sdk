# Ideas and framing

Working notes for the thesis and a possible paper. These are not results and not promises.
Open work is in the [project tracker issue](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/issues/304).

## What the work is

Three parts, in this order:

1. A test rig: a real SEPIC converter, two panels in series and a dimmed lamp, with automated sessions.
2. A comparison of MPPT trackers on that rig, with equal settings effort and paired statistics.
3. One new tracker, the Ant-inspired Explore-Exploit (AEE).

The strongest part is the measured evidence, not the new tracker.

> We present a low-power test bench for MPPT algorithms, built on a real SEPIC converter, and use it
> to compare seven trackers under fixed partial shading and changing light. All trackers measure only
> voltage and current, and all get the same tuning effort.

## The new tracker

> Ant-inspired Explore-Exploit keeps a few past power peaks with a score that fades, as a pheromone
> trail does. After a power change it first tries the remembered peaks (exploit). If none of them is
> good enough, it searches the rest of the duty range (explore). Then it follows the peak with
> perturb and observe.

- Say that it is **not** Ant Colony Optimization. Expect questions about metaphor names.
- In simulation the gain comes mostly from the search. The memory adds about one point.
  Report this: show the tracker with and without memory.
- Memory lasts for one run. It can only help when a condition comes back inside that run.

### What we can claim

> We did not find a tracker that uses only voltage and current, keeps a few scored power peaks,
> checks them by measured power before it searches, and is tested on a real converter.

Do not write "the first MPPT with memory". Close work exists:

- Yamauchi 2019: fixed memory of old peaks with decaying scores, then modified P&O.
  It also needs irradiance and temperature, and it is simulation only
  ([doi](https://doi.org/10.5772/intechopen.79711)).
- NXP patent: stores the voltage of the maximum power point and restores it
  ([US8963368B2](https://patents.google.com/patent/US8963368B2/en)).
- A 2026 swarm tracker that reuses stored peaks
  ([doi](https://doi.org/10.1038/s41598-026-81108-6)).

This was a web search, not a database or patent search. Search IEEE Xplore and Scopus before you submit.

## The bench as a tuning platform

> The board can serve as a low-power platform to tune and validate MPPT algorithms. The same control
> logic could then run on a higher-power converter, after adjusting the parameters that depend on the
> power stage. This was not tested.

| Probably carries over | Must be tuned again |
| --- | --- |
| Relative thresholds: restart trigger, AEE `accept` and `margin` | Duty step sizes |
| Adaptive P&O gain (it is divided by power) | Control period (converter settling time) |
| The search logic | Fuzzy scales and duty limits |

A real installation also differs in the load (a battery holds the output voltage), in where the
tracker runs (the board firmware can run only AEE on
the Pico) and in its protections.

## Limits to state

> Changing shade was tested only in simulation, because the test bench cannot change the shade during
> a run. Testing it on hardware is future work.
>
> The lamp is not calibrated, so the results rank the trackers on this bench. They are not
> efficiencies under standard test conditions.

Also state:

- Panel temperature is not measured.
- Two small panels at a few watts, with a resistive load.
- Differences of a few percent between trackers are below what the bench can resolve.
  Say "not resolved", not "equal".
- Ten passes is the minimum for seven trackers with Holm correction.

## Fair comparison

> Each tracker was tuned with the same number of trials, on simulated runs of curves measured on
> this bench, to take the most energy while staying at 96 % or more of the maximum on single-peak
> curves. The settings were fixed before the bench session used to report the results.

The script is `scripts/tune_trackers.py`. Keep the curve files it used with the results.

- Why the 96 % rule: energy over short runs alone picks very large steps, which ripple around the peak.
  Show this trade-off, it is a result by itself.
- The tuning is in simulation. The settings then ran on the converter: see `data/bench/two_panels_50R_20261226_comparison`.

## Future work

- A servo or heater cover, to change the shade during a bench run.
- Simulate a panel with ten times the power and check which settings still work.
- A host that reads the weather and changes tracker settings. The tracker itself still reads only
  voltage and current.
- AEE additions, each with its own with and without test: exploration that adapts, a search far from
  the stored points, coarse then fine steps.
- The on-board AEE ran once with light (20 s, lamp 59 %, two panels): 200 steps, 0 duties different from
  Python, it stayed on the high peak. More runs and a comparison with AEE on the host are not done.
- A new AEE version with `two_sided_accept` and the current tracking step.
  AEE v2 changed both, and the larger step lost power on the bench.

## Deferred bench work

Skipped for now. They need an oscilloscope, a lab supply or a reference meter.

- Panel voltage and current against a reference meter, with the uncertainty.
- Gate and drain waveforms at both power peaks. They also confirm continuous conduction.
- Load power at both peaks, to report load power and not only panel power.
- The real value of the input capacitor. The schematic says 1000 uF, and the run data point to about 300 uF or less.
- Settling time after a duty step. It decides if the Pico must read later after a duty change.
- Lamp power, and the part ratings for two panels in series.

Before the next bench session:

- Flash the Pico and update the host. The firmware now reports current to 0.01 mA.
- Compare new runs only inside their own session.

Before the next lamp session: check the TRIAC heatsink, the enclosure, the RCD, earth and the fuse.
At the power used so far, the lamp can draw more than the board rating.
