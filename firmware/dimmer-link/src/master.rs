//! Decision logic of the Pico (I2C master): which alpha goes to the dimmer now.
//! Pure, so the safety rules run as host unit tests.

use crate::{ALPHA_OFF, APPLIED_NONE, HOST_TIMEOUT_MS, PROTOCOL_VERSION, flags};

/// Alpha to send to the dimmer.
///
/// - `requested`: the last valid alpha from the Pi.
/// - `host_age_ms`: time since the last valid command from the Pi, `None` if none came since boot.
/// - `link_lost`: the SPI link to the Pi is down.
///
/// The lamp is off unless the Pi is present and recent.
pub fn alpha_to_send(requested: u16, host_age_ms: Option<u32>, link_lost: bool) -> u16 {
    match host_age_ms {
        Some(age) if !link_lost && age < HOST_TIMEOUT_MS => requested.min(ALPHA_OFF),
        _ => ALPHA_OFF,
    }
}

/// Lets the Pico command the dimmer only when a recent status showed our protocol version.
///
/// The only OFF the Pico sends is one the host asked for: the dimmer takes every OFF as the
/// host's acknowledgment of an exposure trip. When the Pico wants the lamp off by itself
/// (gate closed, host silent, SPI link lost, boot) it sends nothing, and the dimmer deadman
/// turns the lamp off. A real host OFF always passes.
#[derive(Debug, Default)]
pub struct Gate {
    was_open: bool,
    blocked: bool,
    off: OffConfirm,
}

/// Least number of ACKed OFF frames for one host OFF: a single frame can get lost.
pub const OFF_SENDS: u8 = 3;
/// Time between OFF frames (and status reads) while an OFF is not confirmed.
pub const OFF_RETRY_MS: u32 = 100;
/// Status reads in a row that must show the lamp off. The dimmer can answer a read with
/// the frame before it, so one read is not enough.
pub const OFF_CLEAN_READS: u8 = 2;

/// A host OFF, from the request until the dimmer status shows that the lamp does not fire.
/// An I2C ACK only says that the bytes arrived.
#[derive(Debug, Default)]
struct OffConfirm {
    pending: bool,
    sends: u8,
    clean: u8,
    last_send_ms: Option<u32>,
}

impl OffConfirm {
    const fn new() -> Self {
        Self {
            pending: false,
            sends: 0,
            clean: 0,
            last_send_ms: None,
        }
    }

    fn request(&mut self) {
        // A repeated host OFF must not restart the count, or it could never finish.
        if !self.pending {
            *self = Self {
                pending: true,
                ..Self::new()
            };
        }
    }

    fn send_due(&mut self, now_ms: u32) -> bool {
        let due = self.pending
            && self
                .last_send_ms
                .is_none_or(|at| now_ms.wrapping_sub(at) >= OFF_RETRY_MS);
        if due {
            self.last_send_ms = Some(now_ms);
        }
        due
    }

    fn sent(&mut self, acked: bool) {
        if self.pending && acked {
            self.sends = self.sends.saturating_add(1);
        }
    }

    fn status_read(&mut self, applied: Option<u16>) {
        // Reads before the first ACKed OFF say nothing about it.
        if !self.pending || self.sends == 0 {
            return;
        }
        self.clean = if applied == Some(APPLIED_NONE) {
            self.clean.saturating_add(1)
        } else {
            0
        };
        self.pending = self.clean < OFF_CLEAN_READS || self.sends < OFF_SENDS;
    }
}

impl Gate {
    pub const fn new() -> Self {
        Self {
            was_open: false,
            blocked: false,
            off: OffConfirm::new(),
        }
    }

    /// Gate that starts blocked, for a Pico that restarted by itself: the host
    /// keepalive must not relight the lamp before the host has sent an OFF.
    pub const fn blocked_until_off() -> Self {
        let mut gate = Self::new();
        gate.blocked = true;
        gate
    }

    /// Returns the alpha to send now, `None` to send nothing.
    ///
    /// `requested` comes from [`alpha_to_send`], `peer` is the version of a recent status,
    /// `host_off` is true once for each OFF the host asked for. That OFF is returned every
    /// [`OFF_RETRY_MS`] until [`Gate::status_read`] confirms it or a new on-request arrives.
    /// The caller reports each frame with [`Gate::off_sent`].
    pub fn step(
        &mut self,
        requested: u16,
        peer: Option<u8>,
        host_off: bool,
        now_ms: u32,
    ) -> Option<u16> {
        let open = peer == Some(PROTOCOL_VERSION);
        if host_off {
            self.blocked = false;
        } else if !open && self.was_open && requested != ALPHA_OFF {
            // The on-request must not come back when the gate opens again.
            self.blocked = true;
        }
        self.was_open |= open;
        if host_off {
            self.off.request();
        } else if requested != ALPHA_OFF && !self.blocked {
            // A dropped request does not end the OFF.
            self.off.pending = false;
        }
        if self.off.pending {
            self.off.send_due(now_ms).then_some(ALPHA_OFF)
        } else if open && !self.blocked && requested != ALPHA_OFF {
            Some(requested)
        } else {
            None
        }
    }

    /// A host OFF is not confirmed yet: read the status at [`OFF_RETRY_MS`].
    pub fn off_pending(&self) -> bool {
        self.off.pending
    }

    /// The OFF frame from [`Gate::step`] was sent; `acked` is the I2C result.
    pub fn off_sent(&mut self, acked: bool) {
        self.off.sent(acked);
    }

    /// Result of a status read: the applied alpha, `None` if the read failed.
    pub fn status_read(&mut self, applied: Option<u16>) {
        self.off.status_read(applied);
    }

    /// The pending on-request must be dropped: only a host OFF ends this.
    pub fn blocked(&self) -> bool {
        self.blocked
    }
}

/// SPI reply flag: the dimmer answers with another protocol version.
pub const SPI_VERSION_MISMATCH: u8 = 1 << 5;

/// SPI reply flag: the Pico restarted by itself.
pub const SPI_RESTARTED: u8 = 1 << 6;
/// How long after boot the reply shows [`SPI_RESTARTED`].
pub const RESTARTED_REPORT_MS: u64 = 60_000;

/// [`SPI_RESTARTED`] for a boot from a watchdog reset, else 0. It goes by uptime, not by
/// the gate: a host OFF must not erase it before every status reader has seen it.
pub fn spi_restarted_flag(restarted: bool, uptime_ms: u64) -> u8 {
    if restarted && uptime_ms < RESTARTED_REPORT_MS {
        SPI_RESTARTED
    } else {
        0
    }
}

/// Flags and budget for the SPI `0xD2` reply: `(flags, budget_s)`.
///
/// The dimmer flags move up one bit (bit 0 is `link_ok`), so `TRIPPED` is
/// bit 4. Without a fresh I2C status the budget is 0 and `TRIPPED` is clear:
/// the data is stale and `link_ok` already says so. A version mismatch also clears
/// `link_ok`, so that an older host refuses the lamp.
pub fn spi_status_fields(
    dimmer_flags: u8,
    budget_s: u8,
    fresh: bool,
    peer_version: u8,
) -> (u8, u8) {
    let mismatch = fresh && peer_version != PROTOCOL_VERSION;
    let link_ok = fresh && !mismatch;
    let known = dimmer_flags & (flags::MAINS | flags::LOCKED | flags::TIMED_OUT | flags::TRIPPED);
    if link_ok {
        ((known << 1) | 1, budget_s)
    } else {
        let mismatch = if mismatch { SPI_VERSION_MISMATCH } else { 0 };
        (((known & !flags::TRIPPED) << 1) | mismatch, 0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::EXPOSURE_MAX_ON_MS;
    use crate::exposure::Exposure;

    const CLEAN: Option<u16> = Some(APPLIED_NONE);

    #[test]
    fn restarted_pico_needs_a_host_off_before_the_lamp() {
        let mut gate = Gate::blocked_until_off();
        assert_eq!(gate.step(12_000, Some(PROTOCOL_VERSION), false, 0), None);
        assert!(gate.blocked());
        assert_eq!(
            gate.step(ALPHA_OFF, Some(PROTOCOL_VERSION), true, 100),
            Some(ALPHA_OFF)
        );
        assert!(!gate.blocked());
        assert_eq!(
            gate.step(12_000, Some(PROTOCOL_VERSION), false, 200),
            Some(12_000)
        );
    }

    /// A gate with a host OFF whose first frame was ACKed at time 0.
    fn off_gate() -> Gate {
        let mut g = Gate::new();
        assert_eq!(g.step(ALPHA_OFF, V, true, 0), Some(ALPHA_OFF));
        g.off_sent(true);
        g
    }

    /// One retry: the next frame and its status read.
    fn retry(g: &mut Gate, now: u32, acked: bool, applied: Option<u16>) {
        assert_eq!(g.step(ALPHA_OFF, V, false, now), Some(ALPHA_OFF));
        g.off_sent(acked);
        g.status_read(applied);
    }

    #[test]
    fn a_host_off_is_resent_until_confirmed() {
        let mut g = off_gate();
        g.status_read(CLEAN);
        assert_eq!(g.step(ALPHA_OFF, V, false, OFF_RETRY_MS - 1), None);
        retry(&mut g, OFF_RETRY_MS, true, CLEAN);
        // Two clean reads, but not yet OFF_SENDS frames.
        assert!(g.off_pending());
        retry(&mut g, 2 * OFF_RETRY_MS, true, CLEAN);
        assert!(!g.off_pending());
        assert_eq!(g.step(ALPHA_OFF, V, false, 3 * OFF_RETRY_MS), None);
    }

    #[test]
    fn a_lit_or_failed_read_restarts_the_count() {
        for bad in [Some(12_000), None] {
            let mut g = off_gate();
            retry(&mut g, 100, true, CLEAN);
            retry(&mut g, 200, true, bad);
            retry(&mut g, 300, true, CLEAN);
            assert!(g.off_pending(), "{bad:?}");
            retry(&mut g, 400, true, CLEAN);
            assert!(!g.off_pending(), "{bad:?}");
        }
    }

    #[test]
    fn a_read_without_an_acked_off_does_not_count() {
        let mut g = Gate::new();
        assert_eq!(g.step(ALPHA_OFF, V, true, 0), Some(ALPHA_OFF));
        g.off_sent(false);
        for i in 1..20 {
            retry(&mut g, i * OFF_RETRY_MS, false, CLEAN);
        }
        assert!(g.off_pending());
    }

    #[test]
    fn reads_before_the_first_acked_off_are_not_kept() {
        let mut g = Gate::new();
        assert_eq!(g.step(ALPHA_OFF, V, true, 0), Some(ALPHA_OFF));
        g.off_sent(false);
        g.status_read(CLEAN);
        g.status_read(CLEAN);
        for _ in 0..OFF_SENDS {
            g.off_sent(true);
        }
        g.status_read(CLEAN);
        assert!(g.off_pending());
    }

    #[test]
    fn a_new_request_cancels_a_pending_off() {
        let mut g = off_gate();
        assert_eq!(g.step(12_000, V, false, 100), Some(12_000));
        assert!(!g.off_pending());
        assert_eq!(g.step(ALPHA_OFF, V, false, 200), None);
    }

    #[test]
    fn a_dropped_request_does_not_cancel_a_pending_off() {
        let mut g = off_gate();
        assert_eq!(g.step(12_000, None, false, 100), Some(ALPHA_OFF));
        assert!(g.blocked() && g.off_pending());
    }

    #[test]
    fn a_repeated_host_off_keeps_the_count() {
        let mut g = off_gate();
        retry(&mut g, 100, true, CLEAN);
        assert_eq!(g.step(ALPHA_OFF, V, true, 200), Some(ALPHA_OFF));
        g.off_sent(true);
        g.status_read(CLEAN);
        assert!(!g.off_pending());
    }

    #[test]
    fn the_retry_time_wraps() {
        let mut g = Gate::new();
        assert_eq!(g.step(ALPHA_OFF, V, true, u32::MAX), Some(ALPHA_OFF));
        assert_eq!(g.step(ALPHA_OFF, V, false, 10), None);
        assert_eq!(g.step(ALPHA_OFF, V, false, 99), Some(ALPHA_OFF));
    }

    #[test]
    fn spi_fields_shift_the_dimmer_flags_and_carry_the_budget() {
        let all = flags::MAINS | flags::LOCKED | flags::TIMED_OUT | flags::TRIPPED;
        assert_eq!(
            spi_status_fields(all, 77, true, PROTOCOL_VERSION),
            (0b1_1111, 77)
        );
        assert_eq!(
            spi_status_fields(flags::TRIPPED, 0, true, PROTOCOL_VERSION),
            (0b1_0001, 0)
        );
        assert_eq!(
            spi_status_fields(flags::MAINS, 120, true, PROTOCOL_VERSION),
            (0b0_0011, 120)
        );
        // An unknown high bit never leaks into the reply.
        assert_eq!(spi_status_fields(0xF0, 5, true, PROTOCOL_VERSION), (0b1, 5));
    }

    #[test]
    fn spi_fields_without_a_fresh_status_report_budget_0_and_not_tripped() {
        let (f, b) = spi_status_fields(flags::TRIPPED | flags::MAINS, 200, false, PROTOCOL_VERSION);
        assert_eq!(b, 0);
        // Link bit and tripped bit clear; the older flags keep their old behaviour.
        assert_eq!(f, flags::MAINS << 1);
    }

    #[test]
    fn a_version_mismatch_is_flagged_and_is_not_a_working_link() {
        let (f, b) = spi_status_fields(flags::MAINS | flags::TRIPPED, 50, true, 1);
        assert_eq!((f, b), ((flags::MAINS << 1) | SPI_VERSION_MISMATCH, 0));
        // Stale data says nothing about the version.
        assert_eq!(spi_status_fields(0, 0, false, 1), (0, 0));
    }

    #[test]
    fn the_restart_flag_is_set_only_for_a_while_after_a_watchdog_boot() {
        assert_eq!(spi_restarted_flag(true, 0), SPI_RESTARTED);
        assert_eq!(
            spi_restarted_flag(true, RESTARTED_REPORT_MS - 1),
            SPI_RESTARTED
        );
        assert_eq!(spi_restarted_flag(true, RESTARTED_REPORT_MS), 0);
        assert_eq!(spi_restarted_flag(false, 0), 0);
    }

    const V: Option<u8> = Some(PROTOCOL_VERSION);

    #[test]
    fn only_a_matching_version_lets_alpha_through() {
        assert_eq!(Gate::new().step(12_000, V, false, 0), Some(12_000));
        assert_eq!(Gate::new().step(12_000, Some(1), false, 0), None);
        assert_eq!(Gate::new().step(12_000, None, false, 0), None);
    }

    #[test]
    fn a_host_off_passes_while_gated_or_mismatched() {
        for peer in [None, Some(1), V] {
            assert_eq!(
                Gate::new().step(ALPHA_OFF, peer, true, 0),
                Some(ALPHA_OFF),
                "{peer:?}"
            );
        }
    }

    #[test]
    fn a_closed_gate_drops_the_request_until_a_host_off() {
        let mut g = Gate::new();
        assert_eq!(g.step(12_000, V, false, 0), Some(12_000));
        assert_eq!(g.step(12_000, None, false, 0), None);
        assert!(g.blocked());
        // The Pi keepalive repeats the on-request after the status is back.
        assert_eq!(g.step(12_000, V, false, 0), None);
        assert_eq!(g.step(ALPHA_OFF, V, true, 0), Some(ALPHA_OFF));
        assert_eq!(g.step(12_000, V, false, 0), Some(12_000));
    }

    /// Pico and dimmer in 500 ms steps, the lamp trip rules included.
    struct Bench {
        gate: Gate,
        dimmer: Exposure,
        now: u32,
        on: bool,
    }

    impl Bench {
        fn tripped() -> Self {
            let mut bench = Self {
                gate: Gate::new(),
                dimmer: Exposure::new(),
                now: 0,
                on: false,
            };
            bench.run(12_000, Some(0), false, V, EXPOSURE_MAX_ON_MS + 1_000);
            assert!(bench.dimmer.tripped());
            bench
        }

        /// Returns true if the lamp was on in any step.
        fn run(
            &mut self,
            requested: u16,
            host_age: Option<u32>,
            link_lost: bool,
            peer: Option<u8>,
            ms: u32,
        ) -> bool {
            let mut lit = false;
            for _ in 0..ms / 500 {
                self.now += 500;
                let alpha = alpha_to_send(requested, host_age, link_lost);
                match self.gate.step(alpha, peer, false, self.now) {
                    Some(a) => {
                        let on = a != ALPHA_OFF;
                        self.on = self.dimmer.apply(self.now, self.on, on, !on) && on;
                    }
                    // No frame: the dimmer deadman turns the lamp off, which is no host OFF.
                    None => {
                        self.dimmer.apply(self.now, self.on, false, false);
                        self.on = false;
                    }
                }
                self.on &= !self.dimmer.tripped();
                lit |= self.on;
            }
            lit
        }

        /// The Pi asks for the lamp again, with no OFF since the trip.
        fn stays_off(&mut self) {
            assert!(!self.run(12_000, Some(0), false, V, 5_000));
            assert!(self.dimmer.tripped());
        }
    }

    #[test]
    fn a_status_outage_does_not_clear_an_exposure_trip() {
        let mut bench = Bench::tripped();
        bench.run(12_000, Some(0), false, None, EXPOSURE_MAX_ON_MS);
        bench.stays_off();
    }

    #[test]
    fn a_lost_spi_link_does_not_clear_an_exposure_trip() {
        let mut bench = Bench::tripped();
        bench.run(12_000, Some(0), true, V, EXPOSURE_MAX_ON_MS);
        bench.stays_off();
    }

    #[test]
    fn a_stalled_pi_does_not_clear_an_exposure_trip() {
        let mut bench = Bench::tripped();
        bench.run(12_000, Some(HOST_TIMEOUT_MS), false, V, EXPOSURE_MAX_ON_MS);
        bench.stays_off();
    }

    #[test]
    fn a_pico_reboot_does_not_clear_an_exposure_trip() {
        let mut bench = Bench::tripped();
        bench.gate = Gate::new();
        bench.run(ALPHA_OFF, None, false, V, EXPOSURE_MAX_ON_MS);
        bench.stays_off();
    }

    #[test]
    fn boot_before_any_command_is_off() {
        assert_eq!(alpha_to_send(0, None, false), ALPHA_OFF);
        assert_eq!(alpha_to_send(9_000, None, false), ALPHA_OFF);
    }

    #[test]
    fn a_recent_valid_command_passes_through() {
        assert_eq!(alpha_to_send(9_000, Some(0), false), 9_000);
        assert_eq!(alpha_to_send(0, Some(HOST_TIMEOUT_MS - 1), false), 0);
    }

    #[test]
    fn host_timeout_turns_the_lamp_off() {
        assert_eq!(
            alpha_to_send(9_000, Some(HOST_TIMEOUT_MS), false),
            ALPHA_OFF
        );
        assert_eq!(alpha_to_send(0, Some(u32::MAX), false), ALPHA_OFF);
    }

    #[test]
    fn a_lost_spi_link_turns_the_lamp_off() {
        assert_eq!(alpha_to_send(9_000, Some(0), true), ALPHA_OFF);
    }

    #[test]
    fn a_link_gap_leaves_the_lamp_off_until_a_new_command() {
        // The Pico clears its host timestamp on link loss: no command seen.
        assert_eq!(alpha_to_send(ALPHA_OFF, None, false), ALPHA_OFF);
    }

    #[test]
    fn an_out_of_range_request_never_passes() {
        assert_eq!(alpha_to_send(u16::MAX, Some(0), false), ALPHA_OFF);
    }

    #[test]
    fn an_on_request_made_after_an_idle_link_loss_is_dropped() {
        let mut g = Gate::new();
        assert_eq!(g.step(ALPHA_OFF, V, false, 0), None);
        // The dimmer goes quiet while the lamp is idle, then the host asks for light.
        assert_eq!(g.step(ALPHA_OFF, None, false, 10), None);
        assert_eq!(g.step(12_000, None, false, 20), None);
        assert!(g.blocked());
        assert_eq!(g.step(12_000, V, false, 30), None);
    }
}
