"""Probe-and-track global MPPT for a SEPIC converter: a few fixed duties, then P&O."""

import math

from . import restart
from .base import MPPTAlgorithm
from .perturb_observe import PerturbAndObserve

# A duty jump above this leaves the converter too far from settled for one
# control period, so the reading is taken one period later.
_BIG_JUMP = 0.1


class ProbeAndTrack(MPPTAlgorithm):
    """Probe a few fixed duty cycles, keep the best one, then track it.

    This is a two-stage tracker with a very coarse first stage. It does not
    depend on the start duty, but it finds the best peak only if a probe falls
    in the basin of that peak: P&O climbs from the best probe and cannot cross
    a valley.

    Phases
    ------
    1. **PROBE** - command each duty of ``probe_duties`` once. After a jump of
       more than 0.1 one extra control period passes before the reading.
    2. **TRACK** - run a :class:`PerturbAndObserve` from the duty with the most
       power. A sustained power change starts a new probe.

    Parameters
    ----------
    initial_duty :
        Duty in use before the first step. It only decides if the first jump
        needs the extra period; the probes do not depend on it.
    probe_duties :
        Duties that are measured, in this order. Each is clamped to the limits.
    track_step :
        Step size of the P&O tracker used after a probe.
    restart_threshold, restart_samples :
        Power change that starts a new probe, as in ``ScanAndTrack``. ``None``
        as threshold disables it.
    rescan_period :
        Probe again every N tracking steps. ``None`` disables it.
    """

    def __init__(
        self,
        initial_duty: float = 0.5,
        probe_duties: tuple[float, ...] = (0.15, 0.35, 0.55),
        track_step: float = 0.001,
        min_duty: float = 0.05,
        max_duty: float = 0.95,
        rescan_period: int | None = None,
        restart_threshold: float | None = 0.3,
        restart_samples: int = 2,
    ) -> None:
        restart._validate_duty_range(min_duty, max_duty)
        restart._validate_finite_positive("track_step", track_step)
        restart._validate_rescan_period(rescan_period)
        if not probe_duties or not all(math.isfinite(d) for d in probe_duties):
            raise ValueError(f"probe_duties must be finite duties; got {probe_duties=}")
        self._min = min_duty
        self._max = max_duty
        self._probes = tuple(max(min_duty, min(max_duty, d)) for d in probe_duties)
        self._track_step = track_step
        self._rescan_period = rescan_period
        self._detector = restart._make_restart_detector(restart_threshold, restart_samples)
        self._duty = max(min_duty, min(max_duty, initial_duty))
        self._wait = 0
        self._steps_tracking = 0
        self._begin_probe()

    def _begin_probe(self) -> None:
        self._tracker: PerturbAndObserve | None = None
        # Probes commanded so far.
        self._sent = 0
        self._best_duty = self._probes[0]
        self._best_power = -math.inf
        if self._detector is not None:
            self._detector.reset()

    def _jump(self, duty: float) -> float:
        self._wait = 1 if abs(duty - self._duty) > _BIG_JUMP else 0
        self._duty = duty
        return duty

    def step(self, voltage: float, current: float) -> float:
        if self._wait:
            self._wait -= 1
            return self._duty
        power = voltage * current

        if self._tracker is not None:
            self._steps_tracking += 1
            if not restart._restart_due(
                self._detector, self._rescan_period, self._steps_tracking, power
            ):
                self._duty = self._tracker.step(voltage, current)
                return self._duty
            self._begin_probe()
        elif self._sent and power > self._best_power:
            # The reading belongs to the duty of the previous probe.
            self._best_power = power
            self._best_duty = self._duty

        if self._sent < len(self._probes):
            duty = self._probes[self._sent]
            self._sent += 1
            return self._jump(duty)

        self._tracker = restart._make_local_tracker(
            self._best_duty, self._track_step, self._min, self._max
        )
        self._steps_tracking = 0
        return self._jump(self._best_duty)

    @property
    def duty(self) -> float:
        return self._duty

    @property
    def searching(self) -> bool:
        return self._tracker is None
