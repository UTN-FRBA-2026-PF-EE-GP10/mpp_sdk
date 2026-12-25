// Gate loop, INA229 task and sensor, v2. One tick is 10 ms.
module system {
  import gate as G from "./gate_v2"
  import sensor as S from "./sensor_v2"
  import board as B from "./board"

  pure val TICK_MS = 10
  // The gate may run this long without a real reading: the stale limit and a tick.
  pure val BLIND_LIMIT_MS = 60

  var now_ms: int
  var gate: G::State
  var sensor: S::State
  var board: B::State
  var out: G::Output
  var reinit: bool
  // Last time the chip gave a real reading, and whether it ever did.
  var good_ms: int
  var ever_good: bool
  var was_off: bool
  var holds_panel: bool
  var tripped: bool
  var supply_mode: bool

  pure val OFF: G::Output = { drive: false, supply: false, supply_duty: 0 }
  pure val NO_FAULT = { reinit: false, dies: false, resets: false, returns: false }

  action init = all {
    now_ms' = 0, gate' = G::init, sensor' = S::init, board' = B::init, out' = OFF,
    reinit' = false, good_ms' = 0, ever_good' = false, was_off' = true,
    holds_panel' = false, tripped' = false, supply_mode' = false,
  }

  action tick = {
    val t = now_ms + TICK_MS
    val b = B::step(board, NO_FAULT.with("reinit", reinit))
    val s = S::step(sensor, { now_ms: t, shunt_cal: b.out.shunt_cal })
    val g = G::step(gate, { now_ms: t, sample: s.out.publish, holds_panel: holds_panel,
                            tripped: tripped, supply_mode: supply_mode })
    val real = b.state.chip == B::Healthy
    all {
      now_ms' = t, board' = b.state, sensor' = s.state, reinit' = s.out.reinit,
      gate' = g.state, out' = g.out, was_off' = not(out.drive),
      good_ms' = if (real) t else good_ms, ever_good' = (ever_good or real),
      holds_panel' = holds_panel, tripped' = tripped, supply_mode' = supply_mode,
    }
  }

  action keep_time = all {
    now_ms' = now_ms, gate' = gate, sensor' = sensor, out' = out, reinit' = reinit,
    good_ms' = good_ms, ever_good' = ever_good, was_off' = was_off,
  }

  action fault(i) = all {
    board' = B::step(board, i).state, keep_time,
    holds_panel' = holds_panel, tripped' = tripped, supply_mode' = supply_mode,
  }

  action chip_dies = fault(NO_FAULT.with("dies", true))
  action chip_resets = fault(NO_FAULT.with("resets", true))
  action chip_returns = fault(NO_FAULT.with("returns", true))

  action toggle_panel = all {
    holds_panel' = not(holds_panel), tripped' = tripped, supply_mode' = supply_mode,
    board' = board, keep_time,
  }
  action toggle_trip = all {
    tripped' = not(tripped), holds_panel' = holds_panel, supply_mode' = supply_mode,
    board' = board, keep_time,
  }
  action toggle_supply = all {
    supply_mode' = not(supply_mode), holds_panel' = holds_panel, tripped' = tripped,
    board' = board, keep_time,
  }

  action step = any {
    tick, tick, tick, tick, tick, tick, tick, tick,
    chip_dies, chip_resets, chip_returns, toggle_panel, toggle_trip, toggle_supply,
  }

  // No gate drive on readings the chip stopped giving.
  val inv_blind = out.drive and ever_good implies now_ms - good_ms <= BLIND_LIMIT_MS
  // No gate drive before the first real reading.
  val inv_boot = out.drive implies ever_good
  // After a hold, the supply loop starts from nothing.
  val inv_restart = out.supply and was_off implies out.supply_duty <= 1
  val safe = and { inv_blind, inv_boot, inv_restart }
}
