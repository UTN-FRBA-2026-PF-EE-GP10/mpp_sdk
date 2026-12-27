# Why this dataset exists

Start here. [README.md](README.md) has the result tables. The field meanings are the same as in the
[guide of the comparison dataset](../two_panels_50R_20261226_comparison/GUIDE.md).

## The question

The [recall test](../two_panels_50R_20261226_recall/GUIDE.md) showed that AEE accepts a remembered point that now
gives much more power. AEE v2 also rejects such a point, and tracks with twice the duty step. Is AEE v2 better
than AEE on the bench?

We wrote the plan
[before the run](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/issues/304#issuecomment-8092555578).

## The test

- Panel B at 57 degrees (two peaks). Same panels and load as the other datasets.
- Static part: 11 rounds of 15 s runs, lamp at 59 %. Each round runs both versions, in random order.
- Recall part: 7 rounds of 25 s runs. The lamp changes every 5 s: 59 %, 35 %, 59 %, 35 %, 59 % lamp power.
- Main test, fixed before the runs: AEE v2 minus AEE, on the energy of the whole recall run, paired by round
  (exact Wilcoxon, 7 pairs). The static part is descriptive.

## What it shows

| Static part, median of 11 runs | AEE | AEE v2 |
|--------------------------------|-----|--------|
| Power kept [% of best] | 100.3 | 97.8 |
| Energy harvested [% of a perfect tracker] | 96.5 | 94.3 |
| Power ripple [W] | 0.099 | 0.159 |

- Main test: AEE v2 minus AEE is -1.0 points of energy, p = 0.81. **AEE v2 is not better.**
- With constant light AEE is ahead on these three values. The larger step gives more ripple.
- AEE stays the tracker of this work. AEE v2 is not tuned again from this data.

## What we may not say

- We may not say which of the two changes causes the loss. Both changed at once.
- We may not say that AEE v2 is worse in changing shade. The bench did not test the shade cases where the
  simulation gave AEE v2 its gain.

## Limits

- One night, one shade shape, one light source.
- The link between the Pi and the Pico was worse than in the other datasets: 7 of 36 runs have more than 10 bad
  frames (3 of AEE, 4 of AEE v2), and one AEE v2 run has a gap of 0.8 s. All runs stay counted, as planned.
