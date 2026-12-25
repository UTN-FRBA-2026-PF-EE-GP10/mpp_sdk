// The exposure limiter with the fix: a refused ON forgets the earlier OFF.
module limiter {
  type Mode = Dark | Lit

  type State = {
    mode: Mode,
    tripped: bool,
    // An explicit OFF arrived since the trip.
    off_seen: bool,
    heat_ms: int,
    last_ms: int,
  }

  type Input = {
    now_ms: int,
    // SetAlpha with a lit angle.
    on_msg: bool,
    // SetAlpha(18000), the explicit OFF.
    off_msg: bool,
    // The deadman: no command for 2 s.
    silent: bool,
  }

  type Output = { lamp_on: bool }

  pure val MAX_MS = 120000
  pure val COOL_RATE = 4

  pure val init: State = { mode: Dark, tripped: false, off_seen: false, heat_ms: 0, last_ms: 0 }

  pure def try_clear(s: State): State =
    if (s.tripped and s.off_seen and s.heat_ms <= 0) { ...s, tripped: false, off_seen: false } else s

  // Exposure::tick
  pure def tick(s: State, now_ms: int): State = {
    val dt = now_ms - s.last_ms
    val lit = match s.mode {
      | Dark => false
      | Lit => true
    }
    if (lit) {
      val heat = if (s.heat_ms + dt > MAX_MS) MAX_MS else s.heat_ms + dt
      if (heat >= MAX_MS) { ...s, last_ms: now_ms, heat_ms: heat, tripped: true, off_seen: false }
      else { ...s, last_ms: now_ms, heat_ms: heat }
    } else {
      val heat = if (s.heat_ms < dt * COOL_RATE) 0 else s.heat_ms - dt * COOL_RATE
      try_clear({ ...s, last_ms: now_ms, heat_ms: heat })
    }
  }

  pure def step(s: State, i: Input): { state: State, out: Output } = {
    val t = tick(s, i.now_ms)
    // Exposure::on_command: an ON is refused while tripped, and the host must send
    // OFF again before the latch can clear.
    val a = if (i.on_msg) {
      if (t.tripped) { ...t, mode: Dark, off_seen: false } else { ...t, mode: Lit }
    } else t
    // Exposure::off_command
    val b = if (i.off_msg) {
      val off = { ...a, mode: Dark }
      if (off.tripped) try_clear({ ...off, off_seen: true }) else off
    } else a
    val c = if (i.silent) { ...b, mode: Dark } else b
    // Main loop: a trip switches the lamp off.
    val d = if (c.tripped) { ...c, mode: Dark } else c
    val on = match d.mode {
      | Dark => false
      | Lit => true
    }
    { state: d, out: { lamp_on: on } }
  }
}
