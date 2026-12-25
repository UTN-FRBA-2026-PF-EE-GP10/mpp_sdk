// Fixed-step Incremental Conductance.
// Mirrors mpp_sdk/algorithms/incremental_conductance.py.
module incond {
  import env.* from "./env"

  type Cfg = { step: int, min_duty: int, max_duty: int }
  type State = { duty: int, has_last: bool, last_v: int, last_i: int }

  pure def start(cfg: Cfg, duty: int): State =
    { duty: clampi(duty, cfg.min_duty, cfg.max_duty), has_last: false, last_v: 0, last_i: 0 }

  pure def step(s: State, cfg: Cfg, v: int, i: int): State = {
    val dv = v - s.last_v
    val di = i - s.last_i
    val cond = (di * v + i * dv) * dv
    val direction =
      if (not(s.has_last)) 1
      else if (dv == 0) (if (di == 0) 0 else if (di > 0) -1 else 1)
      else if (cond > 0) -1
      else if (cond < 0) 1
      else 0
    { duty: clampi(s.duty + direction * cfg.step, cfg.min_duty, cfg.max_duty),
      has_last: true, last_v: v, last_i: i }
  }
}
