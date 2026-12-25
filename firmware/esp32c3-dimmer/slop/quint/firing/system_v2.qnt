// Mains, zero-cross detector with stray pulses, and the firing timer.
// Events run in time order. Time is in us, despite the name `now_ms`.
module system {
  import zc as Z from "./zc_v2"
  import mains as M from "./mains"

  var now_ms: int
  var zc: Z::State
  var plant: M::State
  // A gate pulse came less than 1400 us after a true crossing: full power.
  var early: bool

  action init = all { now_ms' = 0, zc' = Z::init, plant' = M::init, early' = false }

  pure def due_by(s: Z::State, t: int): bool = Z::armed(s) and s.due_us <= t

  action event(t: int, pulse: bool, shot: bool, crossed: bool): bool = {
    val r = Z::step(zc, { now_ms: t, pulse: pulse, shot: shot })
    val p = M::step(plant, { crossed: crossed })
    all {
      now_ms' = t,
      zc' = r.state,
      plant' = p.state,
      early' = (early or (r.out.gate and t - p.out.last_us < 1400)),
    }
  }

  action crossing = all {
    not(due_by(zc, plant.next_us)),
    event(plant.next_us, true, false, true),
  }

  action stray = {
    nondet at = Set(8200, 8600, 9200, 9600).oneOf()
    val t = plant.last_us + at
    all { t > now_ms, t < plant.next_us, not(due_by(zc, t)), event(t, true, false, false) }
  }

  action shot = all {
    due_by(zc, plant.next_us),
    event(zc.due_us, false, true, false),
  }

  action step = any { crossing, stray, shot }

  val safe = not(early)
}
