//! Probe&Track global MPPT for the RP2040, in integer math.
//!
//! This is a port of `mpp_sdk/algorithms/probe_and_track.py`. Read that file for the method.
//! V is in mV, I in mA, and duty is a `u16` in the counts of `mppt-po` (65536 is 1.0).
//! On the SEPIC, raising duty lowers the panel voltage.
#![no_std]

use mppt_po::PerturbAndObserve;

/// Number of duties that one search measures.
pub const PROBES: usize = 3;

/// A duty jump above this (0.1) gets one more period before the reading.
fn big_jump(a: u16, b: u16) -> bool {
    u32::from(a.abs_diff(b)) * 10 > 65536
}

/// Settings. The threshold is in permille (1000 is 1.0).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Config {
    pub initial_duty: u16,
    pub probes: [u16; PROBES],
    pub track_step: u16,
    pub min_duty: u16,
    pub max_duty: u16,
    /// 0 is the Python `None`: no change detector.
    pub restart_threshold: u16,
    pub restart_samples: u16,
    /// 0 is the Python `None`: no periodic search.
    pub rescan_period: u32,
}

impl Config {
    /// The frozen bench settings (`BENCH_TUNING["Probe&Track"]`) with the bench duty limits 0.1 to 0.9.
    pub const BENCH: Config = Config {
        initial_duty: 32768,
        probes: [9830, 22938, 36045],
        track_step: 452,
        min_duty: 6554,
        max_duty: 58982,
        restart_threshold: 300,
        restart_samples: 2,
        rescan_period: 0,
    };

    /// The defaults of the Python class, with the firmware `DUTY_MAX`.
    pub const DEFAULT: Config = Config {
        track_step: 66,
        min_duty: 3277,
        max_duty: 62258,
        ..Config::BENCH
    };
}

/// Port of `PowerChangeDetector` with `smoothing` 1.0.
#[derive(Clone, Copy, Debug, Default)]
struct Detector {
    reference: Option<u32>,
    count: u16,
    armed: bool,
}

impl Detector {
    fn update(&mut self, power: u32, threshold: u16, samples: u16) -> bool {
        let Some(reference) = self.reference else {
            self.reference = Some(power);
            return false;
        };
        let within = u64::from(power.abs_diff(reference)) * 1000
            <= u64::from(reference) * u64::from(threshold);
        if !self.armed {
            if within {
                self.count += 1;
                if self.count >= samples {
                    self.armed = true;
                    self.count = 0;
                }
            } else {
                self.count = 0;
            }
            self.reference = Some(power);
            return false;
        }
        if within {
            self.count = 0;
            self.reference = Some(power);
            return false;
        }
        self.count += 1;
        if self.count >= samples {
            *self = Detector::default();
            return true;
        }
        false
    }
}

#[derive(Clone, Debug)]
pub struct ProbeAndTrack {
    cfg: Config,
    duty: u16,
    wait: bool,
    /// Probes commanded in this search.
    sent: usize,
    best_duty: u16,
    best_power: Option<u32>,
    /// None during a search.
    tracker: Option<PerturbAndObserve>,
    detector: Detector,
    steps_tracking: u32,
}

impl ProbeAndTrack {
    pub fn new(mut cfg: Config) -> Self {
        // No panic on a bad config: a panic resets the Pico.
        cfg.min_duty = cfg.min_duty.min(cfg.max_duty);
        for probe in &mut cfg.probes {
            *probe = (*probe).max(cfg.min_duty).min(cfg.max_duty);
        }
        cfg.restart_samples = cfg.restart_samples.max(1);
        Self {
            cfg,
            duty: cfg.initial_duty.max(cfg.min_duty).min(cfg.max_duty),
            wait: false,
            sent: 0,
            best_duty: cfg.probes[0],
            best_power: None,
            tracker: None,
            detector: Detector::default(),
            steps_tracking: 0,
        }
    }

    pub fn duty(&self) -> u16 {
        self.duty
    }

    /// True during a search, false while P&O tracks.
    pub fn searching(&self) -> bool {
        self.tracker.is_none()
    }

    /// Takes the latest V (mV) and I (mA), returns the next duty.
    pub fn step(&mut self, v_mv: u16, i_ma: u16) -> u16 {
        if self.wait {
            self.wait = false;
            return self.duty;
        }
        let power = u32::from(v_mv) * u32::from(i_ma);
        if self.tracker.is_some() {
            self.steps_tracking = self.steps_tracking.saturating_add(1);
            if !self.restart_due(power)
                && let Some(tracker) = &mut self.tracker
            {
                self.duty = tracker.step(v_mv, i_ma);
                return self.duty;
            }
            self.begin_probe();
        } else if self.sent > 0 && Some(power) > self.best_power {
            // The reading belongs to the duty of the previous probe.
            self.best_power = Some(power);
            self.best_duty = self.duty;
        }

        if let Some(&probe) = self.cfg.probes.get(self.sent) {
            self.sent += 1;
            return self.jump(probe);
        }

        self.tracker = Some(PerturbAndObserve::new(mppt_po::Config {
            initial_duty: self.best_duty,
            step: self.cfg.track_step,
            min_duty: self.cfg.min_duty,
            max_duty: self.cfg.max_duty,
        }));
        self.steps_tracking = 0;
        self.jump(self.best_duty)
    }

    fn jump(&mut self, duty: u16) -> u16 {
        self.wait = big_jump(duty, self.duty);
        self.duty = duty;
        duty
    }

    fn restart_due(&mut self, power: u32) -> bool {
        // The detector gets no sample on a periodic restart, as in Python.
        let rescan = self.cfg.rescan_period != 0 && self.steps_tracking >= self.cfg.rescan_period;
        rescan
            || (self.cfg.restart_threshold != 0
                && self.detector.update(
                    power,
                    self.cfg.restart_threshold,
                    self.cfg.restart_samples,
                ))
    }

    fn begin_probe(&mut self) {
        self.tracker = None;
        self.sent = 0;
        self.best_duty = self.cfg.probes[0];
        self.best_power = None;
        self.detector = Detector::default();
    }
}
