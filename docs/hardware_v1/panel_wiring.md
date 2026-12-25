# Panel wiring

<!-- markdownlint-disable MD013 -->

How to wire two panels in series with one bypass diode per panel. Use it for the two-panel setups, where panel B is tilted to shade part of the string.

## Panels

| Panel | Voc (V) | Isc (A) | Vmp (V) | Imp (A) |
|---|---|---|---|---|
| Hissuma PSF10MONO | 17.0 | 0.79 | 14.0 | 0.72 |
| Luxen LN-10P | 23.5 | 0.57 | 18.6 | 0.54 |
| Solartec SOL10-36-M | 21.6 | 0.62 | 18.0 | 0.56 |

The bench uses the Luxen and Solartec panels now. The Hissuma values stay for the older curves.

The values are label values at STC. A series string adds the voltages, and the current is the lowest of the panels.

| String | Voc (V) | Vmp (V) |
|---|---|---|
| 2 x Hissuma | 34.0 | 28.0 |
| Solartec + Luxen | 45.1 | 36.6 |

## Voltage check

- The SEPIC board is designed for at most 40 V at the input. The software input limit is 45 V, above that design limit, by user decision. The switches (Q2, Q3) are IPP200N25N3, a 250 V MOSFET. The KiCad symbol name IPP060N06N is only the reused symbol. In a SEPIC, a switch sees the input voltage plus the output voltage.
- The Solartec + Luxen string is above 40 V when cold and open. Use the 50 Ohm load, rated 10 W or more.
- Start the lamp at 300 W. Put a scope on the switch node and check the peak before you raise the power. Stop if the peak is above about 50 V.
- Set the Vin ADC range to Mid (51.5 V full scale). See [ADC Calibration](calibration.md).

## Wiring

```text
 A+ ──┬──────────────┐
      │ (A)          │
 A- ──┴─ B+ ─┬───────┘   D1 across A, cathode on A+
      │ (B)  │
 B- ──┴──────┘           D2 across B, cathode on B+
```

- Connect A- to B+. The string output is A+ and B-.
- Put one diode across each panel. The cathode (striped end) goes to the + terminal of that panel and the anode goes to the - terminal.
- Use a 1 A, 40 V Schottky diode, for example 1N5819 or SB140. The panels deliver about 0.6 A.
- Do not put a diode in series with the string. The load is a resistor, so no current can flow back, and a series diode drops about 0.4 V and changes the I-V curve.

## Check the panels first

- The Hissuma panels have bypass diodes inside. Do not add external diodes to them.
- The Solartec and Luxen panels have no diodes, so add the external diodes to them as above.
- Test each panel in the dark with a multimeter in diode mode: red probe on -, black probe on +.
- A reading of 0.2 to 0.5 V means there is already a diode. Do not add a second one.
- OL means there is no diode. Add the external diode as above.
- Check the polarity of the string with a meter before you connect it to the board.

## Panel B angle

- Use a stand that does not melt near the lamp: metal or wood, not plastic.
- Each rig has its own positions. Name them in **Tools**, **Mount positions**. The defaults are
  Perpendicular (about 90), Medium (about 75) and Full tilt (about 57). 90 is the reference position.
- The angle is approximate. Describe a condition with its measured I-V curve (current ratio,
  number of peaks), not with the angle.
- To measure a position, set the phone level to zero at 90. The angle is 90 minus the reading.
- Fix the base with tape and keep the lamp at the same distance for every run.
