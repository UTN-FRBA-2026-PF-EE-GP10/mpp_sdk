// The INA229. It can stop answering, or reset and lose its setup.
module board {
  type Chip = Healthy | Dead | WasReset
  type State = { chip: Chip }
  type Input = { reinit: bool, dies: bool, resets: bool, returns: bool }
  type Output = { shunt_cal: int }

  pure val init: State = { chip: Healthy }

  pure def step(s: State, i: Input): { state: State, out: Output } = {
    val chip =
      if (i.dies) Dead
      else if (i.resets) WasReset
      else if (i.returns and s.chip == Dead) WasReset
      else if (i.reinit and s.chip == WasReset) Healthy
      else s.chip
    val cal = match chip {
      | Healthy => 250
      | Dead => 0
      | WasReset => 4096
    }
    { state: { chip: chip }, out: { shunt_cal: cal } }
  }
}
