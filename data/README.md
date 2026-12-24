# Data

- `data/plecs/` - generated simulation reference curves (panel I-V lookup
  tables for the PLECS plant-vs-plant comparison). Not measured data; see
  `data/plecs/README.md`.
- `data/bench/` - bench measurements, one CSV per run, written by
  `scripts/duty_sweep.py` (columns: duty, V in, I in, V out from the ADC,
  V out from the meter, sample count, load in ohms). 2026-09-19, 10 Ohm
  load, supply on the input:
  - `duty_sweep_10R_20260919T154546Z.csv` - D 0 to 0.45 at 5 V in. From
    D = 0.30 up, V out runs ~0.3-0.4 V below `V_in * D / (1 - D)` (the
    output diode drop); below that the gap shrinks, and at D = 0.05 V out
    is slightly above the ideal ratio. Efficiency rises from 43 % at
    D = 0.10 to 82 % at D = 0.45 (1.3 W in).
  - `duty_hold_D045_5Vin_10R_20260919.csv`,
    `duty_hold_D040_12Vin_10R_20260919.csv` - long holds with the meter
    reading typed in: ADC 3.221 V against 3.2 V, and 7.006 V against
    7.00 V (86 % efficiency at 5.7 W in).
- `data/bench/two_panels_10R_20260926/` - three curve-tracer sweeps (panel B
  at 90, 60 and 30 degrees) and one P&O run, two panels in series into a
  10 Ohm load. Scrubbed copies in the curve and run record format, with a
  report of what failed (corrupted readings, run aborts, tracking).
- `data/bench/two_panels_50R_20261017/` - two sweeps (panel B at 90 and 45
  degrees), 15 closed-loop runs and the filled session, two panels in
  series into a 50 Ohm load, with settled per-step measurements. Compares
  the five algorithms on one and two peaks, and P&O by start duty.
- `data/curves/` - captured curve-tracer sweeps, one JSON file per sweep,
  written by `mpp_sdk.curves.library.save`. Git-ignored: this is operator
  measurement data, not repo content. Each file holds `schema`,
  `captured_at`, `label`, `measurement` (grouping key: `baseline`,
  `tilted`, `dimmed`, `other` - see
  `mpp_sdk/curves/record.py`'s `MEASUREMENT_KINDS`), `panels` (id + tilt
  per panel in the array), `notes`, `source` (provenance: `hardware`,
  `firmware-replay`, `simulated`, or `unknown` - see `CURVE_SOURCES` in
  the same file), `session_id` (the session it was captured in, or
  `null`; a file written before it existed has no such key), and
  `points` (`v`/`i` pairs in volts/amps, ordered as swept). See
  `mpp_sdk/curves/record.py` for the full schema and
  `mpp_sdk/curves/library.py` for the file layout.
- `data/runs/` - captured closed-loop MPPT runs, one JSON file per run,
  written by `mpp_sdk.runs.library.save` (via `mpp-sdk run-algorithm`).
  Git-ignored, same reasoning as `data/curves/`. Each file holds `schema`,
  `captured_at`, `label`, `algorithm`, `curve_ref` (paired curve's
  filename under `data/curves/`, or `null`), `aborted`, `notes`, `source`
  (provenance: `hardware`, `simulated`, or `unknown` - see `RUN_SOURCES`
  in the same file), `session_id` (as for curves), and `samples`
  (`t`/`v`/`i`/`d` per control step). See `mpp_sdk/runs/record.py` for the
  full schema.
- `data/sessions/` - bench sessions, one JSON file per session, written
  by `mpp_sdk.sessions.library`. Git-ignored, same reasoning as
  `data/curves/` and `data/runs/`. A session is a filled-in copy of a
  template (`mpp_sdk/sessions/templates/*.json`, shipped with the SDK,
  not user data): setup fields, a checklist of steps with a status and,
  where relevant, a value and linked curve/run ids, and open questions
  with their answers. Unlike curves and runs, a session is mutable -
  edited over the course of a session via `mpp_sdk.sessions.library.update`
  - so its filename never changes once created. See
  `mpp_sdk/sessions/record.py` for the full schema. This directory used
  to be named `data/reports/` - if that directory still exists on your
  disk, it is no longer read; move its files under `data/sessions/` (or
  delete them) at your convenience.

## Before committing any measured file

Per `AGENTS.md`'s "What not to commit": scrub location/serial metadata
first.

- Binary captures (scope screenshots, photos): strip EXIF/GPS
  (`exiftool -all= <file>`).
- CSV/text logs: review the header and any embedded metadata for lab
  network paths, internal hostnames, GPS coordinates, or serials tied to a
  physical location, and remove them before committing.

Document what was scrubbed (and how) in a short note alongside the data,
same as `data/plecs/README.md` documents its generation.

## Export a session

One command turns a finished session into a folder for `data/bench/NAME/`. The
folder has the layout of `data/bench/two_panels_50R_20261017/`: `session.json`,
`curve_*.json`, `run_*.json`, a `README.md` filled from the session and the tables `metrics.csv`
and `stats.csv`.

```bash
uv run mpp-sdk session-export SESSION_ID --out data/bench/NAME
uv run mpp-sdk session-export --from-dir some/folder --out data/bench/NAME   # scrub a folder again
```

- `--keep-operator` keeps the operator field. The default empties it.
- Without `--overwrite`, the command refuses a folder that is not empty.
- `--overwrite` works only on a folder that an earlier export wrote (`session.json` and
  a `README.md` with the export marker line). Other folders are refused.
  - It replaces only `session.json`, `README.md`, `curve_*.json`, `run_*.json`, `metrics.csv` and
    `stats.csv`.
  - It removes old `curve_*.json` and `run_*.json` files that the new export does not have.
  - Other files and sub-folders stay. A symbolic link in the folder is refused.
- The web page has the same export: Report step, "Download the data (scrubbed)".
- If an export with `--overwrite` stops half way (for example Ctrl-C after the first file
  moved), the folder holds a mix of old and new files. Run the export again.
- Files are written to a temporary folder next to `--out` (same parent folder), then moved
  one file at a time. The temporary folder is removed. Nothing else is written.
- The curves and runs are those linked in the session steps or results, or stamped with its id.

What the scrub does:

- Time stamps are cut to the date.
- The session id becomes `session`. Stamped session ids become null.
- Links between files are rewritten to the new file names.
- The operator field is empty.
- `source` keeps only its kind (`hardware`, `firmware-replay`, `simulated`, `unknown`).
- File names come from the record labels. A label that looks private gives a neutral name
  (`curve_3`, `run_PSO_7`). The names are scanned again at the end.
- Session fields keep only the keys of the templates (and `operator`, `firmware_commit`,
  `load_resistor`). Other keys are dropped.
- `seed` is kept in run settings only as an integer. `lamp` and other unknown settings are dropped.
- Plan, results and run settings keep only the known keys. Unknown keys are dropped.
  The README counts them. It does not list their names or values.
- Notes that match a private pattern are replaced by a marker. Other text with a match is replaced too.
- The command lists where it replaced text, never the text.
- The samples, panel setup, load, firmware commit and algorithm settings stay unchanged.
- A scanner then reads every output file.
  - It looks for e-mail addresses, URLs (also without a scheme, for known sites), IPv4 and IPv6
    addresses, MAC addresses and `.local` host names.
  - It also looks for absolute paths (Unix, Windows, network shares, `~`, `../`), tokens and
    keys (`Bearer`, `sk-`, `ghp_`, `password=`, long base64 or hex runs), serial numbers,
    GPS-like positions and `host:` fields.
  - It reads the text as it is and again after Unicode folding (zero-width characters removed).
  - A path-like or host-like word that mixes ASCII and other letters is reported as a lookalike.
  - If it finds one, the export stops with the file and the pattern name.

What it does not catch:

- The scanner is a net, not a guarantee. It finds patterns, not meaning.
- It cannot see a name, a place or a lab written as plain words, or a serial without a label.
- A bare host name without a dot or a `user@` part (for example `labpc`), the name of a person
  or a place, and a lab or company name can pass.
- A short random text of fewer than 32 characters, or one made of short plain parts, can pass.
- A GPS value written in words, or a lone number, can pass.
- Two decimal numbers split by a comma (`34.62, 0.289`) in a note count as GPS. The note is
  replaced by a marker. Change the text if the numbers are not a position.
- A relative path such as `./lab/notes` is not caught.
- A label counts as an automatic label only when it has the form that the session naming writes
  (date, time, `1p` or `2p`, then known tokens). Any other label that looks private gives a
  neutral file name (`run_3`) and a marker in the text.
- The server bundle is always named `session_bundle.zip` with the folder `session_bundle/`.
  The session id and title are never part of a name.
- It can report data that is not private. Then change the text, or leave it out.
- It does not look inside images or other binary files. Strip those with `exiftool -all=`.

Before you commit:

- Read the generated `README.md` and fill in "Known limits of this data".
- Read a few records, the notes, and `session.json` fields.
- Grep the folder for names of people, places and hosts that you know.
