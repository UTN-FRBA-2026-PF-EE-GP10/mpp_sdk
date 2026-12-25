// Shared environment: integer units and an abstract panel.
// Duty is in u16 counts (65536 is 1.0), so every duty is exact in Python floats.
// V is in mV, I is in mA, power is mV * mA.
module env {
  // Duty limits, close to the bench 0.1 and 0.9. The span is 128 * 414 and
  // divides by 6, so scan points, particles and midpoints stay whole numbers.
  pure val MIN_DUTY = 6272
  pure val MAX_DUTY = 59264
  pure val KNOT = 6624

  // A panel string is a table over nine duty knots. Raising the duty lowers V,
  // and the current never falls when the duty rises.
  pure val VOLTS = List(39000, 36000, 34000, 30000, 24000, 17000, 15000, 9000, 3000)
  pure val AMPS = List(
    List(0, 80, 200, 400, 520, 560, 570, 575, 578),   // 0: one peak
    List(0, 100, 150, 165, 170, 300, 480, 500, 505),  // 1: two peaks, best at low V
    List(0, 150, 270, 280, 285, 350, 480, 500, 505)   // 2: two peaks, best at high V
  )

  // level is the current in percent. 0 is dark, -1 is dark with sensor offset.
  type Light = { shape: int, level: int }
  type Reading = { v: int, i: int }

  pure val LIGHTS = Set(
    { shape: 0, level: 100 }, { shape: 0, level: 40 },
    { shape: 1, level: 100 }, { shape: 1, level: 40 },
    { shape: 2, level: 100 }, { shape: 2, level: 40 }
  )

  pure def clampi(x: int, lo: int, hi: int): int =
    if (x < lo) lo else if (x > hi) hi else x

  pure def absi(x: int): int = if (x < 0) -x else x

  pure def maxi(a: int, b: int): int = if (a > b) a else b

  pure def interp(t: List[int], duty: int): int = {
    val x = clampi(duty, MIN_DUTY, MAX_DUTY) - MIN_DUTY
    val k = if (x / KNOT >= 7) 7 else x / KNOT
    val a = t.nth(k)
    a + (t.nth(k + 1) - a) * (x - k * KNOT) / KNOT
  }

  pure def read(light: Light, duty: int): Reading =
    if (light.level == 0) { v: 0, i: 0 }
    else if (light.level < 0) { v: 20, i: 1 }
    else { v: interp(VOLTS, duty), i: interp(AMPS.nth(light.shape), duty) * light.level / 100 }

  pure def watts(light: Light, duty: int): int = read(light, duty).v * read(light, duty).i

  // Best power over the knots.
  pure def peak(light: Light): int =
    VOLTS.indices().fold(0, (best, k) => maxi(best, watts(light, MIN_DUTY + k * KNOT)))
}
