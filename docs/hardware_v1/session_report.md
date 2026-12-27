# Session Report (PDF)

The session report is a PDF with the measurement results of one bench session. It is built with LaTeX. The layout
is a hand-written template, so you can change it without touching Python.

## Install

The report needs a system TeX Live. It adds no Python dependency apart from numpy and matplotlib, which the
`all` extras already install.

On Debian or Ubuntu:

```bash
sudo apt install latexmk texlive-latex-base texlive-latex-recommended \
  texlive-fonts-recommended texlive-latex-extra
```

Packages the template uses and where each one comes from:

- `texlive-latex-base`: `fancyhdr`, `tabularx`, `longtable`, `hyperref`, `geometry`, `graphicx`, `textcomp`.
- `texlive-latex-recommended`: `booktabs`, `microtype`, `xcolor`, `float`, `caption`.
- `texlive-latex-extra`: `needspace`.
- `lmodern` (pulled in by `texlive-fonts-recommended`): the Latin Modern font.

`latexmk` is optional. Without it the build runs `pdflatex` twice.

## Build a report

From a saved session:

```bash
uv run mpp-sdk session-report SESSION_ID -o report.pdf
```

From a folder with `session.json`, `curve_*.json` and `run_*.json` (for example the data under `data/bench/`):

```bash
uv run mpp-sdk session-report --from-dir data/bench/two_panels_50R_20261017 -o report.pdf
```

Add `--keep-tex DIR` to also copy the `.tex` project to `DIR`. Then run `pdflatex report.tex` there to try
a template change.

In Python:

```python
from mpp_sdk.reports import build_session_report, load_from_libraries

build_session_report(*load_from_libraries("SESSION_ID"), "report.pdf")
```

## Server endpoint

`GET /api/sessions/{session_id}/report.pdf` builds the report from the server libraries and returns the PDF.

- Only one build runs at a time. The server runs it in a worker thread.
- Unknown session: 404. No TeX installed: 503, and `detail` holds the install hint.
- The Pi needs the same TeX packages as the host.

## Export the data

The data of a session can go to the repository as one scrubbed folder. See "Export a session" in
`data/README.md` for the command, the scrub rules and what you must check by hand.

- CLI: `uv run mpp-sdk session-export SESSION_ID --out data/bench/NAME`.
- Server: `GET /api/sessions/{session_id}/bundle.zip`. Unknown session: 404. The scanner finds something
  that the scrub missed: 422, and `detail` names the files and patterns, not the private text.
- Web page: the Report step has a button "Download the data (scrubbed)".
- The folder reads back with `mpp-sdk session-report --from-dir`.
- The folder also has `metrics.csv` and `stats.csv` (see below).

## Result section

The first section of the PDF is "Result". The web page and the "Results" section of the export `README.md` give
the same words and numbers. There is one block for each angle of panel B and one for the dynamic lamp.

Numbers:

- 100 %: the best point of the reference curve, at the time of the run (interpolated between the sweep before
  and after the group of runs). A run can be above 100 %.
- Time to 95 %: the first moment from which the power stays at 95 % or more for 2 s. Dips shorter than 0.25 s
  are ignored.
- Power kept: the mean of the last 30 % of the run.
- Energy harvested: the energy of the whole run, start included, against a perfect tracker.
- Time back after a light change: from the step until the power holds 95 % of the new best power for 2 s. The
  search starts at the first dip below it that lasts 0.5 s or longer. A dip ends only when the power stays
  at or above 95 % for 0.25 s. With no such dip the time is 0.0. A run that ends in a dip of 0.25 s or more
  has no time. The time includes the time that the lamp needs to change.
- Only a step to more light is informative. After a step to less light the old power is above the new target.
- Each number is the median of the counted runs, with the lowest and the highest run. A run without a time
  counts as slower than all others.
- Times by start duty: given when the runs of one method started at two or more duties.

Runs that are left out, with the reason under the block:

- Runs that were stopped early, failed or were skipped, or that have no reference curve or unusable samples.
- No light: the median power is below 5 % of the reference, and in more than half of the samples the current is
  less than half of the curve current at that voltage. A tracker parked at $V_{oc}$ is counted.
- Dropout: for 0.3 s or longer the current is less than half of the curve current at that voltage.
- Dynamic lamp, first 3 s of each light level (less for a short level): for 0.3 s or longer the current is less
  than 10 % of the lower of the two curves around the step.

The result tables, the other static PDF tables, `metrics.csv` (column `status`) and `stats.csv` leave out the
same static no-light and dropout runs. The table of each run marks them "(left out)". The section "Dynamic lamp
scenario" does not grade an aborted, no-light or dropout run. The table of runs gives the reason.

A block with no usable run is still shown, as "No run can be used" or "Not measured", with the reasons.

Text and winners:

- Local peak: the run keeps less than 95 %, the curve has more than one peak, and the run ends near a lower
  peak (within 10 % of $V_{oc}$) with at least 80 % of the power of that peak.
- Too close to tell: the medians differ by less than 1 point (power, energy) or 1 s (time).
- Also too close: the best run of a method reaches the median of the leader, and the medians differ by less
  than 5 points or 5 s. This rule does not apply to a method with different start duties.
- No winner is marked when a method has fewer than 3 counted runs.

## Results by angle

For a session by passes, the PDF and the CSV files give the same numbers.

- Reference of a run: $P_{mpp}$ interpolated between the sweep before and after its pass.
  The position of the run comes from the planned durations, because a bundle keeps only dates.
- Primary result: steady-state efficiency. Secondary: whole-run efficiency, settling time,
  start-up energy loss, power ripple, voltage ripple, global peak hit (5 % band).
- Per angle: median and interquartile range for each algorithm, a Friedman test over the passes,
  exact Wilcoxon signed-rank tests for all pairs with Holm correction, and Hodges-Lehmann intervals.
- At 90 degrees (one peak): equivalence test with a margin of 1 percentage point
  (`EQUIVALENCE_MARGIN_PP`). It was fixed before the first campaign data.
- A missing, aborted or left-out run drops its pass from the Friedman test, and only from the pairs of that
  algorithm. Each pair reports its own n.
- The PDF warns when the passes are too few for any pair to be significant after Holm.
- A run that never settles is censored at the longest run duration. `stats.csv` has a `settled` count.
  A censored value in a settling summary has a `>` sign. A settling comparison with a censored run has a `note`.
- Runs with different start duties of one algorithm are counted together.
- Runs above 100 % of the reference are kept, not clipped, and marked (`above_reference`).
  Causes: coarse sweep points, lamp drift, bad readings.
- `metrics.csv`: one line for each run, with `algorithm`, `b_angle`, the algorithm settings and the
  link counters (`bad_frames`, `suspect_readings`, `settle_failures`, `step_period_max_ms`).
- Each angle of the PDF gives the totals of the link counters. Check them before you use the results.
- `stats.csv`: median, quartiles, minimum and maximum, and the tests. Only the primary metric uses
  the exact Friedman test.
  The tests of the other metrics are exploratory.
- The exact tests take some seconds for each angle.
- For `mpp-sdk compare-anova`, use `--csv metrics.csv --scenario-col b_angle --metric eta_ss_pct`.
  Remove the lines with `status` other than `ok` first.

Rebuild the two CSV files from the library or from a downloaded folder:

```bash
uv run mpp-sdk session-tables SESSION_ID --out tables
uv run mpp-sdk session-tables --from-dir data/bench/NAME --out tables
```

## What is in the report

- The Result section (see "Result section").
- Title block, setup fields and the checklist steps that are not done.
- For each reference curve: I-V and P-V figure, power over time, trajectories on the P-V curve and a table of
  metrics per run.
- A table of median and range (lowest, highest) for each algorithm that has two or more runs on a curve.
- For a session by passes: groups in time order, a table by treatment over all passes, and a table of
  the drift between the sweeps before and after each pass.
- For a session by passes, the results of each angle of panel B (see "Results by angle").
- A separate section for the dynamic lamp scenario (S3), when the session plan has runs with a lamp profile.
- Method notes (definitions of the metrics), open questions, session notes and the settings of each run.
- A red banner if any record is not from the real converter.

The reference power $P_{mpp}$ is the best point of the linked sweep. A run can reach more than 100 %
of it. The value is not clipped. It is marked in the table.

- A run that cannot be graded (no samples, NaN values, no reference power) gets a row that says
  "not graded" and the reason. It is not left out.
- The hit test uses a band of 5 % around the global best. A run above the band is not a hit.
- Times in the tables are counted from the start of the run record, as in `bench_session_metrics.md`.
- Tables that grow with the data are `longtable`s. They break over pages and repeat their header.
- The build fails with an error if TeX cuts content at the bottom of a page (`Overfull \vbox`) or loses a
  figure or table (`Float(s) lost`). A report is never silently incomplete.
- One time limit of 90 s covers all TeX passes.
- Error messages show file names only, not local paths.

## Dynamic lamp scenario

The section is built from the plan items that have a `lamp_profile`. The report analyses these runs apart from
the static runs, and their calibration sweeps do not appear in the static curve section.

- The reference power of a plateau is the $P_{mpp}$ of the calibration sweep at that lamp level.
- It is the mean of the sweep before and the sweep after the runs when both exist. With one sweep, that sweep
  is used and the table says so.
- If the two sweeps differ by more than 5 % of their mean, the plateau is flagged. The lamp or the panel
  drifted, so the reference is uncertain.
- The reference over time $P_{ref}(t)$ is constant on each plateau. The first plateau also covers the time
  before it and the last one the time after it.
- A run that was aborted is saved, but the runner does not store its run id in the session results. The report
  finds it by the label of the planned item. It is graded on the plateaus it reached and is shown once, in
  this section, never in the static section. If it has no usable samples, the row says "not graded" and why.
- A reference power of zero or less counts as no reference.
- A plateau with no calibration sweep is not graded. A run that reaches it gets no $\eta_{dyn}$.
- Plateau times are counted from the start of the run record. The runner starts the run after the warm-up and
  sends each lamp command at the first poll after a plateau start. The record has no marker of the real step
  times, so the alignment is nominal. The report says so.

Metrics:

- $\eta_{dyn}$: energy of the run over the energy of $P_{ref}(t)$, in the same time span.
- Per plateau: tail mean over $P_{ref}$, hit (5 % band), re-acquisition time $T_{reacq}$ (not for plateau 1)
  and the energy lost below $P_{ref}$ until the power is back in the band.
- After a downward step, $T_{reacq}$ is 0 by definition: the power of the higher level is already above the
  band of the new level. The table shows "n/a" there. Only the upward step (30 % to 100 %) is informative.
- A plateau that the run did not reach to its end is not graded. An aborted run still has the plateaus it
  reached.
- Per algorithm: median and range of $\eta_{dyn}$ and of the plateau values, and the hit counts.
- Figures: power over time with the reference staircase, one panel per algorithm, at most three per figure.

## Change the layout

- Edit `mpp_sdk/reports/templates/report.tex`. It has no Python formatting.
- Values the report shows (title, date, counts) are macros in a generated `macros.tex`, for example `\rptSessionTitle`.
- Table rows are generated. The template only sets the column headers and widths.
- Figures are in `fig/*.pdf`. Their code is in `mpp_sdk/reports/figures.py`.

## Safety of record text

Text from records (titles, notes, labels) is escaped before it enters a `.tex` file. It is never used as a file
name or a command. TeX runs without shell escape and cannot open files outside the build folder.
