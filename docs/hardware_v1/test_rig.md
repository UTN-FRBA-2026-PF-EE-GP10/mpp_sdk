# Test rig

<!-- markdownlint-disable MD013 -->

The indoor rig for the two-panel measurements. Two panels in series face one floodlight. Panel A stays still. Panel B is moved between the [mount positions](measurement_protocol.md).

Measure at night, so that no daylight comes in through the windows. Do not move the floodlight or the stands during a session, except panel B when the app asks.

## Panels and lamp

![Two panels on their stands behind the floodlight, with numbered parts](img/rig_panels.jpg){ width="480" }

1. Panel A: Luxen LN-10P. It does not move.
2. Panel B: Solartec SOL10-36-M. It is tilted back for the Medium and Full tilt positions.
3. MDF stand with six tilt notches.
4. Halogen floodlight on the floor, aimed slightly up. It is mains powered. Close its terminal box before you connect it.
5. [Lamp dimmer](dimmer_link.md), in a cardboard box. It is mains powered.
6. Leads of the panel string to the converter.

The measured tilt of the stand is in the table below. The values come from a phone level and are approximate.

| Position | Notch | Tilt from the reference notch |
|---|---|---|
| Perpendicular (90) | 0 | 0 degrees |
| Medium (75) | 2 | 15 degrees |
| Full tilt (57) | 5 | 33 degrees |

The reference notch leans about 10 degrees from vertical. The lamp is below the panels, so "Perpendicular" means "both panels in the same position", not that the light is at 90 degrees to the panel.

## Bypass diode

![The junction box of panel A with the bypass diode](img/rig_diode.jpg){ width="360" }

1. Bypass diode across the panel (45 V Schottky). See [Panel Wiring](panel_wiring.md).
2. Alligator clip of the series connection. Fix the lead so that it cannot move when you move a panel.
3. Panel cable.

## Electronics

![The computer, the converter board and their cables, with numbered parts](img/rig_bench.jpg){ width="640" }

1. Raspberry Pi 400. It runs the workbench server.
2. GPIO ribbon cable with the SPI link to the Pico.
3. SEPIC converter board with its Pico.
4. I2C wires to the lamp dimmer.
5. Load resistor, 50 Ohm.
6. Power terminals: panel string in, load out.
7. Supply of the converter board.
