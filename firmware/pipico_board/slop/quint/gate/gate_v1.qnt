// The gate loop of `main.rs` before the audit.
module gate {
  type Mode = Hold | Host | Supply
  type State = { mode: Mode, sampled_ms: int, supply_duty: int }
  type Input = {
    now_ms: int,
    // sensors_task published a new INA229 sample since the last tick.
    sample: bool,
    holds_panel: bool,
    tripped: bool,
    supply_mode: bool,
  }
  type Output = { drive: bool, supply: bool, supply_duty: int }

  pure val STALE_MS = 50

  // Starts with a fresh sample that nobody took.
  pure val init: State = { mode: Hold, sampled_ms: 0, supply_duty: 0 }

  pure def step(s: State, i: Input): { state: State, out: Output } = {
    val sampled = if (i.sample) i.now_ms else s.sampled_ms
    val stale = i.now_ms - sampled >= STALE_MS
    // Supply mode comes before the stale check.
    val mode =
      if (i.holds_panel or i.tripped) Hold
      else if (i.supply_mode) Supply
      else if (stale) Hold
      else Host
    // The supply loop winds up while it runs. Only a tracer hold restarts it.
    val wound = if (i.holds_panel) 0 else s.supply_duty
    val duty =
      if (mode != Supply) wound
      else if (wound < 5) wound + 1
      else wound
    { state: { mode: mode, sampled_ms: sampled, supply_duty: duty },
      out: { drive: mode != Hold, supply: mode == Supply, supply_duty: duty } }
  }
}
