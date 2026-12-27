# Opt-in tracker fixes

**The results on this page are from simulation.** `AEE v2` also ran on the bench
(`data/bench/two_panels_50R_20261226_aee_v2`). The other options did not.

Four weaknesses of the trackers are in the tracker issue. Each fix is a constructor option that is off by default.
The default trackers and `BENCH_TUNING` do not change. A test compares their duty sequences with the ones made
before this change (`tests/test_tracker_fixes.py`).

## Options

| Weakness | Option | Trackers |
| --- | --- | --- |
| 1. A brighter light confirms a remembered point | `two_sided_accept=True` | AEE |
| 2. A light change during a search is missed | `verify_tolerance=0.1` | Scan&Track, PSO, AEE |
| 3. The duty can stay at a limit | `escape_limits=True` | P&O, InCond, Adaptive P&O |
| 4. AEE climbs slowly and is weak with a low-voltage peak | no new code: a larger `track_step` | AEE |

- `two_sided_accept` also rejects a remembered point that gives more than `1 / accept` of its old power.
- `verify_tolerance` reads one duty before a search and again after it. The first search reads mid range.
  A restart reads the duty in use when it starts.
  A reading counts when two in a row differ by less than half the tolerance (at most 10 steps), so a converter
  that is still settling does not look like a change of light. If the power moved by more than the tolerance,
  the tracker searches again, at most two times in a row. Powers below a tenth of the best one are compared as
  that tenth.
- The check costs energy: about 8 to 13 steps (about 1 s) for each search in the noisy cases.
- It cannot see a change that moves the power of the checked duty by less than the tolerance.
- It can search again in steady light. Do not use it on the bench as it is.
- The value 0.1 was chosen before the runs. The agreement limit was changed once, from 3 % to 5 %, to lower
  the cost. The first version of this check read the best duty of the search and often searched again in steady
  light. This version replaced it after that result.

## Invariant test families

Runs that end below 85 % of the best power (lower is better). Panels are the integer tables of
`tests/test_tracker_invariants.py`, without noise. Scan&Track, PSO and AEE start at duty 0.5. P&O, InCond and
Adaptive P&O start at 0.9, at the upper limit. A local tracker is judged only where the last light has one peak.
`scripts/tracker_fixes_sim.py` makes all the tables of this page.

| Tracker | Variant | Steps | Ramps | Moving shade | Long runs |
| --- | --- | --- | --- | --- | --- |
| P&O, Adaptive P&O | default | 723/810 | 24/24 | - | 0/10 |
| P&O, Adaptive P&O | escape | 0/810 | 0/24 | - | 0/10 |
| InCond | default | 288/810 | 8/24 | - | 0/10 |
| InCond | escape | 0/810 | 0/24 | - | 0/10 |
| Scan&Track | default | 363/2430 | 8/72 | 24/24 | 0/20 |
| Scan&Track | verify | 168/2430 | 0/72 | 24/24 | 0/20 |
| PSO | default | 415/2430 | 5/72 | 24/24 | 0/20 |
| PSO | verify | 148/2430 | 2/72 | 24/24 | 1/20 |
| AEE | default | 412/2430 | 2/72 | 24/24 | 1/20 |
| AEE | two-sided | 319/2430 | 2/72 | 24/24 | 0/20 |
| AEE | verify | 250/2430 | 0/72 | 24/24 | 1/20 |
| AEE | two-sided + verify | 169/2430 | 0/72 | 24/24 | 0/20 |
| AEE | `track_step` x2 | 411/2430 | **3/72** | 24/24 | **4/20** |
| AEE | two-sided + x2 | 318/2430 | **3/72** | 24/24 | 0/20 |
| AEE | two-sided + verify + x2 | 168/2430 | 0/72 | 24/24 | 0/20 |

## Verify and the start duty

Step runs below 85 %, default to verify, of 2430. The first check reads mid range, so the result with verify does
not depend on the start duty. An earlier version read the start duty: from 0.1, near open circuit, it could not
see the light change and was worse than the default.

| Start duty | Scan&Track | PSO | AEE, two-sided |
| --- | --- | --- | --- |
| 0.1 | 363 to 168 | 415 to 148 | 310 to 169 |
| 0.3 | 363 to 168 | 415 to 148 | 372 to 169 |
| 0.5 | 363 to 168 | 415 to 148 | 319 to 169 |
| 0.7 | 363 to 168 | 415 to 148 | 412 to 169 |
| 0.9 | 363 to 168 | 415 to 148 | 324 to 169 |

These are totals. Verify also fails some runs that passed by default.

## Shade cases with noise

Energy against a perfect tracker [%], mean of 10 noise seeds (hits: runs on the side of the best peak).
The plant, the cases and the start duties are those of [shade_sim.md](shade_sim.md).

- `rising` is new: the unshaded curve at 40 % current, then full, two times. Scaling the current is an assumption.
- `change in search` is the mean power kept [%] after the curve changes at step 1 to 23, both ways.

Remake the table:

```sh
uv run python scripts/tracker_fixes_sim.py
```

| Tracker | Variant | changing | reversed | low_peak | rising | static57 | change in search |
| --- | --- | --- | --- | --- | --- | --- | --- |
| P&O | default | 91.3 (60/60) | 91.1 (31/60) | 74.1 (30/50) | 89.4 | 75.9 (1/30) | 90.5 |
| P&O | escape | 91.3 (60/60) | 91.1 (31/60) | 74.1 (30/50) | 89.4 | 75.9 (1/30) | 90.5 |
| Adaptive P&O | default | 92.9 (60/60) | 91.3 (40/60) | 71.9 (26/50) | 90.7 | 79.1 (11/30) | 93.3 |
| Adaptive P&O | escape | 92.9 (60/60) | 91.3 (40/60) | 71.9 (26/50) | 90.7 | 79.1 (11/30) | 93.3 |
| InCond | default | 91.4 (60/60) | 91.2 (31/60) | 74.1 (30/50) | 89.4 | 75.9 (1/30) | 90.6 |
| InCond | escape | 91.4 (60/60) | 91.2 (31/60) | 74.1 (30/50) | 89.4 | 75.9 (1/30) | 90.6 |
| Scan&Track | default | 91.9 (19/20) | 90.8 (20/20) | 87.5 (9/10) | 89.2 | 93.5 (10/10) | 98.3 |
| Scan&Track | verify | 89.7 (17/20) | 89.6 (18/20) | 87.0 (10/10) | 86.8 | 90.2 (10/10) | 98.1 |
| PSO | default | 93.5 (19/20) | 90.5 (18/20) | 90.3 (10/10) | 90.6 | 91.5 (9/10) | 95.8 |
| PSO | verify | 91.0 (18/20) | 89.8 (18/20) | 84.3 (9/10) | 88.0 | 89.8 (10/10) | 98.5 |
| AEE | default | 90.2 (20/20) | 83.0 (20/20) | 83.4 (10/10) | 78.5 | 95.2 (10/10) | 91.9 |
| AEE | two-sided | 90.2 (20/20) | 83.0 (20/20) | 83.4 (10/10) | 88.1 | 95.2 (10/10) | 91.9 |
| AEE | verify | 88.3 (20/20) | 83.2 (20/20) | 76.7 (8/10) | 77.0 | 92.6 (10/10) | 94.9 |
| AEE | two-sided + verify | 88.2 (20/20) | 83.2 (20/20) | 76.7 (8/10) | 86.1 | 92.6 (10/10) | 94.9 |
| AEE | `track_step` x2 | 93.1 (20/20) | 93.5 (20/20) | 93.3 (10/10) | 91.4 | 94.9 (10/10) | 98.0 |
| AEE | two-sided + x2 | 93.0 (20/20) | 93.3 (20/20) | 93.3 (10/10) | 91.8 | 94.9 (10/10) | 98.0 |
| AEE | two-sided + verify + x2 | 90.7 (20/20) | 92.4 (20/20) | 90.9 (10/10) | 89.0 | 92.3 (10/10) | 98.0 |

## Steady light with verify

The light does not change. 30 noise seeds, 200 steps (21 s), frozen settings. Energy is the mean power of the whole
run against the best power [%].

| Tracker | Light | Runs that search again | Energy default | Energy verify |
|---|---|---|---|---|
| Scan&Track | clear 100 % | 4/30 | 94.0 | 90.4 |
| Scan&Track | clear 40 % | 0/30 | 90.7 | 86.3 |
| Scan&Track | clear 10 % | 15/30 | 23.2 | 20.7 |
| Scan&Track | shaded 100 % | 4/30 | 94.7 | 91.4 |
| Scan&Track | shaded 20 % | 1/30 | 77.8 | 71.9 |
| PSO | clear 100 % | 1/30 | 95.3 | 92.2 |
| PSO | clear 40 % | 1/30 | 92.0 | 86.6 |
| PSO | clear 10 % | 7/30 | 25.1 | 22.9 |
| PSO | shaded 100 % | 3/30 | 94.2 | 92.0 |
| PSO | shaded 20 % | 0/30 | 79.0 | 73.3 |
| AEE | clear 100 % | 5/30 | 94.6 | 90.9 |
| AEE | clear 40 % | 0/30 | 93.1 | 88.7 |
| AEE | clear 10 % | 11/30 | 26.1 | 23.8 |
| AEE | shaded 100 % | 4/30 | 96.1 | 93.3 |
| AEE | shaded 20 % | 0/30 | 79.8 | 74.1 |

The check sometimes searches again in steady light: 56 of 450 runs, most of them at clear 10 %. Noise and a
converter that is still settling can move the checked duty by more than 10 %. The energy loss is the time of the
checks: the run has one search, so the cost is a large part of a 21 s run and a smaller part of a longer one.
**Do not use `verify_tolerance` on the bench as it is.** Only the noise and settle times of `shade_sim.py` were
run here. With more noise or a slower converter, expect more false searches.

## Bench noise

In the published bench runs of 2026-12-26 with a fixed lamp (186 runs, 13740 pairs), two readings of one duty 1.5 to
4 s apart differ by more than 5 % in 0.33 % of the pairs, and by more than 10 % in none.
`uv run python scripts/bench_noise.py data/bench/two_panels_50R_20261226_{comparison,recall,replication}` makes
these numbers. With the later AEE v2 session added, it is 0.83 % of 15408 pairs, and still none over 10 %.

This does **not** say how often the check would search again on the bench. The same count on simulated clear light
also shows no pair above 10 %, while verify still searches again in some of those runs. The bench readings are near
the tracked duty. They are not taken right after a search, or in very low light.

## What the numbers say

- **Limit escape** removes the failures at the duty limit in the families. It changes nothing in the noisy cases,
  because noise already moves the duty. It matters only for very quiet readings. Fuzzy has no such option.
- **Two-sided accept** passes the test for a peak of another shading and helps when the light rises
  (78.5 to 88.1). It changes nothing in the other noisy cases.
- **Verify** finds most light changes during a search in the noise-free family. Step cases below
  85 % go from 363 to 168 (Scan&Track), 415 to 148 (PSO) and 319 to 169 (AEE with two-sided accept), of 2430.
  The step runs that still fail with a change during a search read powers within the tolerance at the checked
  duty, so this check cannot see them. The other failures are changes outside a search that the power-change
  detector does not see.
- **Verify has a price, and was not tested on the bench.** It searches again in 56 of 450 steady-light runs. It
  loses 2 to 6 points of energy in steady light, and most noisy shade cases are lower with it. In the noisy
  "change in search" column Scan&Track gains nothing. PSO goes from 0 to 1 failed long run. It does not help the
  moving shade.
- **Two-sided accept** removes every failure that comes from a remembered point **with the frozen settings and
  without noise**: in the step family AEE with it fails exactly the same runs as AEE with no memory (319 of 2430
  from start 0.5, against 412 by default). With noise, or with other `accept` or `rescan_period` values, a few
  runs differ.
- **Two-sided accept with `track_step` x2** is the candidate for the slow climb of AEE. Without the check it keeps
  the noisy results of x2 alone (within 0.4 points), has no failed long run (4 of 20 for x2 alone), and fails 318
  step runs against 412 by default. It fails one more ramp run than the default (3 against 2 of 72).
- **Adding verify to it is worse** in most noisy cases, because of the cost of the check, but it cuts the failed
  step runs from 318 to 168.
- **AEE step size:** a step that doubles while the direction repeats was tried (up to 4 times `track_step`).
  It was dropped: a plain `track_step` x2 did better in the changing, shaded first, low-voltage and rising cases.
  The plain larger step has a cost in the noise-free families (long runs 1 to 4 of 20) unless two-sided accept
  is also on. It loses a little on the static 57 degree case (95.2 to 94.9).
- A larger step is a tuning choice. The frozen settings stay. A new value needs tuning on tune curves,
  with the same budget for every tracker.

## AEE v2

`AEE v2` is the frozen AEE with `two_sided_accept` on and `track_step` x2 (0.0112).
The frozen `AEE` does not change. The factor of 2 was picked by hand, from the results above.
The `aee-v2` preset runs both arms in turns on the bench. It ran once: AEE v2 was not better
(`data/bench/two_panels_50R_20261226_aee_v2`).

A retune of the other parameters, with `two_sided_accept` fixed on and the same curves, seed and budget as
the frozen tuning, was also done. It failed 265 step runs, but it did worse than the frozen AEE in the
changing, reversed and low-voltage cases, and it kept the slow climb. It was not chosen.

## Not covered

- No bench run of the options other than the two settings of `AEE v2`. No Quint model of the new options.
- The check cannot see a change below a tenth of the best power. At mid range on the 50 Ohm bench runs of
  2026-12-26, the power was only about 0.2 of the best, so what the first check sees depends on load and light.
- The options are not in the session presets, except as the two settings of `AEE v2`.
- The verify tolerance was not swept. Other noise levels and settle times than those of `shade_sim.py` were not run.
- The check after a restart reads the tracked duty. No other choice of that duty was tried.
- The families are not a proof. The checks per step were off when the family counts were made.
