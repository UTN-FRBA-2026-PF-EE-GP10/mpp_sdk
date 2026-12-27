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
    List(0, 150, 270, 280, 285, 350, 480, 500, 505),  // 2: two peaks, best at high V
    // A shade that moves: 25 %, 50 % and 75 % of the way from panel 1 to panel 2.
    List(0, 112, 180, 193, 198, 312, 480, 500, 505),  // 3
    List(0, 125, 210, 222, 227, 325, 480, 500, 505),  // 4
    List(0, 137, 240, 251, 256, 337, 480, 500, 505)   // 5
  )

  // level is the current in percent. 0 is dark, -1 is dark with sensor offset.
  type Light = { shape: int, level: int }
  type Reading = { v: int, i: int }

  pure val LIGHTS = tuples(Set(0, 1, 2), Set(100, 60, 40, 20, 10))
    .map(t => { shape: t._1, level: t._2 })

  // The panels in the order that a moving shade goes through them.
  pure val SHADE_PATH = List(1, 3, 4, 5, 2)

  pure def clampi(x: int, lo: int, hi: int): int =
    if (x < lo) lo else if (x > hi) hi else x

  pure def absi(x: int): int = if (x < 0) -x else x

  // Lights one small step away: a cloud or dawn (5 points of level), or the
  // shade one place further along. A dark panel has no neighbour.
  pure def near(light: Light): Set[Light] = {
    val brighter = { ...light, level: if (light.level >= 95) 100 else light.level + 5 }
    val dimmer = { ...light, level: if (light.level <= 10) 5 else light.level - 5 }
    val moved = SHADE_PATH.indices()
      .filter(k => SHADE_PATH[k] == light.shape)
      .map(k => Set(k - 1, k + 1).filter(j => SHADE_PATH.indices().contains(j))
        .map(j => { ...light, shape: SHADE_PATH[j] }))
      .flatten()
    Set(brighter, dimmer).union(moved).filter(l => l != light)
  }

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

  // Left fold over 0..n-1. `quint verify` needs constant range bounds, so the range is
  // fixed and the guard skips the rest. No list in the models is longer than this.
  pure val MAX_ITEMS = 24
  pure def upto(n: int, init: a, f: (a, int) => a): a =
    range(0, MAX_ITEMS).foldl(init, (acc, k) => if (k < n) f(acc, k) else acc)
}
