# Raspberry Pi setup

The Pi is the bench host. It runs the workbench server and talks to the Pico over SPI.
For a BeagleBone Black, see the [BeagleBone Black setup](beaglebone_setup_guide.md).

## Set up the Pi

1. Install Raspberry Pi OS and make sure you can log in over ssh:
   `ssh <user>@<pi-host>`.
2. Enable the SPI interface:
   - Run `sudo raspi-config`, then **Interface Options**, then **SPI**,
     then **Yes**.
   - Reboot.
   - Check that `/dev/spidev0.0` exists.
3. Install `git` and `uv`. Follow the uv install page, then check that
   `uv` is on the `PATH`.
4. Get the repository:

   ```bash
   git clone https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk.git
   cd mpp_sdk
   ```

5. Install the dependencies with the hardware and web extras. The first
   run installs Python 3.14 and can take a few minutes:

   ```bash
   uv sync --extra hardware --extra web
   ```

## Wire the Pico

1. Power off both boards.
2. Connect the Pi SPI0 pins to the Pico SPI1 pins. The Pico is the slave.

   | Pi signal     | Pi pin | Direction | Pico signal        | Pico GPIO | Pico pin |
   | ------------- | ------ | --------- | ------------------ | --------- | -------- |
   | MOSI (GPIO10) | 19     | to Pico   | SPI1_RX (MOSI in)  | GPIO12    | 16       |
   | MISO (GPIO9)  | 21     | from Pico | SPI1_TX (MISO out) | GPIO11    | 15       |
   | SCLK (GPIO11) | 23     | to Pico   | SPI1_SCK           | GPIO10    | 14       |
   | CE0 (GPIO8)   | 24     | to Pico   | SPI1_CS            | GPIO13    | 17       |
   | GND           | 25     | -         | GND                | -         | 18       |

3. Keep the wires short. The default SPI clock is 200 kHz. Faster clocks gave torn frames on jumper wires.
4. Power the Pico from its own USB cable or from the board.

The full wiring, the frame protocol and the flashing steps are in
[`firmware/pipico_board/README.md`](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/blob/main/firmware/pipico_board/README.md).
Flash the firmware from a PC with a debug probe, not from the Pi.

## Check the power

1. Run `vcgencmd get_throttled` on the Pi.
2. The result must be `0x0`.
3. Any other value means under-voltage or throttling. Under-voltage can
   stall SPI and abort runs. Fix the supply before you measure:
   - Use a supply rated for the Pi.
   - Give the lamp and other loads their own supply.

## Start the workbench server

1. Run the server from the repository:

   ```bash
   uv run mpp-sdk curve-tracer-web
   ```

   The first start is slow. Wait up to a minute.
2. Open `http://<pi-host>:8000/` from any device on the bench network.
3. The server does not need the Pico at start. The connection pill shows
   an error until the board answers, then it shows **PICO connected**.
4. The server returns 403 for an unknown host name. IP addresses, `localhost`, the Pi name and `<name>.local`
   work. For others use `--allowed-host <name>` (repeat it for more names).
5. The server picks SPI bus 0 on a Raspberry Pi. Use `--spi-bus` to
   change it.
6. To try the workbench with no board, add `--demo`.

## Lamp

The server switches the lamp dimmer through the Pico.
**The board switches mains: read `hardware/dimmer/README.md` before bench work.**

| Request | Effect |
| --- | --- |
| `GET /api/dimmer` | State (`off`, `on`, `tripped`, `unavailable`), power, window left, budget, flags. |
| `POST /api/dimmer` | `power` (0 to 1) or `alpha_deg` (0 to 180), and `max_on_s` (default 30, max 120). |
| `POST /api/dimmer/off` | Lamp off. Works in every state. |

### Power cap

- `--lamp-max-power X` (0 < X <= 1) caps the accepted power. Default 0.97116, the same as the firmware
  (30 degrees).
- At the cap the 1500 W halogen lamp takes about 1470 W and 6.8 A at 220 V (estimate).
  **This is above the 1000 W board rating and the 6.3 A fuse.**
- A higher request gets 422. An angle is capped by the power it gives.

### Safety model

- The lamp is off at idle and after boot.
- Every "on" is a window. The host switches the lamp off when it ends.
- A window is at most 120 s. The dimmer also counts on time. At 120 s it trips and forces the lamp off.
  It cools 1 s per 1 s.
- While tripped, every "on" gets 409. It clears when the dimmer has cooled to 60 s and the host has sent an
  OFF after the trip.
- Lamp commands do not wait for runs or sweeps. Off works during a run.
- The lamp is switched off when the server stops.
- `--demo` uses a simulated dimmer with the same rules.

### Lamp only around a measurement

`POST /api/start-sweep` and `POST /api/runs/start` take an optional `lamp` object:
`{"power": 0.3, "warmup_s": 3}`.

- Use `power` or `alpha_deg`, not both. `warmup_s` is 0 to 30 s, default 3. The same power cap applies.
- The server switches the lamp on, waits `warmup_s`, measures, and switches it off.
- It also switches it off on Stop, abort, error, a sweep that never reports, and server stop.
- The lamp time is `warmup_s` + duration + 5 s. It must be at most 110 s (the dimmer trips at 120 s).
  A sweep counts as 30 s. A longer total gets 422 with the numbers.
- If the sweep start command fails, the step ends and the lamp goes off.
- Refused before anything starts:
  - 409: dimmer tripped, or its budget is smaller than the total (the message gives the wait time).
  - 503: dimmer link not confirmed.
  - 422: lamp option on a simulated run without `--demo`.
- `lamp_phase` in `GET /api/runs/live` and `GET /api/data` is `null`, `warming`, `measuring` or `off`.
  `lamp_warmup_left_s` counts down.
- The run record keeps `lamp` (power or `alpha_deg`, and `warmup_s`).

### Failures during a measurement

- A status read with `link_ok` false means the lamp may have been dark. A run stops and is saved as aborted.
  A sweep reports an error. A failed status read alone does nothing.
- The same applies, from 1.5 s after the on-command, if the dimmer is tripped, off or timed out, or has lost
  mains that it had.
- The server does not save a dark sweep.

### Manual control

- Stop during warm-up cancels the run and switches the lamp off. The measurement does not start.
- `POST /api/dimmer/off` ends the lamp phase. In warm-up the measurement is cancelled.
  In measurement it continues in the dark.
- The step never switches off a newer manual window.
  A manual "on" that was refused or failed never takes over the lamp.

The server has no login. Keep it on the bench network. See [Safety](measurement_procedure.md#safety).

## Start the server at boot

1. Run this once on the Pi, from the repository, as the user that owns it:

   ```bash
   scripts/install_workbench_service.sh
   ```

2. It asks for `sudo` once, then writes and starts the `mpp-workbench` systemd service.
   No path or user name is stored in the repository.
3. Stop any server you started by hand first. Both use port 8000 and the
   SPI link.

| Task | Command |
| --- | --- |
| Status | `systemctl status mpp-workbench` |
| Log | `journalctl -u mpp-workbench -f` |
| Restart | `sudo systemctl restart mpp-workbench` |
| Stop until next boot | `sudo systemctl stop mpp-workbench` |
| Remove | `scripts/install_workbench_service.sh --remove` |

## Restart safely

1. Wait until the workbench is idle: no sweep and no run in progress.
   A restart during a run loses the run.
2. After `git pull` and `uv sync`, restart the service:
   `sudo systemctl restart mpp-workbench`.
3. For a server started by hand, stop it with `Ctrl+C` in its terminal.
   If it runs in the background, find its process with
   `pgrep -f "[m]pp-sdk curve-tracer-web"` and stop it with `kill`. Do
   not run `pkill -f "mpp-sdk curve-tracer-web"` in an ssh command
   string. It matches its own shell.
4. Do not keep a debug probe attached during sweeps or runs. It can make the Pico reject Pi frames.

## Next step

Run a session with the [measurement quickstart](measurement_quickstart.md), or capture curves by hand with the
[measurement procedure](measurement_procedure.md).
