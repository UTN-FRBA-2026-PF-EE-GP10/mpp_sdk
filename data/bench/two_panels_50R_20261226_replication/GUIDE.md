# Why this dataset exists

Start here. [README.md](README.md) has the result tables and the known limits. The field meanings are the same
as in the [guide of the comparison dataset](../two_panels_50R_20261226_comparison/GUIDE.md).

## The questions

The main claim of the comparison session is: on a shaded panel, AEE, PSO and Scan&Track find the best peak and
the local trackers often do not. A reader can doubt it in two ways:

1. It was measured once. Does it happen again?
2. P&O started from duty 0.35, 0.50 or 0.70. The best peak is near duty 0.12. Did P&O fail only because of
   where it started?

So we measured the static case again at 57 degrees, with panel B moved away and placed again after the
comparison session. P&O also started from 0.12. The plan was written
[before the run](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/issues/304#issuecomment-8083397712).

## The test

- Panel B at 57 degrees (two peaks). Same hardware, load and lamp as the comparison session.
- AEE, PSO, Scan&Track and P&O, 8 passes of 15 s runs.
- P&O: 2 runs from each start duty 0.12, 0.35, 0.50 and 0.70.

## What it shows

| Tracker | Runs on the best peak | Energy harvested, median [% of a perfect tracker] |
|---------|-----------------------|---------------------------------------------------|
| AEE | 8 of 8 | 96.2 |
| PSO | 8 of 8 | 94.4 |
| Scan&Track | 8 of 8 | 92.7 |
| P&O from 0.12 | 2 of 2 | 97.3 and 98.7 |
| P&O from 0.35, 0.50, 0.70 | 0 of 6 | 62 to 74 |

- The three global trackers found the best peak again in every run.
- P&O ends on the peak nearest to its start. From the right start it is as good as the best tracker, or
  better. It has no way to know the right start on an unknown panel.
- AEE harvested more than PSO (+1.9 points) and Scan&Track (+3.5 points), p = 0.047 for both (Holm). The
  comparison session had the same order.
- AEE against P&O on energy is not significant, because of the two runs from 0.12.

One Scan&Track run stopped at the start of the session, because the Pi could not read the dimmer status. The
session paused, the lamp turned off and the run was repeated. The cause is not known.

## What we may not say

- This is not an independent setup: same night, same panels and same lamp. It only shows that the result
  holds after panel B was placed again.
- It does not test the memory of AEE: the light does not change.
