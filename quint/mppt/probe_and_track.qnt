// Probe and Track. Mirrors mpp_sdk/algorithms/probe_and_track.py.
module probe_and_track {
  import env.* from "./env"
  import restart.* from "./restart"
  import po.* from "./po"

  type Cfg = { min_duty: int, max_duty: int, probes: List[int], track_step: int,
               th: int, samples: int, rescan: int }
  type State = { duty: int, searching: bool, sent: int, wait: int, best_duty: int,
                 best_power: int, tracker: POState, det: Det, steps: int }

  // A duty jump above 0.1 gets one more period before the reading.
  pure def big_jump(a: int, b: int): bool = absi(a - b) * 10 > 65536

  pure def track_cfg(c: Cfg): POCfg =
    { step: c.track_step, min_duty: c.min_duty, max_duty: c.max_duty }

  pure def start(c: Cfg, duty: int): State =
    { duty: duty, searching: true, sent: 0, wait: 0, best_duty: c.probes[0], best_power: -1,
      tracker: po_start(track_cfg(c), c.min_duty), det: DET0, steps: 0 }

  pure def jump(s: State, duty: int): State =
    { ...s, wait: if (big_jump(duty, s.duty)) 1 else 0, duty: duty }

  // The next probe, or the hand off to P&O after the last one.
  pure def probe(s: State, c: Cfg): State =
    if (s.sent < c.probes.length()) jump({ ...s, sent: s.sent + 1 }, c.probes[s.sent])
    else jump({ ...s, searching: false, tracker: po_start(track_cfg(c), s.best_duty), steps: 0 },
              s.best_duty)

  pure def advance(s: State, c: Cfg, v: int, i: int): State =
    if (s.wait > 0) { ...s, wait: s.wait - 1 }
    else if (s.searching) {
      val kept = if (s.sent > 0 and v * i > s.best_power)
                   { ...s, best_power: v * i, best_duty: s.duty }
                 else s
      probe(kept, c)
    } else {
      val steps = s.steps + 1
      val fire = due(s.det, c.th, c.samples, c.rescan, steps, v * i)
      if (fire.fired)
        probe({ ...s, searching: true, sent: 0, best_duty: c.probes[0], best_power: -1,
               det: DET0, steps: steps }, c)
      else {
        val t = po_step(s.tracker, track_cfg(c), v, i)
        { ...s, det: fire.det, steps: steps, tracker: t, duty: t.duty }
      }
    }
}

module probe_sys {
  import env.* from "./env"
  import probe_and_track.* from "./probe_and_track"

  const CHAOS: bool
  // Ticks a light stays before it can change.
  const MIN_AGE: int
  const MAX_CHANGES: int
  // True: the light also changes in small steps.
  const DRIFT: bool

  // Bench settings in counts: duties 0.15, 0.35 and 0.55.
  pure val CFG = { min_duty: MIN_DUTY, max_duty: MAX_DUTY, probes: List(9830, 22938, 36045),
                   track_step: 452, th: 300, samples: 2, rescan: 0 }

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
      s' = start(CFG, 32768),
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
    val began = s2.searching and not(s.searching)
    all {
      s' = s2,
      obs' = r,
      search_steps' = if (not(s2.searching) or began) 0 else search_steps + 1,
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
  // Each probe takes two ticks at most.
  val search_ends = search_steps <= 2 * CFG.probes.length()
  val sizes_bounded = s.sent <= CFG.probes.length() and s.wait <= 1
  val no_spurious_restart = CHAOS or not(spurious)
  val settled_near_peak =
    CHAOS or (age >= 60 and not(s.searching) implies
      watts(light, s.duty) * 100 >= peak(light) * 85)
}

module probe_bench {
  import probe_sys(CHAOS = false, MIN_AGE = 100, MAX_CHANGES = 1000, DRIFT = false).* from "./probe_and_track"
}

module probe_fast {
  import probe_sys(CHAOS = false, MIN_AGE = 3, MAX_CHANGES = 1000, DRIFT = false).* from "./probe_and_track"
}

module probe_chaos {
  import probe_sys(CHAOS = true, MIN_AGE = 3, MAX_CHANGES = 1000, DRIFT = false).* from "./probe_and_track"
}

// One light change while the first search runs.
module probe_mid {
  import probe_sys(CHAOS = false, MIN_AGE = 3, MAX_CHANGES = 1, DRIFT = false).* from "./probe_and_track"
}

// Small steps of light and shade, then the light holds.
module probe_drift {
  import probe_sys(CHAOS = false, MIN_AGE = 2, MAX_CHANGES = 40, DRIFT = true).* from "./probe_and_track"
}
