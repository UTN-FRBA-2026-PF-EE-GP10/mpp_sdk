// `safety_checks::InaWatch` and `safety_checks::gate` after the audit.
module gate {
  type Mode = Hold | Host | Supply
  type State = { mode: Mode, sampled_ms: int, has_sample: bool, supply_duty: int }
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

  pure val init: State = { mode: Hold, sampled_ms: 0, has_sample: false, supply_duty: 0 }

  pure def step(s: State, i: Input): { state: State, out: Output } = {
    val sampled = if (i.sample) i.now_ms else s.sampled_ms
    val has = s.has_sample or i.sample
    val stale = not(has) or i.now_ms - sampled >= STALE_MS
    val mode =
      if (i.holds_panel or i.tripped or stale) Hold
      else if (i.supply_mode) Supply
      else Host
    // Every hold restarts the supply loop.
    val wound = if (mode == Hold) 0 else s.supply_duty
    val duty =
      if (mode != Supply) wound
      else if (wound < 5) wound + 1
      else wound
    { state: { mode: mode, sampled_ms: sampled, has_sample: has, supply_duty: duty },
      out: { drive: mode != Hold, supply: mode == Supply, supply_duty: duty } }
  }
}
