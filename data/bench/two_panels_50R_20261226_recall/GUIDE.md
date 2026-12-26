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
- We may not say that AEE comes back to a known light at once, or more often than without its memory. The count
  of returns depends on the assumed lamp timing (see Limits). On return visits to 35 %, AEE got back to 95 % in
  7 of 7 runs and AEE without memory in 4 with the assumed 1 s, and 6 of 7 for both with 0 s.
- Do not compare these numbers with the other datasets: the runs, the light and the duty floor differ.
- The result stays in the repository because it was a planned test. A negative result is a result.

## Limits

- The lamp command times were not recorded. The analysis assumes that each light change is 1 s early. The real
  lead may be smaller, so recovery times are uncertain by up to about 1 s. The energy result of the main test
  stays at +2.6 points for any lead from 0 to 1 s.
- A known weakness of AEE was not fixed before the runs: it can accept a remembered point from another light if
  it is brighter now.
- **The test does not show whether AEE recognises a known light.** A replay of the 7 AEE runs (same duties as
  recorded) shows that AEE accepted a remembered peak 4 times, always on a return to 59 % with a point stored in
  the dim light. It never did so on a return to 35 %. The memory could still change the order of a search.
- P&O had 46 bad frames in its runs. The other variants had 2 to 9.
- The lamp needs about 1 s to change, and each light lasts only 5 s.
