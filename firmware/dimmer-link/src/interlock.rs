//! Keeps the Wi-Fi radio and the lamp from ever being active together.
//!
//! Wi-Fi tasks preempt the firing timer, and a flash write stalls the zero-cross interrupt.
//! So the radio is up only in a window after boot, while the lamp is off, and the first
//! on-command closes it for good. A new image that is not confirmed yet keeps the lamp off.

/// The update window after boot.
pub const WINDOW_MS: u32 = 600_000;
/// An image on trial that is not confirmed by this time is rebooted, which rolls it back.
pub const CONFIRM_DEADLINE_MS: u32 = 60_000;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Radio {
    Off,
    /// Up, or coming up, and waiting for a client.
    Open,
    Updating,
    /// Told to stop. The radio may still be on.
    Closing,
}

#[derive(Debug)]
pub struct Interlock {
    radio: Radio,
    unconfirmed: bool,
}

impl Interlock {
    pub const fn new() -> Self {
        Self {
            radio: Radio::Off,
            unconfirmed: false,
        }
    }

    pub fn radio(&self) -> Radio {
        self.radio
    }

    pub fn unconfirmed(&self) -> bool {
        self.unconfirmed
    }

    /// At boot: the running image is on trial.
    pub fn set_unconfirmed(&mut self, unconfirmed: bool) {
        self.unconfirmed = unconfirmed;
    }

    /// Before the radio starts.
    pub fn open(&mut self) {
        if self.radio == Radio::Off {
            self.radio = Radio::Open;
        }
    }

    /// An on-command arrived. False: the lamp must stay off. The host repeats the command,
    /// so it is accepted once the radio has stopped.
    pub fn lamp_request(&mut self) -> bool {
        match self.radio {
            _ if self.unconfirmed => false,
            Radio::Off => true,
            Radio::Open => {
                self.radio = Radio::Closing;
                false
            }
            Radio::Updating | Radio::Closing => false,
        }
    }

    /// Accepted only with the radio open and the output off.
    pub fn begin_update(&mut self, lamp_off: bool) -> bool {
        let ok = lamp_off && !self.unconfirmed && self.radio == Radio::Open;
        if ok {
            self.radio = Radio::Updating;
        }
        ok
    }

    /// The update failed or was aborted.
    pub fn end_update(&mut self) {
        if self.radio == Radio::Updating {
            self.radio = Radio::Open;
        }
    }

    /// The window expired. A running update has its own time limit.
    pub fn close(&mut self) {
        if self.radio == Radio::Open {
            self.radio = Radio::Closing;
        }
    }

    /// The radio is down.
    pub fn stopped(&mut self) {
        self.radio = Radio::Off;
    }

    /// The new image started well enough to take another update.
    pub fn confirm(&mut self) {
        self.unconfirmed = false;
    }
}

impl Default for Interlock {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lamp_is_free_without_radio() {
        assert!(Interlock::new().lamp_request());
    }

    #[test]
    fn first_on_command_closes_the_radio() {
        let mut lock = Interlock::new();
        lock.open();
        assert!(!lock.lamp_request());
        assert_eq!(lock.radio(), Radio::Closing);
        assert!(!lock.begin_update(true));
        assert!(!lock.lamp_request());
        lock.stopped();
        assert!(lock.lamp_request());
    }

    #[test]
    fn update_needs_the_lamp_off_and_refuses_on_commands() {
        let mut lock = Interlock::new();
        assert!(!lock.begin_update(true));
        lock.open();
        assert!(!lock.begin_update(false));
        assert!(lock.begin_update(true));
        assert!(!lock.lamp_request());
        lock.close();
        assert_eq!(lock.radio(), Radio::Updating);
        lock.end_update();
        assert_eq!(lock.radio(), Radio::Open);
        lock.close();
        assert_eq!(lock.radio(), Radio::Closing);
    }

    #[test]
    fn image_on_trial_keeps_the_lamp_off_and_takes_no_update() {
        let mut lock = Interlock::new();
        lock.set_unconfirmed(true);
        assert!(!lock.lamp_request());
        lock.open();
        assert!(!lock.lamp_request());
        assert_eq!(lock.radio(), Radio::Open);
        assert!(!lock.begin_update(true));
        lock.confirm();
        assert!(lock.begin_update(true));
    }

    #[test]
    fn open_and_end_update_act_only_in_their_own_state() {
        let mut lock = Interlock::new();
        lock.end_update();
        assert_eq!(lock.radio(), Radio::Off);
        lock.open();
        lock.close();
        // A closing radio stays closing until it reports that it stopped.
        lock.open();
        assert_eq!(lock.radio(), Radio::Closing);
        lock.end_update();
        assert_eq!(lock.radio(), Radio::Closing);
        assert!(!lock.begin_update(true));
    }

    #[test]
    fn the_radio_window_and_the_trial_deadline_are_pinned() {
        assert_eq!(WINDOW_MS, 600_000);
        assert_eq!(CONFIRM_DEADLINE_MS, 60_000);
    }
}
