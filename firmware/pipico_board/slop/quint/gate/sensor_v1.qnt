// `sensors_task` and `ina229.rs` before the audit. The blocking SPI driver
// cannot fail, so every read is published.
module sensor {
  type Mode = Silent | Publishing
  type State = { mode: Mode }
  type Input = { now_ms: int, shunt_cal: int }
  type Output = { publish: bool, reinit: bool }

  pure val init: State = { mode: Silent }

  pure def step(s: State, i: Input): { state: State, out: Output } =
    { state: { mode: Publishing }, out: { publish: true, reinit: false } }
}
