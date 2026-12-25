# Dimmer firmware update over Wi-Fi

**The update over Wi-Fi is disabled. Flash the dimmer over USB.**

- `ota::wanted()` in `firmware/esp32c3-dimmer/src/ota.rs` always returns false. The radio never starts.
- The reason, from the code comment: the radio next to the I2C slave cost the lamp link.
  Status reads failed until a power-on boot.
- `scripts/dimmer_ota.py` and `scripts/dimmer_update.sh` cannot reach a dimmer with this firmware.
- There is no network control of the lamp, and none must be added. Lamp control stays on [I2C](dimmer_link.md).

## Flash over USB

Flash with mains disconnected, as in the [firmware README](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/blob/main/firmware/esp32c3-dimmer/README.md).

- `partitions.csv` has two app slots of 1.9 MB each. It needs 4 MB of flash.
- The bootloader has rollback on.
- Do not send this firmware over Wi-Fi to a dimmer with older firmware.
  A new image sent that way must open the update port to confirm itself. This one does not.
  It refuses on-commands, reboots at 60 s and the bootloader returns to the old image.

## Enable the update again

The code comment in `ota.rs` gives these steps:

1. Put the old test back in `ota::wanted()`: `KEY.is_some()` and a reset cause that is not a brownout.
2. Check the lamp link on the bench before you use it.

The sections below describe the update code that is still in the tree. They apply only when it is enabled.
None of this is in use now.

## Secrets

Set them at build time, in the environment or in `firmware/esp32c3-dimmer/ota.env` (gitignored):

```text
DIMMER_AP_PASS=...
DIMMER_OTA_KEY=...
```

- `DIMMER_AP_PASS` is the password of the dimmer network. It has at least 8 characters.
- `DIMMER_OTA_KEY` has at least 16 characters. Use a long random one, for example `openssl rand -hex 32`.
- Set both or none. Without them the radio never starts.
- The environment wins over the file.
- **The app image holds both in clear text.** Do not share or commit a `.bin`.

## Network

The dimmer is the access point. It opens the network `dimmer-update` (WPA2) while the update window is open.
The name is hidden: the host joins it by name.
It has the address `192.168.71.1` and gives one at once to the host that joins.
No router, phone or hotspot is needed.

The laptop leaves its normal network for the update and then goes back to it.
`scripts/dimmer_update.sh` does this with `nmcli`. It restores the old network also when the update fails.

## Update

```sh
# 1. Reboot the dimmer, with the lamp off and the dimmer cold. This opens the window.
# 2. On the laptop: build and send. The script joins the dimmer network and goes back.
cd firmware/esp32c3-dimmer
cargo build --release
espflash save-image --chip esp32c3 target/riscv32imc-esp-espidf/release/dimmer-fw target/dimmer.bin
cd ../..
scripts/dimmer_update.sh
```

- Run step 2 within 10 minutes of step 1. The window is 10 minutes from boot.
  After the first lamp-on it is closed until the next boot.
- Without the script: join `dimmer-update`, then
  `DIMMER_OTA_KEY=... uv run python3 scripts/dimmer_ota.py 192.168.71.1 IMAGE.bin`.
- The port is TCP 3232.

## Lamp rules

- The radio is never on while the lamp is on.
- The first on-command closes the update window until the next boot.
  The lamp stays off until the radio has stopped. The Pico repeats the command,
  so expect a delay of about 1 to 2 s on the first lamp on after boot.
  A measurement that starts at once can see a dark lamp.
- An update starts only while the output is off and no on-command has arrived since boot.
  So the exposure counter is zero, and the reboot cannot clear a trip.
- During an update and on a new image not yet confirmed, on-commands are refused.
  The status shows `ALPHA` as `0xFFFF`.
- The 30 degree minimum angle, the deadman, the exposure limit and the task watchdog do not change.

## Checks and rollback

- The dimmer sends a random nonce. The host answers with the length, the SHA-256 and
  an HMAC-SHA256 of nonce, length and hash. A wrong key stops here, before any flash write.
- The boot slot changes only when the length and the SHA-256 match and ESP-IDF accepts the image.
- Time limits: 5 s for the header, 10 s without data, 120 s for the transfer.
- A new image confirms itself after 10 s of uptime, with the network up and the port open.
  Without that it reboots at 60 s and the bootloader returns to the old image.
  A crash before that does the same.
- So an image built without secrets is rolled back. Flash it over USB.
- Do not cut the dimmer power in the first minute after an update. That also rolls back.

## Remaining risks

- The traffic is not encrypted. Anyone who sniffs one upload gets the key,
  and can then sign their own firmware.
- The network password only keeps strangers off the radio. The key is what protects the update.
- The real fix is to sign images with a public key. It is not done yet.
- A host on the dimmer network can connect during the window. It cannot update without the key.
- There is no version check. An older image signed with the key is accepted.
- Wi-Fi tasks outrank the firing timer. The design keeps them apart, but it is not tested on mains.
  Check after the first flash that the lamp is steady.
- The radio draws more current. A weak 3.3 V supply can brown out. After a brownout reset the radio stays off.

## Transfer time

The image with Wi-Fi is about 1.1 MB. Estimate, not measured: 15 to 40 s, mostly flash erase and write.
