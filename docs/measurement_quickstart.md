# Measurement quickstart

These are the steps to run a session from the web UI. Read the [measurement procedure](measurement_procedure.md)
for details.

## Safety

- **The lamp is on mains.** While mains is on, do not touch the dimmer, its cables or the lamp. Read
  `hardware/dimmer/README.md` first.
- The panels are not connected to mains. You can move panel B when the screen asks. Do it with care, with
  the lamp off, away from the dimmer and the lamp.
- Keep the mains plug in reach. If the lamp state is unknown, unplug the lamp.
- Keep a resistive load on the output. The board is designed for at most 40 V at the input, and the
  software cutoff is 45 V. Two panels in series read about 43 V open circuit, above the design limit
  (see [panel wiring](hardware_v1/panel_wiring.md)).
- Do not leave the bench while a session runs.

## Prepare

1. Clean the panels, with the lamp off and the panels cool: soft tissue, isopropyl alcohol and a little tap
   water. Let them dry.
2. Close the curtain. Keep the room light the same during the whole session.
3. Put the panels, wiring, load resistor and ADC range as the session checklist says
   (see [panel wiring](hardware_v1/panel_wiring.md)).
4. Set the ADC jumpers first (see [calibration](hardware_v1/calibration.md)), then the range in
   **Tools**, **Pico Config**. The one-hour cards need **Mid** for input and output. A server restart sets
   the range back to Low.
5. Plug in the mains of the lamp dimmer. The lamp stays off until a measurement needs it.
6. Start the server ([Raspberry Pi setup](pi_setup.md)) and open the workbench on port 8000.
7. For desktop notifications (macOS or Linux), open the page through an SSH tunnel: run
   `ssh -L 8000:localhost:8000 <user>@<host>` and open `http://localhost:8000`. Allow notifications when the
   browser asks. Without the tunnel you get only the beep and the tab title.

## Run

1. Open **Measure** (the first page).
2. In **What do you want to measure?**, pick one of the two one-hour cards by the angle panel B is at
   now (90 or 57 degrees). No card is selected for you. Other cards, also the
   [angle campaign](hardware_v1/automated_session.md#angle-campaign), are under **Other measurements**.
3. Optional: your name, the lamp to panel distance, the lamp power. The one-hour cards always use
   the lamp. On a card with **Use the lamp around each measurement**, leave it on.
4. Press **Next: check the bench**.
5. Do the checks in **Before you start** and tick the safety box. Check that the header shows **PICO
   connected** and the lamp line shows **mains on, link ok, lamp off**. If an **ADC range** warning shows,
   set the range (step 4 of Prepare), then open **Measure** again.
6. Press **Start measuring**.
7. Do what the screen asks, then press **Continue**. Move panels only when the screen asks, with the lamp off.

## Angle campaign

Card: **Two panels in series, all panel B angles, by passes**.

- Choose **Type**. **Tilted** is the default. **Baseline** measures only the angle 90. For **Dimmed**,
  type the lamp power: the field starts empty. The reference curves are saved as dimmed.
- The default list is the mount positions of your rig: **Perpendicular** (about 90), **Medium** (about 75)
  and **Full tilt** (about 57). Each rig has its own positions: change them in **Tools**,
  **Mount positions**. With more than 6 positions, the list starts at 90, 75 and 57.
- Remove positions or add other angles (1 to 6 in one session).
- The angle is approximate. Describe a light condition with its measured I-V curve (current ratio,
  number of peaks), not with the angle.
  **Passes** is 1 to 20.
  Use 1 for a rehearsal. The card shows the default size. The line **With these values** shows yours.
- Use whole degrees on the bench scale, where panel A is 90. When panel B is at the same angle as A,
  add **90**, also if the phone shows 88. Only the angle 90 gets the single peak analysis.
- Keep the lamp power at 59 percent.
- At each **Your turn** screen: set panel B to the angle on the screen. Then press **Continue**.
  The measurement screen always shows the angle and the pass.
- **Lamp cooling down** is normal. Do not press anything. Do not move the panels.
- The progress counts measurements (runs). Reference curves and angle changes are not counted.
- There is no pause button. To take a break, press **Stop**, then **Yes, stop now**. Press **Resume**
  to go on. The page asks for the angle again. The measurement in progress is done again.
- If the server or the Pi restarts, open the page again and press **Resume**.
  In another browser or on another computer, the start screen shows **Not finished**. Press **Open**,
  then **Resume**. The list has the newest 3 sessions. It does not say if a session was a demo.
- If the page shows **Lost the link to the workbench**, wait. Do not press Stop.
- Keep the page open and the sound on. The page beeps when it needs you.
- After a reload or in a new tab, click once on the page. The browser plays no sound before that.
  If the page shows **A session is running**, press **Open it**.

## If something goes wrong

| Screen | Action |
| --- | --- |
| A measurement stopped | Read the red box. Fix the cause, then **Try again** or **Skip it**. |
| You must stop | **Stop**, then **Yes, stop now**. |
| You must switch off only the lamp | **Tools**, **Manual measure**, Lamp card, **Off**. A measurement in progress does not count and the session pauses. Then **Go to Measure**. |
| "The dimmer did not fire the lamp" | Check the mains plug of the dimmer and the lamp. Then **Try again**. |
| "run aborted: gate-off" | The board cut its gate drive. Find the cause. **Stop**, **Tools**, **Pico Config**, **Reset Tripped Cutoff**, then **Measure**, **Resume**. |
| "OFF failed ... unplug the lamp" | Unplug the lamp. Restore the link to the Pico, plug the lamp in, then **Try again**. |
| "PICO not connected" during a session | Check the Pico and its cable. Then **Try again**. |
| Stopped or failed | **Resume**, **Get the report** or **New session**. |
| "The board is not connected" | Power the board and plug in the probe. |

## Finish

The same screen shows the results for each angle of panel B: efficiency, settling time and
power of each method. It names a best method only if the difference is larger than the spread
of the runs.

1. On **All measurements are done**, press **Download the report (PDF)**.
2. Press **Download the data (scrubbed)**. Read every file before you commit it: a program can miss private data.
   See `data/README.md`.
