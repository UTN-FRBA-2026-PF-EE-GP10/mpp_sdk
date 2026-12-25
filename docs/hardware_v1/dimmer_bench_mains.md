# Dimmer bench tests 2, 2b and 3: mains and lamp

!!! danger "Lethal mains voltage and a 1500 W lamp"

    Read all the [safety rules](dimmer_bench.md#safety-rules) before every session.
    Never touch the board, the lamp terminals or a probe while the mains is connected.
    A second person can reach the plug. If you do not know the lamp state, cut the mains first.
    The lamp can draw more than the board and fuse ratings.

Do not start before [tests 0 and 1](dimmer_bench_link.md) passed.

## Test 2: mains with the 1500 W lamp at low power

Purpose: check the zero-cross lock, the real firing angle range, the lamp power against alpha and
that the lamp is dark when it must be.

Preconditions:

- Tests 0 and 1 passed.
- A 40-100 W incandescent lamp on J3 for the first energisation, if you have one. Then the 1500 W lamp,
  with no panels near it and a stand that does not move. Start at about 300 W (130 deg).
  Check the lamp label: the power numbers below assume 1500 W at 220 V.
- Test 0 passed with nothing connected, including the new firmware on the ESP32 and the Pico.
- The mains side behind an isolation transformer or a GFCI. A fuse in line (see the board design notes for the value).
  A second person ready to cut the plug. The enclosure is closed, the heatsink and the fuse are fitted.
- The dimmer has a certified isolated 3.3 V supply on J1 with JP1 fitted, not the laptop USB.
- The lamp is cool: the dimmer budget (`budget_s`) is at least the ON window plus 20 s. After Test 2 or Test 3,
  wait about 2 minutes. If the budget is too low, the script stops before it lights the lamp.
- Optional: a power meter on the lamp, or a true-RMS meter rated CAT III 300 V across the lamp.
- If you have no power meter: the panel and the converter on the bench, to capture a curve at each angle.

Steps:

1. Follow the bring-up order in `firmware/esp32c3-dimmer/README.md`,
   step 3, with the lamp on J3. Switch the lamp off in the firmware first (the lamp is off after boot).
2. Apply the mains. The lamp stays dark.
3. `uv run python3 scripts/dimmer_bench.py --mains --only mains-lock`. Type the confirmation line when asked.
   Expect `mains` true and `locked` true. Read the mains frequency from the dimmer log: about 50 Hz.
4. `--mains --only mains-range`. It sets 170, 150, 120, 90 and 10 deg, one at a time (lowest power first),
   each in a short window with OFF between them. Expect `applied_alpha_deg`
   equal to the requested angle between 30 and about 153 deg.
   Below 30 deg the firmware caps the power, so 10 deg must give about 30 deg (about 1470 W, over the ratings).
   Above 153 deg the delay is limited too. Write down every pair.
   Watch the lamp and keep a hand near the plug. The 10 deg step is the cap check.
5. Alpha sweep and lamp power. Use short windows (10 s or less), lowest power first, at 150, 120, 110 and 100 deg:
   `uv run python3 scripts/dimmer_set.py --alpha 120 --hold --max-on-s 10`.
   Expected power with the 1500 W lamp at 220 V (P ~ Vrms^1.55 estimate): about 100 W at 150 deg,
   420 W at 120 deg, 570 W at 110 deg, 720 W at 100 deg, 1470 W at 30 deg.
   - With a power meter: write down the power at each angle. Divide by the power at full on. Compare with
     `lamp_power_fraction(alpha)` from `mpp_sdk.io.dimmer`. Use the applied angle, not the requested one.
   - Without a power meter: use the panel short-circuit current as a light sensor. Capture a curve in the
     workbench at each angle (one window per curve). Compare Isc against alpha with `lamp_power_fraction`.
     Isc rises with light, but not strictly in proportion, so use it only to check the shape and the order.
6. `--mains --only mains-dark`. At 180 deg the lamp must be dark. When the holder process is killed,
   the lamp must be dark within about 6 s. Answer the question about the lamp. You must really look at it.

Expected readings and pass criteria:

- `mains` true, `locked` true, frequency about 50 Hz.
- Applied angle equal to the requested angle inside 30 to about 153 deg, never below 29 deg.
- A request below 30 deg (and full on) is applied at 30 deg.
- Lamp power falls as alpha rises and is near `lamp_power_fraction` (write down the difference).
- Lamp dark at 180 deg, and dark after the keepalive stops.
- No fuse blown, no heat or smell, `bad_frames` quiet on the dimmer log.

Write down: the pairs requested and applied, the power or Isc at each angle, the frequency, the lamp
and the protection used, and the lamp state in the dark checks.

If a check fails, cut the mains first. Do not go on to Test 3.

## Test 2b: 20 minute soak with the lamp

Purpose: see that everything still works after the thermal transient. Watch the heatsink, the TRIAC, the fuse,
the drift of the lamp power and the stability of the link over about 20 minutes.

Why a duty cycle and not 20 minutes continuous:

- The limiter allows 120 s of on time, then trips and needs about 30 s. `MAX_LAMP_WINDOW_S` is also 120 s.
  This test must not try to bypass them.
- Default cycle: 60 s on, 60 s off, for 20 minutes (10 cycles, about 10 minutes of lamp on).
- OFF must be at least as long as ON. The script refuses a shorter OFF, so the soak duty is at most 50 percent
  (the limiter allows 80 percent).
- ON is at most 60 s, so a window plus a 20 s margin always fits in the budget.

Preconditions:

- Tests 0, 1 and 2 passed. The lamp must be dark when it must be.
- The TRIAC heatsink and the 6.3 A fuse are fitted. The enclosure is closed.
- The mains side is behind an isolation transformer or a GFCI. A second person is at the plug for the whole run.
- Optional: a power meter on the lamp, an IR thermometer for the heatsink, the dimmer USB log open
  (it shows `BAD_FRAMES` and the mains frequency).

Steps:

1. Start the soak. The defaults are 105 deg (about 650 W), 60 s on, 60 s off, 20 minutes:
   `uv run python3 scripts/dimmer_bench.py --mains --only mains-soak --out soak.json`.
   Options: `--soak-angle` (100 to 153), `--soak-on-s` (at most 60), `--soak-off-s` (at least the ON window),
   `--soak-minutes`.
2. Type the confirmation line. Read the safety text. Answer the questions about `bad_frames` and the frequency
   from the dimmer USB log (or press Enter to skip them), then press Enter to start.
3. Stay at the plug. Never touch the board, the lamp terminals or a probe while the mains is on.
   Measure the heatsink only with an IR thermometer from a distance.
4. The script polls the status every second. It sends OFF at the end, on an error and on Ctrl-C.
   To stop early, press Ctrl-C. If anything looks wrong, pull the plug first.
5. At the end the script asks for the heatsink temperature, the lamp power and a yes or no for
   fuse, smell and heat. Read the power meter and the log at the end of the last ON window if you can.

Pass when all of these are true:

- No gap of more than 4 s between status reads. `link_ok` always true.
- `mains` and `locked` true during the whole run. `tripped` never set.
- Applied angle equal to the requested angle in every ON window (after the first 3 s).
- `budget_s` at least 20 s at the end of every ON window.
- The lamp is reported off (`applied_alpha_deg` None) in every OFF phase.
- Mains frequency 49 to 51 Hz and `bad_frames` not rising. You read both from the dimmer USB log, at the
  start and at the end. If you skip a value, the result is INCONCLUSIVE, not a pass.
- Fuse intact, no smell, no unusual heat. The lamp power does not drift by more than you accept
  (write down your limit before you start).

Write down: the `soak.json` file, the angle and window times, the heatsink temperature (start and end),
the lamp power at the first and last cycle, the frequency, `bad_frames` before and after,
the room temperature and anything strange.

If a check fails, cut the mains first. Do not go on to Test 3.

## Test 3: 1500 W lamp with the panels

Purpose: see the real use: the full lamp lights the panels in short windows. Learn how fast the
panels heat and cool, so that the limiter constants can be tuned.

Preconditions:

- Tests 2 and 2b passed.
- The 1500 W lamp is on J3 (up to about 1470 W, over the board and fuse ratings).
  The TRIAC heatsink is fitted. The lamp is a heat source:
  keep it away from anything that burns, with a stand that does not move.
- The panels sit at the planned distance. A second person watches the lamp and the panels.
- If you have a temperature probe: on the back of the panel, at the same place every time.
- The Pi reads the limiter state: `budget_s` shows on every `dimmer_set.py --status` line.

Steps:

1. Record the panel temperature before the first window.
2. Open a short window (10 s or less): `uv run python3 scripts/dimmer_set.py --power 0.35 --hold --max-on-s 10`.
   Capture a curve inside it if the workbench is ready. Never use a window longer than needed.
3. Record the panel temperature at the end of the window and again 30 s, 60 s and 120 s after the lamp is off.
   This shows how fast the panels cool when the lamp is off.
4. Repeat with a longer window (20 s, then 30 s) only if the temperature rise is small.
   Write down the `budget_s` before and after each window.
5. Leave the lamp off for at least 2 minutes between series. The lamp is never on while you wait.

Expected readings and pass criteria:

- The lamp follows the angle and is off after each window.
- The panel temperature rise per window is small enough that the next curve is still comparable.
- `budget_s` falls during a window and rises after it, as in Test 0.
- Pass when nothing overheats, the lamp is always off after a window, and the temperature data exist.

Write down: the temperature before and after each window and at 30, 60 and 120 s of cooling,
the window lengths and angles, the distance, the room temperature and the `budget_s` values.
The owner uses the data to tune `EXPOSURE_MAX_ON_MS` and `EXPOSURE_RESUME_MS` in
`firmware/dimmer-link/src/lib.rs` (see [dimmer_link.md](dimmer_link.md)).
