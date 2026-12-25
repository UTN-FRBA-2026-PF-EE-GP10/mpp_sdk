// Fixed-step Perturb and Observe.
// Mirrors mpp_sdk/algorithms/perturb_observe.py and firmware/mppt-po.
module po {
  import env.* from "./env"

  type Cfg = { step: int, min_duty: int, max_duty: int }
  type State = { duty: int, has_last: bool, last_v: int, last_p: int }

  pure def start(cfg: Cfg, duty: int): State =
    { duty: clampi(duty, cfg.min_duty, cfg.max_duty), has_last: false, last_v: 0, last_p: 0 }

  pure def step(s: State, cfg: Cfg, v: int, i: int): State = {
    val p = v * i
    val direction =
      if (not(s.has_last)) 1
      else if (p == s.last_p) 0
      else if ((p - s.last_p) * (v - s.last_v) > 0) -1
      else 1
    { duty: clampi(s.duty + direction * cfg.step, cfg.min_duty, cfg.max_duty),
      has_last: true, last_v: v, last_p: p }
  }
}
