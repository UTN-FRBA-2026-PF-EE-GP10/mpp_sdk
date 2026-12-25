// Host, dimmer and lamp. The host sends ON, OFF, or goes quiet; time moves in big steps.
module system {
  import limiter as L from "./limiter_v2"
  import lamp as P from "./lamp"

  var now_ms: int
  var limiter: L::State
  var plant: P::State
  // An ON was refused and no OFF came since.
  var stale_on: bool

  action init = all { now_ms' = 0, limiter' = L::init, plant' = P::init, stale_on' = false }

  action event(dt: int, on_msg: bool, off_msg: bool, silent: bool): bool = {
    val t = now_ms + dt
    val r = L::step(limiter, { now_ms: t, on_msg: on_msg, off_msg: off_msg, silent: silent })
    all {
      now_ms' = t,
      limiter' = r.state,
      plant' = P::step(plant, { lamp_on: r.out.lamp_on }).state,
      stale_on' = if (off_msg) false else if (on_msg and r.state.tripped) true else stale_on,
    }
  }

  action host_on = event(500, true, false, false)
  action host_off = event(500, false, true, false)
  action deadman = event(2500, false, false, true)
  action tick_long = event(60000, false, false, false)
  action tick_cool = event(30000, false, false, false)

  action step = any { host_on, host_off, deadman, tick_long, tick_cool }

  // After a refused ON, the lamp may not light until the host has sent OFF again.
  val safe = not(plant.lit and stale_on)
}
