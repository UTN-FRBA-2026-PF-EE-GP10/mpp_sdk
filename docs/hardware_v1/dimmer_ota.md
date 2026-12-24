# Dimmer firmware update over Wi-Fi

The dimmer can take new firmware over Wi-Fi. Wi-Fi does nothing else.
It has no command for the angle, the lamp or a tripped limiter. Lamp control stays on [I2C](dimmer_link.md).

None of this has run on hardware yet.

## One last USB flash

The partition table and the bootloader change, so an old board needs USB once.
Flash with mains disconnected, as in the [firmware README](https://github.com/UTN-FRBA-2026-PF-EE-GP10/mpp_sdk/blob/main/firmware/esp32c3-dimmer/README.md).

- `partitions.csv` has two app slots of 1.9 MB each. It needs 4 MB of flash.
- The new bootloader has rollback on.

## Secrets

Set them at build time, in the environment or in `firmware/esp32c3-dimmer/ota.env` (gitignored):

```text
DIMMER_WIFI_SSID=...
DIMMER_WIFI_PASS=...
DIMMER_OTA_KEY=...
```

- `DIMMER_OTA_KEY` has at least 16 characters. Use a long random one, for example `openssl rand -hex 32`.
- Set all three or none. Without them the radio never starts.
- The environment wins over the file.
- **The app image holds the Wi-Fi password and `DIMMER_OTA_KEY` in clear text.** Do not share or commit a `.bin`.

## Update

```sh
cd firmware/esp32c3-dimmer
cargo build --release
espflash save-image --chip esp32c3 target/riscv32imc-esp-espidf/release/dimmer-fw target/dimmer.bin
cd ../..
DIMMER_OTA_KEY=... uv run python3 scripts/dimmer_ota.py HOST firmware/esp32c3-dimmer/target/dimmer.bin
```

- Power cycle the dimmer first. It takes updates for 10 minutes after boot.
- `HOST` is the dimmer address. It asks DHCP for the name `esp32-dimmer`. The USB log also prints the address.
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
- A new image confirms itself after 10 s of uptime, with Wi-Fi connected and the port open.
  Without that it reboots at 60 s and the bootloader returns to the old image.
  A crash before that does the same.
- So an image built without secrets, or with wrong Wi-Fi data, is rolled back. Flash it over USB.
- Do not cut the dimmer power in the first minute after an update. That also rolls back.

## Remaining risks

- The traffic is not encrypted. Anyone who sniffs one upload gets the Wi-Fi password and the key,
  and can then sign their own firmware.
- Use only a network that you control.
- The real fix is to sign images with a public key. It is not done yet.
- A host on the network can connect during the window. It cannot update without the key.
- There is no version check. An older image signed with the key is accepted.
- Wi-Fi tasks outrank the firing timer. The design keeps them apart, but it is not tested on mains.
  Check after the first flash that the lamp is steady.
- The radio draws more current. A weak 3.3 V supply can brown out. After a brownout reset the radio stays off.

## Transfer time

The image with Wi-Fi is about 1.1 MB. Estimate, not measured: 15 to 40 s, mostly flash erase and write.
