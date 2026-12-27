// Fixed-step Perturb and Observe.
// Mirrors mpp_sdk/algorithms/perturb_observe.py and firmware/mppt-po.
module po {
  import env.* from "./env"

  type POCfg = { step: int, min_duty: int, max_duty: int }
  type POState = { duty: int, has_last: bool, last_v: int, last_p: int }

  pure def po_start(cfg: POCfg, duty: int): POState =
    { duty: clampi(duty, cfg.min_duty, cfg.max_duty), has_last: false, last_v: 0, last_p: 0 }

  pure def po_step(s: POState, cfg: POCfg, v: int, i: int): POState = {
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
