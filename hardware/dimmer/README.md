# 220 Vac halogen dimmer

<!-- markdownlint-disable MD013 -->

<a href="docs/board-3d.png"><img src="docs/board-3d.png" alt="3D preview" height="320"></a> <a href="docs/photo.jpg"><img src="docs/photo.jpg" alt="Assembled board photo" height="320"></a>

Two-layer 100 x 100 mm phase-control dimmer for a nominal 220 Vac, 50 Hz halogen load. The board and its 6.3 A fuse suit 1000 W.

> **Warning: the firmware allows more power than this board is rated for.** The firing angle limit is 30 degrees. With the 1500 W halogen lamp that is about 1470 W and 6.8 A at 220 V, and about 1570 W and 6.9 A at 230 V. These are estimates (P ~ Vrms^1.55), not measured. This is above the 1000 W board rating and above the 6.3 A fuse rating. The fuse can blow, and the board, TRIAC, heatsink, terminals and tracks are not rated for this load.

- It is the lamp dimmer for the panel bench. It lights the PV panels.
- An ESP32-C3 SuperMini controls it. The ESP32-C3 is an I2C slave.
- The Pico on the main board is the I2C master. The link is described in [dimmer_link.md](../../docs/hardware_v1/dimmer_link.md).
- A MOC3052M gives random-phase optical triggering.
- An H11AA1 detects the zero crossings.
- A BTA16-800BW switches the load.

## SELV connector J1

The ESP32-C3 gets its 3.3 V power and its I2C bus from J1 (SELV side).

| Pin | Signal |
| --- | ------ |
| 1 | 3V3 in |
| 2 | GND |
| 3 | SDA |
| 4 | SCL |

## Files

- [KiCad project](esp32_dimmer.kicad_pro)
- [Schematic PDF](docs/schematic.pdf)
- [BOM CSV](docs/BOM.csv)
- [Revision notes](docs/REVISION_J.md)
- [Zero-cross calculations](docs/ZERO_CROSS_CALCULATION.md)
- [Design calculations](docs/DESIGN_CALCULATIONS.md)
- [Fabrication requirements](docs/PCB_FABRICATION.md)
- `libraries/` - project-local symbols, footprints and 3D model
- `../shared/` - ESP32-C3 SuperMini symbol, footprint and 3D model

The firmware is in [firmware/esp32c3-dimmer/](../../firmware/esp32c3-dimmer/).

## Origin

The design comes from [pcbs_llm_driven_design](https://github.com/fborello-lambda/pcbs_llm_driven_design). The generator scripts stay in that repository.

## Safety

Bench tests for this board and the lamp: [dimmer_bench.md](../../docs/hardware_v1/dimmer_bench.md).

The dimmer firmware also limits the lamp-on time (exposure limit, off after 120 s of on time). See the [dimmer link](../../docs/hardware_v1/dimmer_link.md).

This board switches lethal mains voltage and is not certified. It must not be treated as safe solely because ERC and DRC pass. Preserve the isolation slot and explicit MAINS/SELV constraints, and independently review creepage, clearance, fuse coordination, thermal performance, component ratings, enclosure, and fabrication capability before energizing it.
