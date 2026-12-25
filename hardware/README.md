# Hardware

KiCad sources and fabrication outputs.

| Folder | Content |
| --- | --- |
| `board0.1V/` | Main board: SEPIC converter, sensing and Pico (project `Proyecto0.1V`). |
| `dimmer/` | Lamp dimmer board. Read `dimmer/README.md` before any mains work. |
| `shared/` | ESP32-C3 SuperMini symbol, footprint and 3D model, used by `dimmer/`. |

## Main board (`board0.1V/`)

Run the commands below from `board0.1V/`.

### Source (edit these)

- `Proyecto0.1V.kicad_pro`, `Proyecto0.1V.kicad_pcb` - the KiCad project and
  PCB layout.
- `Proyecto0.1V.kicad_sch`, `Pico.kicad_sch`, `SepicConverter.kicad_sch`,
  `AnalogConverters.kicad_sch` (sensing), `supplies.kicad_sch` - hierarchical schematic sheets.
- `Custom_Library.pretty/` - custom footprint library used by the layout.

### Known board errata

- **Dimmer I2C pins (J5/J8).** The nets `I2C_SDA` and `I2C_SCL` go to GPIO5 and GPIO6 of the Pico.
  The RP2040 has no I2C block on that pair: GPIO4 is SDA and GPIO5 is SCL of I2C0, and GPIO6 is SDA of I2C1.
  The firmware drives the pair in software (bit-banging), see
  [dimmer link](../docs/hardware_v1/dimmer_link.md). A next board revision should move the nets to
  GPIO4 (SDA) and GPIO5 (SCL) and use the I2C0 block.

### Generated (regenerate, don't hand-edit)

- `docs/Proyecto0.1V-schematic.pdf`, `docs/Proyecto0.1V-pcb.pdf` - schematic/PCB PDF
  exports, generated with kicad-cli 10.0.1:

  ```sh
  kicad-cli sch export pdf Proyecto0.1V.kicad_sch \
      -o docs/Proyecto0.1V-schematic.pdf
  kicad-cli pcb export pdf Proyecto0.1V.kicad_pcb \
      -o docs/Proyecto0.1V-pcb.pdf \
      -l F.Cu,B.Cu,F.SilkS,B.SilkS,F.Fab,B.Fab,Edge.Cuts \
      --cl Edge.Cuts --mode-multipage --include-border-title
  ```

- `jlcpcb/gerber/`, `jlcpcb/production_files/` - JLCPCB fabrication outputs
  (Gerbers, drill files, BOM, CPL) generated from the KiCad project's own
  fabrication-output tooling.

Regenerate the PDFs and JLCPCB outputs after any schematic/layout change -
don't let them drift from the source files.

## Dimmer board

The 220 Vac halogen dimmer that lights the panels on the bench. It has its
own KiCad project in `dimmer/`. See `dimmer/README.md` for the board and the
mains safety warning.

### Dimmer source (edit these)

- `dimmer/esp32_dimmer.kicad_pro`, `.kicad_pcb`, `.kicad_sch`, `.kicad_dru` -
  project, layout, schematic and design rules.
- `dimmer/libraries/` - project-local symbols, footprints and 3D model.
- `dimmer/fp-lib-table`, `dimmer/sym-lib-table` - library tables. They point
  to `shared/` with `${KIPRJMOD}/../shared/...`, so keep that folder in place.
- `shared/` - ESP32-C3 SuperMini symbol, footprint and 3D model.
- `dimmer/docs/*.md` - design notes and calculations.

### Dimmer generated (regenerate, do not hand-edit)

- `dimmer/docs/schematic.pdf`, `dimmer/docs/BOM.csv`, `dimmer/docs/board-3d.png`
  - exports from the KiCad project. Regenerate after any change:

  ```sh
  kicad-cli sch export pdf dimmer/esp32_dimmer.kicad_sch \
      -o dimmer/docs/schematic.pdf
  ```

- `dimmer/docs/photo.jpg` - photo of the assembled board, metadata removed.
