# Measurement quickstart

These are the steps to run a session from the web UI. Read the [measurement procedure](measurement_procedure.md)
for details.

## Safety

- **The lamp is on mains.** Do not plug, unplug or touch anything while mains is on. Keep your hands away
  from the dimmer board. Read `hardware/dimmer/README.md` first.
- Keep the mains plug in reach. If the lamp state is unknown, unplug the lamp.
- Keep a resistive load on the output. Keep the panel voltage inside the design limit of 40 V.
  The software cutoff is 45 V.
- Do not leave the bench while a session runs.

## Prepare

1. Clean the panels, with the lamp off and the panels cool: soft tissue, isopropyl alcohol and a little tap
   water. Let them dry.
2. Put the panels, wiring, load resistor and ADC range as the session checklist says
   (see [panel wiring](hardware_v1/panel_wiring.md)).
3. Start the server ([Raspberry Pi setup](pi_setup.md)) and open the workbench on port 8000.

## Run

1. Open **Measurement** in the sidebar.
2. In **What do you want to measure?**, pick a session card. For the static campaign, pick the card with all
   panel B angles ([angle campaign](hardware_v1/automated_session.md#angle-campaign)).
3. Optional: your name, the lamp to panel distance, the lamp power. Leave
   **Use the lamp around each measurement** on to let the server control the lamp.
4. Press **Next: check the bench**.
5. Tick every item. Check that the chips show **Pico connected** and **Lamp dimmer ready**.
6. Press **Start measuring**.
7. Do what the screen asks, then press **Continue**. Move panels only when the screen asks, with the lamp off.

## If something goes wrong

| Screen | Action |
| --- | --- |
| Paused | Fix the cause, then **Try again** or **Skip it**. |
| You must stop | **Stop**, then **Yes, stop now**. |
| Stopped or failed | **Resume**, **Get the report** or **New session**. |
| "The board is not connected" | Power the board and plug in the probe. |

## Finish

1. On **All measurements are done**, press **Download the report (PDF)**.
2. Press **Download the data (scrubbed)**. Read every file before you commit it: a program can miss private data.
   See `data/README.md`.
