// Restart trigger of the global trackers.
// Mirrors mpp_sdk/algorithms/restart.py, with smoothing = 1.0.
module restart {
  import env.* from "./env"

  type Det = { has_ref: bool, pref: int, count: int, armed: bool }
  type Fire = { det: Det, fired: bool }

  pure val DET0 = { has_ref: false, pref: 0, count: 0, armed: false }

  // th is the threshold in permille.
  pure def update(d: Det, th: int, samples: int, p: int): Fire =
    if (not(d.has_ref)) { det: { ...d, has_ref: true, pref: p }, fired: false }
    else {
      val inside = absi(p - d.pref) * 1000 <= th * d.pref
      if (not(d.armed)) {
        val c = if (inside) d.count + 1 else 0
        val arm = inside and c >= samples
        { det: { has_ref: true, pref: p, count: if (arm) 0 else c, armed: arm }, fired: false }
      } else if (inside) { det: { ...d, pref: p, count: 0 }, fired: false }
      else if (d.count + 1 >= samples) { det: DET0, fired: true }
      else { det: { ...d, count: d.count + 1 }, fired: false }
    }

  // th 0 is no detector. rescan 0 is no periodic rescan.
  pure def due(d: Det, th: int, samples: int, rescan: int, steps: int, p: int): Fire =
    if (rescan > 0 and steps >= rescan) { det: d, fired: true }
    else if (th == 0) { det: d, fired: false }
    else update(d, th, samples, p)
}
