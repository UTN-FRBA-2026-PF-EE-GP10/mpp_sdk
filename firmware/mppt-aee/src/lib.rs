//! AEE (ant explore-exploit) global MPPT for the RP2040, in integer math.
//!
//! This is a port of `mpp_sdk/algorithms/explore_exploit.py`. Read that file for the method.
//! V is in mV, I in mA, and duty is a `u16` (0..=65535 is 0..1).
//! On the SEPIC, raising duty lowers the panel voltage.
#![no_std]

/// Duty 1.0 in the internal fixed point (Q60). It holds every `f64` duty of the Python class
/// exactly, so [`round53`] can round sums the way Python does.
const FULL: u64 = 1 << 60;

const MIN_DUTY_GAP: u64 = duty_ppm(5_000);
const BIG_JUMP: u64 = duty_ppm(100_000);
const MAX_POINTS: usize = 20;
const SETTLED: u32 = 30;
const MAX_SETTLE_STEPS: u8 = 10;
const DARK: u32 = 20;
/// Pheromone 1.0. Q60 keeps the order of the scores for about 55 searches without a deposit.
const ONE_SCORE: u64 = 1 << 60;

/// Largest `memory_size`. Larger values are cut to this.
pub const MEMORY_MAX: usize = 8;
/// Largest `restart_samples`. Larger values are cut to this.
pub const RESTART_SAMPLES_MAX: u16 = 7;

/// Rounds to 53 significant bits, ties to even, as each `f64` operation does.
///
/// The Python class compares a duty jump with 0.1, and jumps of exactly one tenth happen
/// (0.3 to 0.4 is "above 0.1" in `f64`, 0.2 to 0.3 is not). Exact math would differ.
const fn round53(x: u64) -> u64 {
    let drop = (u64::BITS - x.leading_zeros()).saturating_sub(53);
    if drop == 0 {
        return x;
    }
    let half = 1 << (drop - 1);
    let odd = (x >> drop) & 1;
    ((x + half - 1 + odd) >> drop) << drop
}

/// A duty in parts per million, as the nearest `f64` in internal units.
pub const fn duty_ppm(ppm: u32) -> u64 {
    let scaled = (ppm as u128) << 60;
    // A sticky bit keeps a remainder from looking like a tie.
    let whole = (scaled / 1_000_000) as u64;
    round53(whole | !scaled.is_multiple_of(1_000_000) as u64)
}

/// `0.5 * (a + b)`.
fn midpoint(a: u64, b: u64) -> u64 {
    round53(a + b) / 2
}

fn to_counts(duty: u64) -> u16 {
    (((duty >> 16) * u64::from(u16::MAX) + (1 << 43)) >> 44) as u16
}

/// Settings. Duties come from [`duty_ppm`]. Ratios are in permille (1000 is 1.0).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Config {
    pub initial_duty: u64,
    pub track_step: u64,
    pub min_duty: u64,
    pub max_duty: u64,
    pub memory_size: u8,
    pub evaporation: u16,
    pub margin: u16,
    pub min_gap: u16,
    /// 0 is the Python `None`: always explore.
    pub accept: u16,
    /// Also reject a remembered point that is much brighter than when it was stored.
    pub two_sided_accept: bool,
    /// 0 is the Python `None`: no change detector.
    pub restart_threshold: u16,
    pub restart_samples: u16,
    /// 0 is the Python `None`: no periodic search.
    pub rescan_period: u32,
}

impl Config {
    /// The frozen bench settings (`BENCH_TUNING["AEE"]`) with the bench duty limits 0.1 to 0.9.
    /// The recall test of the bench lowered `min_duty` to 0.05: set it to replay those runs.
    pub const BENCH: Config = Config {
        initial_duty: duty_ppm(500_000),
        track_step: duty_ppm(5_600),
        min_duty: duty_ppm(100_000),
        max_duty: duty_ppm(900_000),
        memory_size: 3,
        evaporation: 480,
        margin: 92,
        min_gap: 52,
        accept: 935,
        two_sided_accept: false,
        restart_threshold: 300,
        restart_samples: 2,
        rescan_period: 0,
    };

    /// `AEE v2` of the harness: two-sided accept and twice the tracking step.
    pub const BENCH_V2: Config = Config {
        two_sided_accept: true,
        track_step: duty_ppm(11_200),
        ..Config::BENCH
    };

    /// The defaults of the Python class.
    pub const DEFAULT: Config = Config {
        initial_duty: duty_ppm(500_000),
        track_step: duty_ppm(1_000),
        min_duty: duty_ppm(50_000),
        max_duty: duty_ppm(950_000),
        memory_size: 4,
        evaporation: 700,
        margin: 50,
        min_gap: 80,
        accept: 970,
        two_sided_accept: false,
        restart_threshold: 200,
        restart_samples: 3,
        rescan_period: 0,
    };
}

/// A measured point. The field order is the sort order of the Python tuples.
#[derive(Clone, Copy, Default, PartialEq, Eq, PartialOrd, Ord)]
struct Point {
    v: u16,
    i: u16,
    duty: u64,
}

impl Point {
    fn power(&self) -> u32 {
        u32::from(self.v) * u32::from(self.i)
    }
}

/// A remembered peak.
#[derive(Clone, Copy, Default)]
struct Peak {
    v: u16,
    duty: u64,
    score: u64,
    power: u32,
}

/// A tracked sample: voltage, the duty that gave it, and power.
#[derive(Clone, Copy, Default)]
struct Tracked {
    v: u16,
    duty: u64,
    power: u32,
}

/// `a >= b * permille / 1000`, without rounding.
fn at_least(a: u32, b: u32, permille: u16) -> bool {
    u64::from(a) * 1000 >= u64::from(b) * u64::from(permille)
}

/// `a > b * permille / 1000`, without rounding.
fn above(a: u32, b: u32, permille: u32) -> bool {
    u64::from(a) * 1000 > u64::from(b) * u64::from(permille)
}

/// The P&O tracker of `mppt-po`, with the fine duty of this crate.
#[derive(Clone, Copy)]
struct Tracker {
    duty: u64,
    last: Option<(u16, u32)>,
}

impl Tracker {
    fn step(&mut self, v: u16, power: u32, cfg: &Config) -> u64 {
        let up = match self.last {
            None => true,
            Some((last_v, last_p)) => {
                if power == last_p {
                    self.last = Some((v, power));
                    return self.duty;
                }
                !(v != last_v && (power > last_p) == (v > last_v))
            }
        };
        self.last = Some((v, power));
        self.duty = if up {
            round53(self.duty.saturating_add(cfg.track_step)).min(cfg.max_duty)
        } else {
            round53(self.duty.saturating_sub(cfg.track_step)).max(cfg.min_duty)
        };
        self.duty
    }
}

/// Port of `PowerChangeDetector` with `smoothing` 1.0.
#[derive(Clone, Copy, Default)]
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

#[derive(Clone)]
pub struct AntExploreExploit {
    cfg: Config,
    detector: Detector,
    memory: [Peak; MEMORY_MAX],
    memory_len: usize,
    /// Ring of the last `restart_samples + 1` tracked samples.
    history: [Tracked; RESTART_SAMPLES_MAX as usize + 1],
    history_start: usize,
    history_len: usize,
    duty: u64,
    steps_tracking: u32,
    // The rest belongs to one search.
    tracker: Option<Tracker>,
    points: [Point; MAX_POINTS],
    points_len: usize,
    accepted: bool,
    queue: [u64; 3],
    queue_next: usize,
    queue_len: usize,
    recall: [Peak; MEMORY_MAX],
    recall_next: usize,
    recall_len: usize,
    /// Voltage and old power of the peak under trial.
    target: Option<(u16, u32)>,
    settling: Option<u32>,
    settle_steps: u8,
    tries: u8,
    pending: Option<u64>,
    wait: bool,
}

impl AntExploreExploit {
    pub fn new(mut cfg: Config) -> Self {
        // No panic on a bad config: a panic resets the Pico.
        cfg.max_duty = cfg.max_duty.min(FULL);
        cfg.min_duty = cfg.min_duty.min(cfg.max_duty);
        cfg.track_step = cfg.track_step.min(FULL);
        cfg.memory_size = cfg.memory_size.min(MEMORY_MAX as u8);
        cfg.restart_samples = cfg.restart_samples.clamp(1, RESTART_SAMPLES_MAX);
        let duty = cfg.initial_duty.max(cfg.min_duty).min(cfg.max_duty);
        let mut aee = Self {
            cfg,
            detector: Detector::default(),
            memory: [Peak::default(); MEMORY_MAX],
            memory_len: 0,
            history: [Tracked::default(); RESTART_SAMPLES_MAX as usize + 1],
            history_start: 0,
            history_len: 0,
            duty,
            steps_tracking: 0,
            tracker: None,
            points: [Point::default(); MAX_POINTS],
            points_len: 0,
            accepted: false,
            queue: [0; 3],
            queue_next: 0,
            queue_len: 0,
            recall: [Peak::default(); MEMORY_MAX],
            recall_next: 0,
            recall_len: 0,
            target: None,
            settling: None,
            settle_steps: 0,
            tries: 0,
            pending: None,
            wait: false,
        };
        aee.begin_search(Some(duty));
        aee
    }

    pub fn duty(&self) -> u16 {
        to_counts(self.duty)
    }

    /// True during a search, false while P&O tracks.
    pub fn searching(&self) -> bool {
        self.tracker.is_none()
    }

    /// Takes the latest V (mV) and I (mA), returns the next duty.
    pub fn step(&mut self, v_mv: u16, i_ma: u16) -> u16 {
        let duty = self.step_fine(v_mv, i_ma);
        to_counts(duty)
    }

    fn step_fine(&mut self, v: u16, i: u16) -> u64 {
        let power = u32::from(v) * u32::from(i);
        if let Some(mut tracker) = self.tracker {
            self.steps_tracking = self.steps_tracking.saturating_add(1);
            if self.restart_due(power) {
                // A point tracked in the dark is not a peak.
                if self.history_len > 0 {
                    let oldest = self.history[self.history_start];
                    if above(oldest.power, power, DARK) {
                        self.deposit(oldest);
                    }
                }
                self.begin_search(None);
                self.settling = Some(power);
                return self.duty;
            }
            // `v` belongs to the duty of the previous call.
            self.push_history(Tracked {
                v,
                duty: self.duty,
                power,
            });
            self.duty = tracker.step(v, power, &self.cfg);
            self.tracker = Some(tracker);
            return self.duty;
        }

        if let Some(before) = self.settling {
            self.settle_steps += 1;
            let changed = above(power.abs_diff(before), power.max(before), SETTLED);
            if changed && self.settle_steps < MAX_SETTLE_STEPS {
                self.settling = Some(power);
                return self.duty;
            }
            self.settling = None;
            self.push_point(Point {
                v,
                i,
                duty: self.duty,
            });
        }

        if let Some(duty) = self.pending {
            if self.wait {
                self.wait = false;
                return self.duty;
            }
            self.push_point(Point { v, i, duty });
            self.pending = None;
        }

        if let Some(duty) = self.next_probe() {
            return self.command(duty);
        }

        // The first of equal powers, like the Python `max`.
        let mut best = self.points[0];
        for p in &self.points[1..self.points_len] {
            if p.power() > best.power() {
                best = *p;
            }
        }
        self.tracker = Some(Tracker {
            duty: best.duty,
            last: None,
        });
        self.steps_tracking = 0;
        self.duty = best.duty;
        self.push_history(Tracked {
            v: best.v,
            duty: best.duty,
            power: best.power(),
        });
        best.duty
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

    fn push_history(&mut self, sample: Tracked) {
        let cap = usize::from(self.cfg.restart_samples) + 1;
        if self.history_len < cap {
            self.history[(self.history_start + self.history_len) % cap] = sample;
            self.history_len += 1;
        } else {
            self.history[self.history_start] = sample;
            self.history_start = (self.history_start + 1) % cap;
        }
    }

    fn push_point(&mut self, point: Point) {
        if self.points_len < MAX_POINTS {
            self.points[self.points_len] = point;
            self.points_len += 1;
        }
    }

    fn begin_search(&mut self, first_duty: Option<u64>) {
        self.tracker = None;
        self.history_start = 0;
        self.history_len = 0;
        self.detector = Detector::default();
        self.points_len = 0;
        self.accepted = false;
        let (max, min) = (self.cfg.max_duty, self.cfg.min_duty);
        (self.queue, self.queue_len) = match first_duty {
            Some(first) => ([first, max, min], 3),
            None => ([max, min, 0], 2),
        };
        self.queue_next = 0;
        // Best score first. Insertion sort: it is stable, like the Python `sorted`.
        for k in 0..self.memory_len {
            let peak = self.memory[k];
            let mut at = k;
            while at > 0 && self.recall[at - 1].score < peak.score {
                self.recall[at] = self.recall[at - 1];
                at -= 1;
            }
            self.recall[at] = peak;
        }
        self.recall_next = 0;
        self.recall_len = self.memory_len;
        self.target = None;
        self.settling = None;
        self.settle_steps = 0;
        self.tries = 0;
        self.pending = None;
        self.wait = false;
    }

    fn command(&mut self, duty: u64) -> u64 {
        let duty = duty.max(self.cfg.min_duty).min(self.cfg.max_duty);
        self.wait = round53(duty.abs_diff(self.duty)) > BIG_JUMP;
        self.pending = Some(duty);
        self.duty = duty;
        duty
    }

    fn top_voltage(&self) -> u16 {
        let mut top = 0;
        for p in &self.points[..self.points_len] {
            top = top.max(p.v);
        }
        top
    }

    fn sorted_points(&self) -> [Point; MAX_POINTS] {
        let mut pts = self.points;
        pts[..self.points_len].sort_unstable();
        pts
    }

    /// Duty for a voltage, between the measured points around it.
    fn duty_for(&self, target: u16) -> Option<u64> {
        let pts = self.sorted_points();
        for w in pts[..self.points_len].windows(2) {
            let (a, b) = (w[0], w[1]);
            if a.v <= target
                && target <= b.v
                && a.v < b.v
                && round53(a.duty.abs_diff(b.duty)) >= MIN_DUTY_GAP
            {
                // Halfway to the straight line: V(D) is far from linear.
                let rise = round53(a.duty.abs_diff(b.duty));
                let (num, den) = (u64::from(target - a.v), u64::from(b.v - a.v));
                // Split so that the product stays in a u64.
                let part = round53(rise / den * num + rise % den * num / den);
                let line = if b.duty >= a.duty {
                    round53(a.duty + part)
                } else {
                    round53(a.duty - part)
                };
                return Some(midpoint(line, midpoint(a.duty, b.duty)));
            }
        }
        None
    }

    /// Next duty of the exploit stage, or `None` when it is over.
    fn next_recall(&mut self) -> Option<u64> {
        if let Some((target, old_power)) = self.target {
            // A target is only set after a command, so there is a point.
            let last = self.points[self.points_len - 1];
            let now = last.power();
            // A point stored in the dark would pass this check in any light.
            if self.cfg.accept != 0
                && at_least(now, old_power, self.cfg.accept)
                // Much brighter than before can be a lesser peak of another shading.
                && (!self.cfg.two_sided_accept || at_least(old_power, now, self.cfg.accept))
                && above(old_power, now, DARK)
            {
                self.recall_len = self.recall_next;
                self.queue_len = self.queue_next;
                self.accepted = true;
                self.target = None;
                return None;
            }
            // |v - target| > 0.5 * min_gap * max(top, target)
            let top = self.top_voltage().max(target);
            let off = u64::from(last.v.abs_diff(target)) * 2000
                > u64::from(self.cfg.min_gap) * u64::from(top);
            if off
                && self.tries < 2
                && let Some(duty) = self.duty_for(target)
            {
                self.tries += 1;
                return Some(duty);
            }
            self.target = None;
        }
        if self.recall_next < self.recall_len {
            let peak = self.recall[self.recall_next];
            self.recall_next += 1;
            self.target = Some((peak.v, peak.power));
            self.tries = 0;
            return Some(peak.duty);
        }
        None
    }

    /// Duty inside the interval that could hide the highest peak.
    fn next_scout(&self) -> Option<u64> {
        let pts = self.sorted_points();
        let pts = &pts[..self.points_len];
        let best = pts.iter().map(Point::power).max().unwrap_or(0);
        // In power * 1000, so that the margin needs no rounding.
        let mut floor = u64::from(best) * (1000 + u64::from(self.cfg.margin));
        let gap = u64::from(self.cfg.min_gap) * u64::from(self.top_voltage());
        let mut duty = None;
        for w in pts.windows(2) {
            let (a, b) = (w[0], w[1]);
            let bound = u64::from(b.v) * u64::from(a.i) * 1000;
            if bound > floor
                && u64::from(b.v - a.v) * 1000 > gap
                && round53(a.duty.abs_diff(b.duty)) >= MIN_DUTY_GAP
            {
                floor = bound;
                duty = Some(midpoint(a.duty, b.duty));
            }
        }
        duty
    }

    fn next_probe(&mut self) -> Option<u64> {
        if self.points_len >= MAX_POINTS {
            return None;
        }
        let duty = self.next_recall();
        if duty.is_some() || self.accepted {
            return duty;
        }
        if self.queue_next < self.queue_len {
            self.queue_next += 1;
            return Some(self.queue[self.queue_next - 1]);
        }
        self.next_scout()
    }

    /// Adds pheromone to a peak and lets all the others evaporate.
    fn deposit(&mut self, s: Tracked) {
        let used = &mut self.memory[..self.memory_len];
        // A dark panel has no peak worth remembering.
        let brightest = used.iter().map(|e| e.power).max().unwrap_or(0);
        if self.cfg.memory_size == 0 || !above(s.power, brightest, DARK) {
            return;
        }
        let evaporation = u64::from(self.cfg.evaporation.min(1000));
        for e in used.iter_mut() {
            // Split so that the product stays in a u64.
            e.score = e.score / 1000 * evaporation + e.score % 1000 * evaporation / 1000;
        }
        let top = used.iter().map(|e| e.v).max().unwrap_or(0).max(s.v);
        let near = u64::from(self.cfg.min_gap) * u64::from(top);
        for e in used.iter_mut() {
            if u64::from(e.v.abs_diff(s.v)) * 1000 <= near {
                (e.v, e.duty, e.power) = (s.v, s.duty, s.power);
                e.score = e.score.saturating_add(ONE_SCORE);
                return;
            }
        }
        if self.memory_len >= usize::from(self.cfg.memory_size) {
            let mut worst = 0;
            for k in 1..self.memory_len {
                if self.memory[k].score < self.memory[worst].score {
                    worst = k;
                }
            }
            self.memory.copy_within(worst + 1..self.memory_len, worst);
            self.memory_len -= 1;
        }
        self.memory[self.memory_len] = Peak {
            v: s.v,
            duty: s.duty,
            score: ONE_SCORE,
            power: s.power,
        };
        self.memory_len += 1;
    }
}
