// Particle Swarm. Mirrors mpp_sdk/algorithms/particle_swarm.py.
// The velocity update is random float maths, so it is not modelled: the next
// particle positions are an input.
module particle_swarm {
  import env.* from "./env"
  import restart.* from "./restart"
  import po as PO from "./po"

  type Cfg = { n: int, max_iter: int, min_duty: int, max_duty: int, track_step: int,
               th: int, samples: int, rescan: int }
  // pbest_f and gbest_f are -1 before the first reading. pending is -1 for none.
  type State = { duty: int, x: List[int], pbest_x: List[int], pbest_f: List[int],
                 gbest_x: int, gbest_f: int, optimizing: bool, idx: int, pending: int,
                 iteration: int, steps: int, det: Det, tracker: PO::State }

  pure def track_cfg(c: Cfg): PO::Cfg =
    { step: c.track_step, min_duty: c.min_duty, max_duty: c.max_duty }

  pure def spread(c: Cfg): List[int] =
    range(0, c.n).foldl([], (l, k) =>
      l.append(c.min_duty + (c.max_duty - c.min_duty) * (2 * k + 1) / (2 * c.n)))

  pure def seed(c: Cfg, duty: int): State = {
    val x = spread(c)
    val none = range(0, c.n).foldl([], (l, _) => l.append(-1))
    { duty: duty, x: x, pbest_x: x, pbest_f: none, gbest_x: x[0], gbest_f: -1,
      optimizing: true, idx: 0, pending: -1, iteration: 0, steps: 0, det: DET0,
      tracker: PO::start(track_cfg(c), c.min_duty) }
  }

  pure def start(c: Cfg): State = seed(c, spread(c)[0])

  pure def record(s: State, p: int): State = {
    val k = s.pending
    val s1 = if (p > s.pbest_f[k])
      { ...s, pbest_f: s.pbest_f.replaceAt(k, p), pbest_x: s.pbest_x.replaceAt(k, s.x[k]) }
      else s
    if (p > s1.gbest_f) { ...s1, gbest_f: p, gbest_x: s1.x[k] } else s1
  }

  pure def command(s: State, k: int): State =
    { ...s, duty: s.x[k], pending: k, idx: k + 1 }

  pure def advance(s: State, c: Cfg, v: int, i: int, moved: List[int]): State = {
    val steps = if (s.optimizing) s.steps else s.steps + 1
    val fire = if (s.optimizing) { det: s.det, fired: false }
               else due(s.det, c.th, c.samples, c.rescan, steps, v * i)
    val s1 = if (fire.fired) seed(c, s.duty) else { ...s, det: fire.det, steps: steps }
    if (s1.optimizing) {
      val s2 = if (s1.pending >= 0) record(s1, v * i) else s1
      if (s2.idx < c.n) command(s2, s2.idx)
      else if (s2.iteration + 1 >= c.max_iter)
        { ...s2, iteration: s2.iteration + 1, optimizing: false, duty: s2.gbest_x,
          tracker: PO::start(track_cfg(c), s2.gbest_x) }
      else command({ ...s2, iteration: s2.iteration + 1, x: moved }, 0)
    } else {
      val t = PO::step(s1.tracker, track_cfg(c), v, i)
      { ...s1, tracker: t, duty: t.duty }
    }
  }
}

module pso_sys {
  import env.* from "./env"
  import particle_swarm.* from "./particle_swarm"

  const CHAOS: bool
  const MIN_AGE: int
  const MAX_CHANGES: int
  // True: the light also changes in small steps.
  const DRIFT: bool

  // Bench settings in counts.
  pure val CFG = { n: 3, max_iter: 6, min_duty: MIN_DUTY, max_duty: MAX_DUTY,
                   track_step: 524, th: 300, samples: 3, rescan: 0 }
  pure val POSITIONS = Set(MIN_DUTY, 15000, 24000, 32768, 41000, 50000, MAX_DUTY)

  var light: Light
  var age: int
  var changes: int
  var s: State
  var obs: Reading
  var cfg: Cfg
  var changed: bool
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
    nondet m0 = oneOf(POSITIONS)
    nondet m1 = oneOf(POSITIONS)
    nondet m2 = oneOf(POSITIONS)
    val r = if (CHAOS) { v: cv, i: ci } else read(light, s.duty)
    val s2 = advance(s, CFG, r.v, r.i, [m0, m1, m2])
    val began = s2.optimizing and not(s.optimizing)
    all {
      s' = s2,
      obs' = r,
      search_steps' = if (not(s2.optimizing) or began) 0 else search_steps + 1,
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

  pure def in_range(d: int): bool = d >= MIN_DUTY and d <= MAX_DUTY

  val duty_in_bounds = in_range(s.duty) and s.x.indices().forall(k => in_range(s.x[k]))
  val search_ends = search_steps <= CFG.n * CFG.max_iter
  val sizes_bounded = s.x.length() == CFG.n and s.pbest_f.length() == CFG.n
  val no_spurious_restart = CHAOS or not(spurious)
  val best_is_kept = s.pbest_f.indices().forall(k => s.gbest_f >= s.pbest_f[k])
  val settled_near_peak =
    CHAOS or (age >= 60 and not(s.optimizing) implies
      watts(light, s.duty) * 100 >= peak(light) * 85)
}

module pso_bench {
  import pso_sys(CHAOS = false, MIN_AGE = 100, MAX_CHANGES = 1000, DRIFT = false).* from "./particle_swarm"
}

module pso_fast {
  import pso_sys(CHAOS = false, MIN_AGE = 3, MAX_CHANGES = 1000, DRIFT = false).* from "./particle_swarm"
}

module pso_chaos {
  import pso_sys(CHAOS = true, MIN_AGE = 3, MAX_CHANGES = 1000, DRIFT = false).* from "./particle_swarm"
}

// One light change while the first search runs.
module pso_mid {
  import pso_sys(CHAOS = false, MIN_AGE = 6, MAX_CHANGES = 1, DRIFT = false).* from "./particle_swarm"
}

// Small steps of light and shade, then the light holds.
module pso_drift {
  import pso_sys(CHAOS = false, MIN_AGE = 2, MAX_CHANGES = 40, DRIFT = true).* from "./particle_swarm"
}
