// The lamp: lit while the gate is driven.
module lamp {
  type State = { lit: bool }
  type Input = { lamp_on: bool }
  type Output = { lit: bool }

  pure val init: State = { lit: false }

  pure def step(s: State, i: Input): { state: State, out: Output } =
    { state: { lit: i.lamp_on }, out: { lit: i.lamp_on } }
}
