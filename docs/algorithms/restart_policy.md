# Restart Policy (Global MPPT re-triggering)

## Why a trigger policy

A global search (`ScanAndTrack`'s full duty sweep, or a PSO pass) physically
drives the converter across its range: exploration costs energy, so it cannot
run continuously. After the search hands off, the controller is a plain local
tracker (`PerturbAndObserve`) and cannot escape a local maximum once the
shading pattern changes again. The open question is *when to search again* -
it moves the results more than the choice of search itself. Two mechanisms,
both on the controller side and both fed only by $(V, I)$, answer it: a step
detector and a periodic backstop.

## Step detector

`PowerChangeDetector` (`mpp_sdk/algorithms/restart.py`) watches
$P = V\,I$ during tracking and restarts the global search when the power has
deviated from its reference by more than `threshold` (relative, default
20 %) for `samples` consecutive steps (default 3) - the classic $|\Delta
P|/P$ restart condition used by PSO-MPPT schemes [Liu et al. 2012].

- **Arming after reset**: after a reset (construction, or right after a
  search hands off) the detector follows the raw samples until `samples`
  consecutive readings agree within the band, then arms. This makes it
  immune to the electrical settling transient after the jump to a
  newly-found peak, with no plant-specific hold-off constant needed.
- **In-band reference follow**: once armed, the reference follows the power
  only while it stays inside the band (an EMA; `smoothing=1.0` by default
  pins it to the last in-band sample). The converter's own continuous
  transients and slow irradiance ramps - which the local tracker follows on
  its own - never trigger a restart.
- **Step detector, blind to ramps**: a change that creeps in over many
  control periods is followed, not flagged. An abrupt shading change is a
  discontinuity and fires within `samples` steps.
- State is three scalars (`_ref`, `_count`, `_armed`), plus three fixed
  configuration values (`threshold`/`samples`/`smoothing`), and the
  update is branch-light -
  MCU-portable by design. See the `PowerChangeDetector` docstring in
  `mpp_sdk/algorithms/restart.py` for the authoritative behavior; this
  page is explanatory.

## Periodic backstop

The detector has one blind spot: a new, higher peak appearing elsewhere
while the tracked power barely moves (e.g. shade swapping from one panel to
another in a series string). The `rescan_period` backstop covers it by
re-running the search every $M$ control steps unconditionally:

$$\text{if } (\text{steps since last scan}) \ge M \;\Rightarrow\; \text{restart the search.}$$

It bounds the worst-case trapped time to one period, at the price of one
search's energy cost per period.

## Choosing the period: expected-loss model

`harness/compare_rescan.py` sweeps `rescan_period` over {250, 500, 1000,
2000, off} for the global trackers on the cyclic schedule and derives the
optimum from first principles, then checks it against the measurement. The
loss, as a fraction of available energy, is modelled as

$$L(P) = \frac{A}{P} + B \cdot P,$$

where the first term is the search tax and the second is trap exposure:

- **$A$ (search tax)**: a periodic re-search costs a fixed energy $e_s$.
  This is measured in a steady-full-sun calibration run where re-scanning
  is the *only* loss (backstop off vs. backstop on every `CAL_PERIOD`
  steps, same unchanging condition): the extra energy lost, divided by
  the re-search count, gives $e_s$. Over $N$ schedule steps there are
  about $N/P$ periodic re-searches, so $A = e_s \cdot N / E_\text{available}$.
- **$B$ (trap exposure)**: with the backstop off, stealth traps cost a
  fraction $L_\text{off}$ of the available energy (measured on the same
  backstop-off run used for the calibration above). A trap persists until
  the next periodic re-search, on average $P/2$; for periods below the mean
  plateau length $D$ the exposure scales with $P$, so $B = L_\text{off} /
  D$.

Minimising $L(P)$ gives the derived optimum

$$P^\star = \sqrt{A / B} \approx 1271 \text{ control steps}.$$

The sweep on the cyclic schedule (class defaults, `track_step` 0.001):

| `rescan_period` | Scan&Track eta / traps | PSO eta / traps |
| --- | --- | --- |
| 250 | 91.47 % / 10 | 86.17 % / 14 |
| 500 | 93.74 % / 5 | 90.92 % / 8 |
| 1000 | 94.54 % / 6 | 93.19 % / 10 |
| 2000 | 94.51 % / 2 | 93.37 % / 7 |
| off | 94.57 % / 4 | 94.03 % / 5 |

Traps are out of 30 plateaus. The data do not show a clear best period:

- For Scan&Track, eta at 1000, 2000 and off differs by less than 0.1 points. It does not peak at 1000.
- For PSO, eta is highest with the backstop off.
- A period of 250 is clearly worse. Each sweep is a window in which a shading change can go undetected.
- The model predicts a flat optimum near 1271 steps, but this schedule does not test it well.

The default period stays at 1000. The reason is the bound on trapped time for a change that the detector
cannot see, not an energy gain on this schedule. `harness/compare_rescan.py` regenerates the table and the
figure (`harness/output/compare_rescan.png`).

## Measured behavior

Local trackers (no restart policy) trap in roughly half the shaded plateaus
of the cyclic schedule, settling at 44-66 % of available power on those
traps (`docs/methodology.md`). The configured global trackers
(`rescan_period=1000`, detector on) cut traps to a handful at the price of
up to ~1 s re-acquisition when only the backstop can free them.

Stochastic search is measured the same way, over seeds rather than periods:
`harness/compare_seeds.py` runs PSO (8 particles, `rescan_period=1000`) over
30 seeds on the cyclic schedule and reports eta **91.3 % +/- 1.1** and
**9.5 +/- 1.8** trapped plateaus, against the deterministic Scan&Track at
**94.5 %** eta and **6** traps with zero variance. The best PSO seed (93.2 %)
is below Scan&Track in eta. Scan&Track also removes the seed-to-seed variance.
That is why it is the MCU deployment candidate - see `scan_and_track.md` and
`particle_swarm.md` for the per-algorithm detail.

## References

Liu et al. (2012), *A PSO-based MPPT for PV under partial shading*, IEEE
TEC.
