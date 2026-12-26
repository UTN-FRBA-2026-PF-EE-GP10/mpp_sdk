// Scan and Track. Mirrors mpp_sdk/algorithms/scan_and_track.py.
module scan_and_track {
  import env.* from "./env"
  import restart.* from "./restart"
  import po as PO from "./po"

  type Cfg = { min_duty: int, max_duty: int, scan_step: int, track_step: int,
               th: int, samples: int, rescan: int }
  type State = { duty: int, scanning: bool, idx: int, pending: bool, powers: List[int],
                 tracker: PO::State, det: Det, steps: int }

  pure def grid_size(c: Cfg): int = (c.max_duty - c.min_duty + c.scan_step - 1) / c.scan_step + 1

  pure def grid(c: Cfg, k: int): int =
    clampi(c.min_duty + k * c.scan_step, c.min_duty, c.max_duty)

  pure def track_cfg(c: Cfg): PO::Cfg =
    { step: c.track_step, min_duty: c.min_duty, max_duty: c.max_duty }

  pure def begin(s: State): State =
    { ...s, scanning: true, idx: 0, pending: false, powers: [], det: DET0 }

  pure def start(c: Cfg): State =
    { duty: grid(c, 0), scanning: true, idx: 0, pending: false, powers: [],
      tracker: PO::start(track_cfg(c), c.min_duty), det: DET0, steps: 0 }

  // Index of the first maximum.
  pure def first_best(xs: List[int]): int =
    range(0, xs.length()).foldl(0, (b, k) => if (xs[k] > xs[b]) k else b)

  pure def advance(s: State, c: Cfg, v: int, i: int): State = {
    val steps = s.steps + 1
    val fire = if (s.scanning) { det: s.det, fired: false }
               else due(s.det, c.th, c.samples, c.rescan, steps, v * i)
    val s1 = if (fire.fired) begin({ ...s, steps: steps })
             else { ...s, det: fire.det, steps: steps }
    if (s1.scanning) {
      val powers = if (s1.pending) s1.powers.append(v * i) else s1.powers
      if (s1.idx < grid_size(c))
        { ...s1, powers: powers, duty: grid(c, s1.idx), pending: true, idx: s1.idx + 1 }
      else {
        val best = grid(c, first_best(powers))
        { ...s1, powers: powers, scanning: false, tracker: PO::start(track_cfg(c), best),
          steps: 0, duty: best }
      }
    } else {
      val t = PO::step(s1.tracker, track_cfg(c), v, i)
      { ...s1, tracker: t, duty: t.duty }
    }
  }
}

module scan_sys {
  import env.* from "./env"
  import scan_and_track.* from "./scan_and_track"

  const CHAOS: bool
  // Ticks a light stays before it can change.
  const MIN_AGE: int
  const MAX_CHANGES: int
  // True: the light also changes in small steps.
  const DRIFT: bool

  // Bench settings in counts. The scan step is rounded so that the last grid
  // point is clipped to the limit, as on the bench.
  pure val CFG = { min_duty: MIN_DUTY, max_duty: MAX_DUTY, scan_step: 6000,
                   track_step: 544, th: 300, samples: 2, rescan: 0 }

  var light: Light
  var age: int
  var changes: int
  var s: State
  var obs: Reading
  var cfg: Cfg
  // Light changed since the last search began.
  var changed: bool
  // A search began although the light did not change.
  var spurious: bool
  var search_steps: int

  action init = {
    nondet start_light = oneOf(LIGHTS)
    all {
      light' = start_light,
      age' = 0,
      changes' = 0,
      s' = start(CFG),
      obs' = { v: 0, i: 0 },
      cfg' = CFG,
      changed' = false,
      spurious' = false,
      search_steps' = 0,
    }
  }

  action tick = {
    nondet cv = oneOf(Set(0, 100, 101, 200, 300))
    nondet ci = oneOf(Set(0, 100, 101, 200))
    val r = if (CHAOS) { v: cv, i: ci } else read(light, s.duty)
    val s2 = advance(s, CFG, r.v, r.i)
    val began = s2.scanning and not(s.scanning)
    all {
      s' = s2,
      obs' = r,
      search_steps' = if (not(s2.scanning) or began) 0 else search_steps + 1,
      spurious' = (spurious or (began and not(changed))),
      changed' = if (began) false else changed,
      age' = age + 1,
      changes' = changes,
      light' = light,
      cfg' = cfg,
    }
  }

  action change_light = {
    nondet new_light = oneOf(LIGHTS.union(Set({ shape: 0, level: 0 }, { shape: 0, level: -1 })))
    all {
      not(CHAOS),
      age >= MIN_AGE,
      changes < MAX_CHANGES,
      new_light != light,
      light' = new_light,
      age' = 0,
      changes' = changes + 1,
      changed' = true,
      s' = s, obs' = obs, cfg' = cfg, spurious' = spurious, search_steps' = search_steps,
    }
  }

  action drift_light = {
    nondet new_light = oneOf(if (light.level > 0) near(light) else Set(light))
    all {
      DRIFT,
      not(CHAOS),
      light.level > 0,
      age >= MIN_AGE,
      changes < MAX_CHANGES,
      new_light != light,
      light' = new_light,
      age' = 0,
      changes' = changes + 1,
      changed' = true,
      s' = s, obs' = obs, cfg' = cfg, spurious' = spurious, search_steps' = search_steps,
    }
  }

  action step = any {
    tick,
    change_light,
    drift_light,
  }

  val duty_in_bounds = s.duty >= MIN_DUTY and s.duty <= MAX_DUTY
  val search_ends = search_steps <= grid_size(CFG)
  val sizes_bounded = s.powers.length() <= grid_size(CFG)
  val no_spurious_restart = CHAOS or not(spurious)
  val settled_near_peak =
    CHAOS or (age >= 60 and not(s.scanning) implies
      watts(light, s.duty) * 100 >= peak(light) * 85)
}

module scan_bench {
  import scan_sys(CHAOS = false, MIN_AGE = 100, MAX_CHANGES = 1000, DRIFT = false).* from "./scan_and_track"
}

module scan_fast {
  import scan_sys(CHAOS = false, MIN_AGE = 3, MAX_CHANGES = 1000, DRIFT = false).* from "./scan_and_track"
}

module scan_chaos {
  import scan_sys(CHAOS = true, MIN_AGE = 3, MAX_CHANGES = 1000, DRIFT = false).* from "./scan_and_track"
}

// One light change while the first search runs.
module scan_mid {
  import scan_sys(CHAOS = false, MIN_AGE = 6, MAX_CHANGES = 1, DRIFT = false).* from "./scan_and_track"
}

// Small steps of light and shade, then the light holds.
module scan_drift {
  import scan_sys(CHAOS = false, MIN_AGE = 2, MAX_CHANGES = 40, DRIFT = true).* from "./scan_and_track"
}
