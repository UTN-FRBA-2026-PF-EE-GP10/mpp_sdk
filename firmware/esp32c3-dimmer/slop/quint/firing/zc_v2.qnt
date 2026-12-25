// The firing shot with the fix: stop the timer at each accepted crossing, and
// do not fire in a half-cycle whose length differs from the one before.
// Locked on the mains, commanded 153 degrees or later (the delay is then half - 1500 us).
module zc {
  type Mode = Idle | Armed

  type State = {
    mode: Mode,
    last_zero_us: int,
    half_us: int,
    due_us: int,
    // The crossing that the pending shot belongs to.
    target_zero_us: int,
  }

  type Input = {
    // The generator fixes this name. Here one unit is 1 us, not 1 ms.
    now_ms: int,
    // A plausible zero-cross pulse, true or stray.
    pulse: bool,
    // The one-shot timer expired.
    shot: bool,
  }

  type Output = { gate: bool }

  pure val HALF_MIN = 8000
  pure val HALF_MAX = 12500
  pure val STRAY_TAIL = 2500
  pure val MIN_TAIL = 1500
  pure val LATE_LIMIT = 1000
  pure val HALF_STEP = 1000

  pure val init: State = {
    mode: Idle, last_zero_us: 0, half_us: 10000, due_us: 0, target_zero_us: 0,
  }

  pure def armed(s: State): bool =
    match s.mode {
      | Idle => false
      | Armed => true
    }

  pure def on_pulse(s: State, now: int): State = {
    val gap = now - s.last_zero_us
    if (gap < HALF_MIN) {
      if (gap < STRAY_TAIL) { ...s, mode: Idle } else s
    } else {
      val c = { ...s, mode: Idle, last_zero_us: now, half_us: gap }
      val steady = gap - s.half_us <= HALF_STEP and s.half_us - gap <= HALF_STEP
      if (gap > HALF_MAX or not(steady)) c
      else { ...c, mode: Armed, due_us: now + gap - MIN_TAIL, target_zero_us: now }
    }
  }

  pure def step(s: State, i: Input): { state: State, out: Output } = {
    val a = if (i.pulse) on_pulse(s, i.now_ms) else s
    val gate = i.shot and armed(a) and a.target_zero_us == a.last_zero_us
      and i.now_ms - a.last_zero_us <= a.half_us - LATE_LIMIT
    val b = if (i.shot) { ...a, mode: Idle } else a
    { state: b, out: { gate: gate } }
  }
}
