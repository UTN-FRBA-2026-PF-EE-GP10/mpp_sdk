// The three local trackers in closed loop with the abstract panel.
// All three run side by side under the same light, each on its own panel copy.
module local_sys {
  import env.* from "./env"
  import po as PO from "./po"
  import incond as IC from "./incond"
  import adaptive_po as AP from "./adaptive_po"

  // CHAOS: readings are arbitrary small numbers, not a panel. This reaches the
  // equal-power and equal-voltage branches that a panel table rarely gives.
  const CHAOS: bool
  const STEP: int
  // True: the light also changes in small steps.
  const DRIFT: bool

  // Bench BENCH_TUNING values, in counts.
  pure val AP_CFG = { min_step: 354, max_step: 3080, gain_milli: 2,
                      min_duty: MIN_DUTY, max_duty: MAX_DUTY }
  val po_cfg = { step: STEP, min_duty: MIN_DUTY, max_duty: MAX_DUTY }

  var light: Light
  var age: int
  var po: PO::State
  var ic: IC::State
  var ap: AP::State
  // Steps in a row in which the duty did not move.
  var held: { po: int, ic: int, ap: int }
  var obs: { po: { v: int, i: int, duty: int }, ic: { v: int, i: int, duty: int },
             ap: { v: int, i: int, duty: int, last_step: int } }
  var params: { step: int, min_step: int, max_step: int, gain_milli: int,
                min_duty: int, max_duty: int, initial_duty: int }

  action init = {
    nondet start_light = oneOf(LIGHTS)
    nondet d0 = oneOf(Set(MIN_DUTY, 16384, 32768, 49152, MAX_DUTY))
    all {
      light' = start_light,
      age' = 0,
      po' = PO::start(po_cfg, d0),
      ic' = IC::start(po_cfg, d0),
      ap' = AP::start(AP_CFG, d0),
      held' = { po: 0, ic: 0, ap: 0 },
      obs' = { po: { v: 0, i: 0, duty: d0 }, ic: { v: 0, i: 0, duty: d0 },
               ap: { v: 0, i: 0, duty: d0, last_step: AP_CFG.min_step } },
      params' = { step: STEP, min_step: AP_CFG.min_step, max_step: AP_CFG.max_step,
                  gain_milli: AP_CFG.gain_milli, min_duty: MIN_DUTY, max_duty: MAX_DUTY,
                  initial_duty: d0 },
    }
  }

  action tick = {
    nondet cv = oneOf(Set(0, 100, 101, 200))
    nondet ci = oneOf(Set(0, 100, 101, 200))
    val rp = if (CHAOS) { v: cv, i: ci } else read(light, po.duty)
    val ri = if (CHAOS) { v: cv, i: ci } else read(light, ic.duty)
    val ra = if (CHAOS) { v: cv, i: ci } else read(light, ap.duty)
    val po2 = PO::step(po, po_cfg, rp.v, rp.i)
    val ic2 = IC::step(ic, po_cfg, ri.v, ri.i)
    val ap2 = AP::step(ap, AP_CFG, ra.v, ra.i)
    all {
      po' = po2,
      ic' = ic2,
      ap' = ap2,
      held' = { po: if (po2.duty == po.duty) held.po + 1 else 0,
                ic: if (ic2.duty == ic.duty) held.ic + 1 else 0,
                ap: if (ap2.duty == ap.duty) held.ap + 1 else 0 },
      obs' = { po: { v: rp.v, i: rp.i, duty: po2.duty },
               ic: { v: ri.v, i: ri.i, duty: ic2.duty },
               ap: { v: ra.v, i: ra.i, duty: ap2.duty, last_step: ap2.last_step } },
      age' = age + 1,
      light' = light,
      params' = params,
    }
  }

  action change_light = {
    nondet new_light = oneOf(LIGHTS.union(Set({ shape: 0, level: 0 })))
    all {
      age >= 3,
      not(CHAOS),
      light' = new_light,
      age' = 0,
      po' = po, ic' = ic, ap' = ap, held' = held, obs' = obs, params' = params,
    }
  }

  action drift_light = {
    nondet new_light = oneOf(if (light.level > 0) near(light) else Set(light))
    all {
      DRIFT,
      light.level > 0,
      light' = new_light,
      age' = 0,
      po' = po, ic' = ic, ap' = ap, held' = held, obs' = obs, params' = params,
    }
  }

  action step = any {
    tick,
    change_light,
    drift_light,
  }

  pure def in_range(d: int): bool = d >= MIN_DUTY and d <= MAX_DUTY

  val duty_in_bounds = in_range(po.duty) and in_range(ic.duty) and in_range(ap.duty)

  val adaptive_step_in_bounds =
    ap.last_step >= AP_CFG.min_step and ap.last_step <= AP_CFG.max_step

  // Expected to FAIL: after equal readings the duty never moves again, even far
  // from the peak. Noise on a real sensor breaks this dead stop.
  pure def stuck(h: int, d: int, l: Light): bool =
    h >= 5 and (d == MIN_DUTY or d == MAX_DUTY) and watts(l, d) * 2 < peak(l)

  val not_frozen_at_limit =
    CHAOS or not(age >= 5 and
      (stuck(held.po, po.duty, light) or stuck(held.ic, ic.duty, light)
        or stuck(held.ap, ap.duty, light)))
}

module local_panel {
  import local_sys(CHAOS = false, STEP = 786, DRIFT = false).* from "./local_sys"
}

// A large step, so that both duty limits are hit often.
module local_wide {
  import local_sys(CHAOS = false, STEP = 6624, DRIFT = false).* from "./local_sys"
}

module local_chaos {
  import local_sys(CHAOS = true, STEP = 786, DRIFT = false).* from "./local_sys"
}

module local_drift {
  import local_sys(CHAOS = false, STEP = 786, DRIFT = true).* from "./local_sys"
}
