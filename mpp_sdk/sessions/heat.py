"""Pure model of the dimmer heat counter, for time estimates (no hardware).

The counter rises 1 s per second while the lamp is on and falls `COOL_RATE` s per second
while it is off. The dimmer trips at `HEAT_LIMIT_S`. An item that needs the lamp for
`need_s` waits, lamp off, until `counter + need_s <= HEAT_LIMIT_S`.
"""

from collections.abc import Iterable

HEAT_LIMIT_S = 120.0
# Must match EXPOSURE_COOL_RATE of the dimmer firmware.
COOL_RATE = 4.0
LAMP_MARGIN_S = 5.0
# Extra room kept below the trip, so a slow poll or a late OFF cannot reach it.
COOL_HEADROOM_S = 10.0


def estimate_cooling(
    steps: Iterable[tuple[float, float | None]],
    *,
    counter_s: float = 0.0,
    margin_s: float = LAMP_MARGIN_S + COOL_HEADROOM_S,
    limit_s: float = HEAT_LIMIT_S,
    cool_rate: float = COOL_RATE,
) -> float:
    """Total waiting time (s) of a list of steps `(item seconds, lamp-on seconds or None)`."""
    c = max(0.0, counter_s)
    waited = 0.0
    for est, on_s in steps:
        if on_s is None:
            c = max(0.0, c - est * cool_rate)
            continue
        wait = max(0.0, c + on_s + margin_s - limit_s) / cool_rate
        waited += wait
        c = max(0.0, c - wait * cool_rate) + on_s
        c = max(0.0, c - max(0.0, est - on_s) * cool_rate)
    return waited
