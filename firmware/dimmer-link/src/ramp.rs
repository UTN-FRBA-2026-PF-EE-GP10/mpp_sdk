//! Soft start of the lamp. A cold halogen filament has a fraction of its hot
//! resistance, so the first half-cycles draw a large inrush current. The firing
//! delay therefore starts late and moves to the target in small steps.

use crate::{FRACTION_MIN, FRACTION_OFF, alpha_to_fraction, limit_fraction};

/// Firing angle of the first half-cycle after off (150 degrees).
pub const RAMP_START_ALPHA: u16 = 15_000;
/// Half-cycles from the start angle to the cap: 0.8 s at 50 Hz, 0.67 s at 60 Hz.
pub const RAMP_HALF_CYCLES: u32 = 80;

const RAMP_START: u32 = alpha_to_fraction(RAMP_START_ALPHA);
const RAMP_STEP: u32 = (RAMP_START - FRACTION_MIN).div_ceil(RAMP_HALF_CYCLES);

/// Firing delay fraction for the next half-cycle. `previous` is the fraction of the
/// last one, `FRACTION_OFF` after off, boot or a lost lock. `target` is the command.
///
/// Off and less power apply at once. More power moves one step per half-cycle. The
/// power cap applies to every step.
pub fn ramp_step(previous: u32, target: u32) -> u32 {
    let target = limit_fraction(target);
    if target == FRACTION_OFF {
        FRACTION_OFF
    } else if previous == FRACTION_OFF {
        target.max(RAMP_START)
    } else if target >= previous {
        target
    } else {
        previous.saturating_sub(RAMP_STEP).max(target)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::FRACTION_FULL;

    #[test]
    fn starts_late_and_reaches_the_cap_after_the_ramp() {
        let mut fraction = ramp_step(FRACTION_OFF, FRACTION_FULL);
        assert_eq!(fraction, RAMP_START);
        for _ in 0..RAMP_HALF_CYCLES - 1 {
            let next = ramp_step(fraction, FRACTION_FULL);
            assert!(next < fraction && next >= FRACTION_MIN);
            fraction = next;
        }
        assert!(fraction > FRACTION_MIN);
        assert_eq!(ramp_step(fraction, FRACTION_FULL), FRACTION_MIN);
        assert_eq!(ramp_step(FRACTION_MIN, FRACTION_FULL), FRACTION_MIN);
    }

    #[test]
    fn off_is_immediate() {
        assert_eq!(ramp_step(FRACTION_MIN, FRACTION_OFF), FRACTION_OFF);
        assert_eq!(ramp_step(FRACTION_OFF, FRACTION_OFF), FRACTION_OFF);
    }

    #[test]
    fn less_power_is_immediate() {
        let low = alpha_to_fraction(16_000);
        assert_eq!(ramp_step(FRACTION_MIN, low), low);
    }

    #[test]
    fn a_target_later_than_the_start_angle_needs_no_ramp() {
        let low = alpha_to_fraction(16_000);
        assert_eq!(ramp_step(FRACTION_OFF, low), low);
    }

    #[test]
    fn a_new_higher_target_keeps_ramping_from_the_present_angle() {
        let previous = alpha_to_fraction(13_000);
        let next = ramp_step(previous, FRACTION_MIN);
        assert_eq!(next, previous - RAMP_STEP);
    }

    #[test]
    fn the_soft_start_angle_and_length_are_pinned() {
        // A cold filament draws a large inrush: a faster ramp can blow the fuse.
        assert_eq!(RAMP_START_ALPHA, 15_000);
        assert_eq!(RAMP_HALF_CYCLES, 80);
    }
}
