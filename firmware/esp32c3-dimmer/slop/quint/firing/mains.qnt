// The mains: a true crossing every 10 ms (50 Hz).
module mains {
  type State = { last_us: int, next_us: int }
  type Input = { crossed: bool }
  type Output = { last_us: int }

  pure val init: State = { last_us: 0, next_us: 10000 }

  pure def step(s: State, i: Input): { state: State, out: Output } = {
    val n = if (i.crossed) { last_us: s.next_us, next_us: s.next_us + 10000 } else s
    { state: n, out: { last_us: n.last_us } }
  }
}
