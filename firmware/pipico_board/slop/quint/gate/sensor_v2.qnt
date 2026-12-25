// After the audit: a read counts only if SHUNT_CAL reads back what init wrote.
module sensor {
  type Mode = Silent | Publishing
  type State = { mode: Mode }
  type Input = { now_ms: int, shunt_cal: int }
  type Output = { publish: bool, reinit: bool }

  pure val SHUNT_CAL = 250

  pure val init: State = { mode: Silent }

  pure def step(s: State, i: Input): { state: State, out: Output } = {
    val ok = i.shunt_cal == SHUNT_CAL
    { state: { mode: if (ok) Publishing else Silent },
      out: { publish: ok, reinit: not(ok) } }
  }
}
