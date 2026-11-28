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

- `texlive-latex-base`: `fancyhdr`, `tabularx`, `hyperref`, `geometry`, `graphicx`, `textcomp`.
- `texlive-latex-recommended`: `booktabs`, `microtype`, `xcolor`, `float`, `caption`.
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

## What is in the report

- Title block, setup fields and the checklist steps that are not done.
- For each reference curve: I-V and P-V figure, power over time, trajectories on the P-V curve and a table of
  metrics per run.
- A table of mean and standard deviation for each algorithm that has two or more runs on a curve.
- Method notes (definitions of the metrics), open questions, session notes and the settings of each run.
- A red banner if any record is not from the real converter.

The reference power $P_{mpp}$ is the best point of the linked sweep. A run can reach more than 100 %
of it. The value is not clipped. It is marked in the table.

## Change the layout

- Edit `mpp_sdk/reports/templates/report.tex`. It has no Python formatting.
- Values the report shows (title, date, counts) are macros in a generated `macros.tex`, for example `\rptSessionTitle`.
- Table rows are generated. The template only sets the column headers and widths.
- Figures are in `fig/*.pdf`. Their code is in `mpp_sdk/reports/figures.py`.

## Safety of record text

Text from records (titles, notes, labels) is escaped before it enters a `.tex` file. It is never used as a file
name or a command. TeX runs without shell escape and cannot open files outside the build folder.
