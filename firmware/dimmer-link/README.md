# dimmer-link

The I2C wire format and the lamp rules shared by the Pico firmware
(master) and the ESP32-C3 dimmer firmware (slave).
It is `no_std`, with dependencies only for the `ota` feature, so the tests run on the PC.

- `lib.rs`: frames, CRC, flags and the exposure constants.
- `exposure.rs`: the exposure limiter (leaky bucket and trip latch).
- `master.rs`, `slave.rs`: the Pico and dimmer decisions.
- `interlock.rs`, `ramp.rs`: the dimmer on/off interlock and the soft start.
- `ota.rs` (feature `ota`): firmware update framing.
- Test: `cargo test` in this directory.
