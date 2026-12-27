//! Wire format of the I2C link between the Pico (master) and the ESP32-C3 on
//! the dimmer board (slave). Both firmwares depend on this crate, so the two
//! ends cannot drift. It is `no_std` and has dependencies only with the `ota`
//! feature, so `cargo test` runs it on the host.
//!
//! The firing angle `alpha` travels in centi-degrees: 0 is full on, 18000
//! (180.00 degrees) is off.
#![cfg_attr(not(test), no_std)]

pub mod exposure;
pub mod interlock;
pub mod master;
#[cfg(feature = "ota")]
pub mod ota;
pub mod ramp;
pub mod slave;

/// 7-bit I2C address of the dimmer.
pub const I2C_ADDRESS: u8 = 0x2A;

/// Full on: the firing pulse is held, the TRIAC conducts the whole half-cycle.
pub const ALPHA_FULL_ON: u16 = 0;
/// Off: no firing pulse.
pub const ALPHA_OFF: u16 = 18_000;
/// Earliest firing angle the dimmer accepts (30 degrees). Full on and any earlier
/// angle fire at this angle instead. A 1500 W halogen lamp then takes about 1470 W and
/// 6.8 A at 220 V, estimated with P ~ Vrms^1.55 (not measured yet). That is ABOVE the
/// 1000 W rating of the dimmer board and above its 6.3 A fuse.
pub const ALPHA_MIN_APPLIED: u16 = 3_000;
/// `Status::alpha_applied` while the dimmer does not fire.
pub const APPLIED_NONE: u16 = u16::MAX;

/// The dimmer turns the lamp off when no valid `SetAlpha` arrives for this long.
pub const COMMAND_TIMEOUT_MS: u32 = 2_000;
/// The Pico turns the lamp off when the Pi sends no valid alpha command for this long.
pub const HOST_TIMEOUT_MS: u32 = 3_000;
/// The dimmer trips when the lamp was commanded on this long (net of cooling).
/// Change it only after a bench thermal test.
pub const EXPOSURE_MAX_ON_MS: u32 = 120_000;
/// Off time counts this many times faster than on time: a full bucket empties in 30 s.
/// The long-run duty is then at most 80 percent. No thermal test backs this yet.
pub const EXPOSURE_COOL_RATE: u32 = 4;
/// After a trip the bucket must fall to this level before the lamp may turn on again.
/// Empty, so a trip is always followed by the whole 30 s of rest.
pub const EXPOSURE_RESUME_MS: u32 = 0;
// Resume at or above the trip level would give a duty of 100 percent.
const _: () = assert!(EXPOSURE_RESUME_MS < EXPOSURE_MAX_ON_MS);
/// The master repeats the last `SetAlpha` this often, also when nothing changed.
pub const KEEPALIVE_MS: u32 = 500;
/// The master waits this long between `RequestStatus` and the read.
pub const STATUS_DELAY_MS: u32 = 3;

/// Version of this wire format, sent in every status frame. Raise it when the meaning or the
/// layout of a frame changes. Version 1 had no version byte.
pub const PROTOCOL_VERSION: u8 = 2;

pub const COMMAND_LEN: usize = 4;
pub const STATUS_LEN: usize = 10;
/// Length of a version 1 status: the same fields and no version byte.
const STATUS_V1_LEN: usize = 9;

const CMD_SET_ALPHA: u8 = 0x01;
const CMD_REQUEST_STATUS: u8 = 0x02;
/// Changed with version 2, so that no frame can pass for both layouts.
const STATUS_MAGIC: u8 = 0xD3;
const STATUS_V1_MAGIC: u8 = 0xD1;

/// `Status::flags` bits.
pub mod flags {
    /// Zero-cross pulses are arriving.
    pub const MAINS: u8 = 1 << 0;
    /// The dimmer is locked to the mains and may fire.
    pub const LOCKED: u8 = 1 << 1;
    /// The lamp was switched off because no valid command arrived in time.
    pub const TIMED_OUT: u8 = 1 << 2;
    /// The exposure limiter tripped: on-commands are refused until it clears.
    pub const TRIPPED: u8 = 1 << 3;
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    Length,
    Crc,
    /// Unknown command byte, or a magic byte that does not match.
    Unknown,
    /// Alpha above `ALPHA_OFF`.
    Range,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Command {
    SetAlpha(u16),
    RequestStatus,
}

/// What the dimmer reports back.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Status {
    pub flags: u8,
    /// Angle the dimmer really fires at after its limits, or `APPLIED_NONE`.
    pub alpha_applied: u16,
    /// Mains frequency in 0.01 Hz, 0 without mains.
    pub freq_centi_hz: u16,
    /// Commands rejected so far (wraps). A rising value means a noisy cable.
    pub bad_frames: u8,
    /// Not tripped: seconds of lamp-on time left. Tripped: seconds until the
    /// resume level (0 means cooled, waiting for an explicit OFF). Max 255: with
    /// `EXPOSURE_MAX_ON_MS` above 255 s it pins at 255.
    pub budget_s: u8,
    /// `PROTOCOL_VERSION` of the dimmer. It stays at this place in all later versions.
    pub version: u8,
}

/// CRC-8, polynomial 0x07, init 0xFF: the same as the SPI link to the Pi.
pub fn crc8(data: &[u8]) -> u8 {
    let mut crc: u8 = 0xFF;
    for &byte in data {
        crc ^= byte;
        for _ in 0..8 {
            crc = if crc & 0x80 != 0 {
                (crc << 1) ^ 0x07
            } else {
                crc << 1
            };
        }
    }
    crc
}

/// `[cmd, arg_hi, arg_lo, crc]`. `RequestStatus` sends a zero argument.
pub fn encode_command(command: Command) -> [u8; COMMAND_LEN] {
    let (cmd, arg) = match command {
        Command::SetAlpha(alpha) => (CMD_SET_ALPHA, alpha),
        Command::RequestStatus => (CMD_REQUEST_STATUS, 0),
    };
    let mut frame = [cmd, (arg >> 8) as u8, arg as u8, 0];
    frame[3] = crc8(&frame[..3]);
    frame
}

pub fn decode_command(frame: &[u8]) -> Result<Command, Error> {
    if frame.len() != COMMAND_LEN {
        return Err(Error::Length);
    }
    if crc8(&frame[..3]) != frame[3] {
        return Err(Error::Crc);
    }
    let arg = u16::from_be_bytes([frame[1], frame[2]]);
    match frame[0] {
        CMD_SET_ALPHA if arg <= ALPHA_OFF => Ok(Command::SetAlpha(arg)),
        CMD_SET_ALPHA => Err(Error::Range),
        CMD_REQUEST_STATUS if arg == 0 => Ok(Command::RequestStatus),
        _ => Err(Error::Unknown),
    }
}

/// `[magic, flags, alpha_hi, alpha_lo, freq_hi, freq_lo, bad_frames, budget_s, crc]`.
pub fn encode_status(status: &Status) -> [u8; STATUS_LEN] {
    let alpha = status.alpha_applied.to_be_bytes();
    let freq = status.freq_centi_hz.to_be_bytes();
    let mut frame = [
        STATUS_MAGIC,
        status.flags,
        alpha[0],
        alpha[1],
        freq[0],
        freq[1],
        status.bad_frames,
        status.budget_s,
        status.version,
        0,
    ];
    frame[STATUS_LEN - 1] = crc8(&frame[..STATUS_LEN - 1]);
    frame
}

/// Accepts any version, so the caller can report a mismatch. A version 1 dimmer sends one
/// byte less and the master then reads filler, so that layout is checked too.
pub fn decode_status(frame: &[u8]) -> Result<Status, Error> {
    if frame.len() != STATUS_LEN {
        return Err(Error::Length);
    }
    let (len, version) = match frame[0] {
        STATUS_MAGIC => (STATUS_LEN, frame[8]),
        STATUS_V1_MAGIC => (STATUS_V1_LEN, 1),
        _ => return Err(Error::Unknown),
    };
    if crc8(&frame[..len - 1]) != frame[len - 1] {
        return Err(Error::Crc);
    }
    Ok(Status {
        flags: frame[1],
        alpha_applied: u16::from_be_bytes([frame[2], frame[3]]),
        freq_centi_hz: u16::from_be_bytes([frame[4], frame[5]]),
        bad_frames: frame[6],
        budget_s: frame[7],
        version,
    })
}

/// Firing delay fraction that means full on (the firing pulse is held).
pub const FRACTION_FULL: u32 = 0;
/// Firing delay fraction that means off (never fire). Not a valid Q16 value,
/// so it cannot be mistaken for a late firing angle.
pub const FRACTION_OFF: u32 = u32::MAX;

/// Firing angle as a fraction of the half-period in Q16 (0..=65535), the
/// unit the dimmer firmware uses for its firing delay. The angle runs from 0
/// to 180 degrees over one half-period. Alpha 0 gives `FRACTION_FULL` and
/// `ALPHA_OFF` or more gives `FRACTION_OFF`.
pub const fn alpha_to_fraction(alpha: u16) -> u32 {
    if alpha >= ALPHA_OFF {
        return FRACTION_OFF;
    }
    (alpha as u32 * 65_536 + ALPHA_OFF as u32 / 2) / ALPHA_OFF as u32
}

/// `ALPHA_MIN_APPLIED` as a delay fraction.
pub const FRACTION_MIN: u32 = alpha_to_fraction(ALPHA_MIN_APPLIED);

/// The power cap: off stays off, and full on or any delay shorter than
/// `FRACTION_MIN` becomes `FRACTION_MIN`. The dimmer firmware applies it to
/// every command, whatever the control path, before it stores the fraction.
pub fn limit_fraction(fraction: u32) -> u32 {
    if fraction == FRACTION_OFF {
        FRACTION_OFF
    } else {
        fraction.max(FRACTION_MIN)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cap_raises_full_on_and_early_angles_to_the_minimum() {
        assert_eq!(limit_fraction(FRACTION_FULL), FRACTION_MIN);
        assert_eq!(limit_fraction(1), FRACTION_MIN);
        assert_eq!(limit_fraction(FRACTION_MIN - 1), FRACTION_MIN);
        assert_eq!(
            limit_fraction(alpha_to_fraction(ALPHA_MIN_APPLIED)),
            FRACTION_MIN
        );
    }

    #[test]
    fn cap_leaves_off_and_later_angles_alone() {
        assert_eq!(limit_fraction(FRACTION_OFF), FRACTION_OFF);
        assert_eq!(limit_fraction(FRACTION_MIN + 1), FRACTION_MIN + 1);
        assert_eq!(
            limit_fraction(alpha_to_fraction(17_999)),
            alpha_to_fraction(17_999)
        );
    }

    #[test]
    fn cap_is_30_degrees_and_about_1470_watts_of_halogen() {
        assert_eq!(FRACTION_MIN, 10_923);
        let a = ALPHA_MIN_APPLIED as f64 / ALPHA_OFF as f64 * core::f64::consts::PI;
        let power =
            1.0 - a / core::f64::consts::PI + (2.0 * a).sin() / (2.0 * core::f64::consts::PI);
        // `power` is the resistive fraction, that is (Vrms / Vmains)^2.
        let halogen = 1500.0 * power.powf(1.55 / 2.0);
        assert!((halogen - 1466.0).abs() < 2.0, "{halogen}");
        // Above the 1000 W board rating and the 6.3 A fuse: the docs must say so.
        let current = halogen / (220.0 * power.sqrt());
        assert!((current - 6.76).abs() < 0.02, "{current}");
    }

    #[test]
    fn crc_matches_the_spi_link_vectors() {
        assert_eq!(crc8(&[0x01, 0x23, 0x28]), 0x09);
        assert_eq!(crc8(&[0x01, 0x00, 0x00]), 0x40);
        assert_eq!(crc8(&[0x02, 0x00, 0x00]), 0xFD);
    }

    #[test]
    fn set_alpha_frame_is_pinned() {
        assert_eq!(
            encode_command(Command::SetAlpha(9_000)),
            [0x01, 0x23, 0x28, 0x09]
        );
        assert_eq!(
            encode_command(Command::SetAlpha(ALPHA_FULL_ON)),
            [0x01, 0x00, 0x00, 0x40]
        );
        assert_eq!(
            encode_command(Command::SetAlpha(ALPHA_OFF)),
            [0x01, 0x46, 0x50, 0xD2]
        );
    }

    #[test]
    fn request_status_frame_is_pinned() {
        assert_eq!(
            encode_command(Command::RequestStatus),
            [0x02, 0x00, 0x00, 0xFD]
        );
    }

    #[test]
    fn commands_round_trip() {
        for alpha in [0, 1, 4_500, 9_000, 17_999, ALPHA_OFF] {
            let frame = encode_command(Command::SetAlpha(alpha));
            assert_eq!(decode_command(&frame), Ok(Command::SetAlpha(alpha)));
        }
        let frame = encode_command(Command::RequestStatus);
        assert_eq!(decode_command(&frame), Ok(Command::RequestStatus));
    }

    #[test]
    fn a_flipped_bit_is_rejected() {
        let good = encode_command(Command::SetAlpha(9_000));
        for byte in 0..COMMAND_LEN {
            for bit in 0..8 {
                let mut bad = good;
                bad[byte] ^= 1 << bit;
                assert!(decode_command(&bad).is_err(), "byte {byte} bit {bit}");
            }
        }
    }

    #[test]
    fn a_shifted_frame_is_rejected() {
        // A zero-argument frame shifted by one byte must not pass: same reason as the SPI CRC.
        let good = encode_command(Command::SetAlpha(ALPHA_FULL_ON));
        let shifted = [good[1], good[2], good[3], good[0]];
        assert!(decode_command(&shifted).is_err());
    }

    #[test]
    fn wrong_length_is_rejected() {
        assert_eq!(decode_command(&[0x01, 0x00, 0x00]), Err(Error::Length));
        assert_eq!(decode_command(&[0; 5]), Err(Error::Length));
        assert_eq!(decode_status(&[0; 8]), Err(Error::Length));
    }

    #[test]
    fn alpha_above_off_is_rejected_even_with_a_good_crc() {
        let mut frame = [0x01, 0x46, 0x51, 0];
        frame[3] = crc8(&frame[..3]);
        assert_eq!(decode_command(&frame), Err(Error::Range));
    }

    #[test]
    fn unknown_command_is_rejected_even_with_a_good_crc() {
        let mut frame = [0x7F, 0x00, 0x00, 0];
        frame[3] = crc8(&frame[..3]);
        assert_eq!(decode_command(&frame), Err(Error::Unknown));
    }

    #[test]
    fn status_frame_is_pinned_and_round_trips() {
        let status = Status {
            flags: flags::MAINS | flags::LOCKED,
            alpha_applied: 9_000,
            freq_centi_hz: 5_000,
            bad_frames: 5,
            budget_s: 120,
            version: PROTOCOL_VERSION,
        };
        let frame = encode_status(&status);
        assert_eq!(
            frame,
            [0xD3, 0x03, 0x23, 0x28, 0x13, 0x88, 0x05, 0x78, 0x02, 0x78]
        );
        assert_eq!(decode_status(&frame), Ok(status));
    }

    #[test]
    fn a_status_from_another_version_still_decodes() {
        let mut frame = [0xD3, 0x03, 0x23, 0x28, 0x13, 0x88, 0x05, 0x78, 7, 0];
        frame[9] = crc8(&frame[..9]);
        assert_eq!(decode_status(&frame).map(|s| s.version), Ok(7));
    }

    #[test]
    fn a_version_1_status_is_reported_as_version_1() {
        // The 9 byte frame of version 1, then the filler the master reads after it.
        for filler in [0x00, 0xFF] {
            let frame = [0xD1, 0x03, 0x23, 0x28, 0x13, 0x88, 0x05, 0x78, 0xEE, filler];
            assert_eq!(decode_status(&frame).map(|s| s.version), Ok(1));
        }
    }

    #[test]
    fn a_damaged_status_is_rejected() {
        let mut frame = [0xD3, 0x03, 0x23, 0x28, 0x13, 0x88, 0x05, 0x78, 2, 0];
        frame[9] = crc8(&frame[..9]) ^ 1;
        assert_eq!(decode_status(&frame), Err(Error::Crc));
    }

    #[test]
    fn status_with_a_bad_magic_is_rejected() {
        let mut frame = encode_status(&Status {
            flags: 0,
            alpha_applied: APPLIED_NONE,
            freq_centi_hz: 0,
            bad_frames: 0,
            budget_s: 0,
            version: PROTOCOL_VERSION,
        });
        frame[0] = 0xD2;
        frame[9] = crc8(&frame[..9]);
        assert_eq!(decode_status(&frame), Err(Error::Unknown));
    }

    #[test]
    fn alpha_maps_to_the_half_period_fraction() {
        assert_eq!(alpha_to_fraction(0), FRACTION_FULL);
        assert_eq!(alpha_to_fraction(9_000), 32_768);
        assert_eq!(alpha_to_fraction(17_999), 65_532);
    }

    #[test]
    fn off_is_never_a_firing_fraction() {
        assert_eq!(alpha_to_fraction(ALPHA_OFF), FRACTION_OFF);
        assert_eq!(alpha_to_fraction(u16::MAX), FRACTION_OFF);
    }

    #[test]
    fn only_alpha_zero_is_full_on() {
        for alpha in 1..ALPHA_OFF {
            assert_ne!(alpha_to_fraction(alpha), FRACTION_FULL, "alpha {alpha}");
        }
    }

    #[test]
    fn the_deadman_times_and_the_angle_cap_are_pinned() {
        assert_eq!(ALPHA_MIN_APPLIED, 3_000);
        assert_eq!(COMMAND_TIMEOUT_MS, 2_000);
        assert_eq!(HOST_TIMEOUT_MS, 3_000);
        assert_eq!(EXPOSURE_MAX_ON_MS, 120_000);
    }

    #[test]
    fn a_status_request_with_an_argument_is_refused() {
        let mut frame = [CMD_REQUEST_STATUS, 0, 1, 0];
        frame[3] = crc8(&frame[..3]);
        assert!(decode_command(&frame).is_err());
    }
}
