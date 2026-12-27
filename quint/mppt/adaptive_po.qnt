// Adaptive-step Perturb and Observe.
// Mirrors mpp_sdk/algorithms/adaptive_perturb_observe.py.
// The step size is real-valued in Python. Here it is truncated to whole counts.
module adaptive_po {
  import env.* from "./env"

  // gain_milli is 1000 * gain.
  type APCfg = { min_step: int, max_step: int, gain_milli: int, min_duty: int, max_duty: int }
  type APState = { duty: int, has_last: bool, last_v: int, last_p: int, last_step: int }

  pure def ap_start(cfg: APCfg, duty: int): APState =
    { duty: clampi(duty, cfg.min_duty, cfg.max_duty), has_last: false, last_v: 0, last_p: 0,
      last_step: cfg.min_step }

  // gain * |dP/dD| / P, with D as a fraction: the counts appear squared.
  pure def ap_step_size(s: APState, cfg: APCfg, p: int): int = {
    val dp = absi(p - s.last_p)
    if (dp == 0) cfg.min_step
    else if (p == 0) cfg.max_step
    else clampi(cfg.gain_milli * dp * 65536 * 65536 / (1000 * s.last_step * p),
                cfg.min_step, cfg.max_step)
  }

  pure def ap_step(s: APState, cfg: APCfg, v: int, i: int): APState = {
    val p = v * i
    val direction =
      if (not(s.has_last)) 1
      else if (p == s.last_p) 0
      else if ((p - s.last_p) * (v - s.last_v) > 0) -1
      else 1
    val size_now = if (s.has_last) ap_step_size(s, cfg, p) else cfg.min_step
    { duty: clampi(s.duty + direction * size_now, cfg.min_duty, cfg.max_duty),
      has_last: true, last_v: v, last_p: p, last_step: size_now }
  }
}
