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
- `data/bench/two_panels_50R_20261226_comparison/` - the comparison session: seven trackers, 11 passes
  at 57 and 90 degrees, and changing light, with all sweeps, runs and statistics.
  Read its `GUIDE.md` first.
- `data/bench/two_panels_50R_20261226_recall/` - a planned test of the memory of AEE: the light repeats every
  5 s. The difference was not significant. Read its `GUIDE.md`.
- `data/bench/two_panels_50R_20261226_replication/` - the static case at 57 degrees again, after panel B was
  placed again, with P&O also started near the best peak. Read its `GUIDE.md`.
- `data/bench/two_panels_50R_20261226_aee_v2/` - a planned comparison of AEE against a revised version, AEE v2.
  AEE v2 was not better. Read its `GUIDE.md`.
- `data/bench/aee_on_pico_20261227/` - one 20 s run with AEE on the RP2040, with light. Not a comparison.
- `data/bench/tuning_20261225/` - the curves, command and log of the tuning that fixed the tracker settings.
- `data/bench/no_light_checks_20261224/` - board checks without light or mains: dimmer Test 0 and
  the SPI watchdogs.
- `data/curves/`, `data/runs/`, `data/sessions/`: operator data, git-ignored, one JSON file per record.

| Directory | Written by | Main fields | Schema |
| --- | --- | --- | --- |
| `curves/` | `mpp_sdk.curves.library.save` (one per sweep) | `schema`, `captured_at`, `label`, `measurement` (`baseline`, `tilted`, `dimmed`, `other`), `panels` (id, tilt), `notes`, `source` (`hardware`, `firmware-replay`, `simulated`, `unknown`), `session_id`, `points` (`v`, `i`) | `mpp_sdk/curves/record.py` |
| `runs/` | `mpp-sdk run-algorithm` (one per run) | `schema`, `captured_at`, `label`, `algorithm`, `curve_ref` or `null`, `aborted`, `notes`, `source` (`hardware`, `simulated`, `unknown`), `session_id`, `samples` (`t`, `v`, `i`, `d`) | `mpp_sdk/runs/record.py` |
| `sessions/` | `mpp_sdk.sessions.library` | setup fields, checklist steps (status, value, linked ids), open questions | `mpp_sdk/sessions/record.py` |

A session is a filled copy of a template in `mpp_sdk/sessions/templates/`. It can change, but its file name
does not.

## Before committing any measured file

See "What not to commit" in `AGENTS.md`.

- Photos and scope captures: strip EXIF/GPS (`exiftool -all= <file>`).
- CSV and text logs: remove lab network paths, internal hostnames, GPS and serials tied to a place.
- Add a short note next to the data that says what was scrubbed (as `data/plecs/README.md` does).

To rebuild the published tables and figures from the bench data, see
[docs/results/paper](../docs/results/paper/README.md).

## Export a session

One command turns a finished session into a folder for `data/bench/NAME/`, with `session.json`,
`curve_*.json`, `run_*.json`, a `README.md` filled from the session and the tables `metrics.csv`
and `stats.csv`.

```bash
uv run mpp-sdk session-export SESSION_ID --out data/bench/NAME
uv run mpp-sdk session-export --from-dir some/folder --out data/bench/NAME   # scrub a folder again
```

The web page does the same: Report step, "Download the data (scrubbed)".

### Options and safety

- `--keep-operator` keeps the operator field. The default empties it.
- Without `--overwrite`, a non-empty folder is refused.
- `--overwrite` works only on a folder that an earlier export wrote (`session.json` and a `README.md` with the
  export marker line). It replaces only `session.json`, `README.md`, `curve_*.json`, `run_*.json`,
  `metrics.csv` and `stats.csv`, and removes old curve and run files that the new export does not have.
  Other files stay. A symbolic link is refused.
- If an `--overwrite` export stops half way, the folder mixes old and new files. Run it again.
- Files go to a temporary folder next to `--out`, then move one at a time. Nothing else is written.
- Curves and runs are those linked in the steps or results, or stamped with the session id.

### What the scrub does

- Cuts time stamps to the date. The session id becomes `session`; stamped ids become null.
- Rewrites links to the new file names. Empties the operator field.
- `source` keeps only its kind.
- File names come from record labels. A label that looks private gives a neutral name (`curve_3`, `run_PSO_7`).
  A label counts as automatic only if the session naming wrote it (date, time, `1p` or `2p`, known tokens).
- Keeps only known keys in session fields (template keys, `operator`, `firmware_commit`, `load_resistor`), plan,
  results and run settings. `seed` stays only as an integer; `lamp` and unknown settings are dropped.
  The README counts dropped keys, without names or values.
- Replaces notes and other text that match a private pattern with a marker, and lists where, never what.
- Keeps samples, panel setup, load, firmware commit and algorithm settings unchanged.
- Then scans every output file for e-mail, URLs, IPv4/IPv6, MAC, `.local` hosts, absolute paths (Unix, Windows,
  shares, `~`, `../`), tokens and keys (`Bearer`, `sk-`, `ghp_`, `password=`, long base64 or hex), serial
  numbers, GPS-like positions and `host:` fields. It also reads the text after Unicode folding, and reports
  mixed-alphabet lookalikes. On a hit the export stops with the file and pattern.

### What it does not catch

The scanner is a net, not a guarantee. It finds patterns, not meaning. These can pass:

- A name, place, lab or company written as plain words, or a serial without a label.
- A bare host name without a dot or `user@`.
- A short random text of fewer than 32 characters, or one made of short plain parts.
- A GPS value in words, or a lone number.
- A relative path such as `./lab/notes`.

Two decimals split by a comma (`34.62, 0.289`) in a note count as GPS and are replaced. The export can also
flag data that is not private: change the text or leave it out. It does not look inside images or binary files.
The server bundle is always `session_bundle.zip` (folder `session_bundle/`).

### Before you commit

- Read the generated `README.md` and fill in "Known limits of this data".
- Read a few records, the notes and `session.json`.
- Grep the folder for names of people, places and hosts that you know.
