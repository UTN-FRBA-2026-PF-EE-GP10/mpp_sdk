# Why this dataset exists

Start here. [README.md](README.md) has the result tables and the known limits. The field meanings are the same
as in the [guide of the comparison dataset](../two_panels_50R_20261226_comparison/GUIDE.md).

## The question

AEE remembers the peaks it found. Does that memory help when the same light comes back?

The comparison session cannot answer this: in its static runs the light never changes, and its changing-light
block has only 3 runs for each tracker. So we added a test made for the question, and we wrote the plan
[before the first run](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/issues/304#issuecomment-8083611847).

## The test

- Panel B at 57 degrees (two peaks). Same hardware and load as the comparison session.
- One run is 25 s. The lamp changes every 5 s: 59 %, 35 %, 59 %, 35 %, 59 % lamp power.
- Five variants, 7 rounds, each variant once in each round, in random order.
- `AEE no memory` is AEE with `memory_size=0`. The only difference from AEE is the memory.
- Main test, fixed before the runs: AEE against AEE no memory, on the energy of the whole run.
- The duty floor is 0.05 here. The other datasets use 0.10.

## What it shows

| Variant | Energy harvested, median [% of a perfect tracker] |
|---------|---------------------------------------------------|
| AEE | 87.0 |
| AEE no memory | 84.4 |
| PSO | 83.9 |
| P&O | 82.4 |
| Scan&Track | 79.5 |

- AEE minus AEE no memory: +2.6 points, p = 0.22. **This is not significant.**
- No other difference with AEE is significant.

## What we may not say

- We may not say that the memory of AEE helps. This test did not show it.
- We may not say that AEE comes back to a known light at once. In 21 returns, AEE was back at 95 % in 18 (1.6
  to 3.0 s), and AEE without memory in 13 (0 to 3.4 s). This was counted after the data was seen, so it does
  not show that the memory helps.
- Do not compare these numbers with the other datasets: the runs, the light and the duty floor differ.
- The result stays in the repository because it was a planned test. A negative result is a result.

## Limits

- The lamp command times were not recorded. The analysis assumes that each light change is 1 s early.
- The lamp needs about 1 s to change, and each light lasts only 5 s.
