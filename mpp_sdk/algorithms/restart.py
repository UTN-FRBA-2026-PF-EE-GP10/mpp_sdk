"""Restart trigger shared by the global MPPT controllers."""

import math

from .perturb_observe import PerturbAndObserve


class PowerChangeDetector:
    """Detects a sustained relative change in tracked power.

    Global MPPT controllers (:class:`ScanAndTrack`, :class:`ParticleSwarm`)
    search once and then hand off to a local tracker — which cannot escape a
    local maximum when the shading pattern later changes. This detector
    watches ``P = V·I`` during the tracking phase and returns ``True`` when
    the power has deviated from its reference by more than ``threshold``
    (relative) for ``samples`` consecutive steps — the classic ``|ΔP|/P``
    restart condition used by PSO-MPPT schemes [Liu et al. 2012].

    The detector **arms itself only once the power is stable**: after a reset
    (construction, or right after a global search hands off) the reference
    simply follows the raw samples until ``samples`` consecutive readings
    agree within the band. This makes it immune to the electrical transient
    that follows the jump to the newly-found peak — without a plant-specific
    hold-off constant. Once armed, the reference follows the power **only
    while it stays inside the band** (an EMA; by default the last in-band
    sample), so the converter's own continuous transients and slow irradiance
    ramps — which the local tracker follows on its own — never trigger a
    restart, while an abrupt shading change is a discontinuity that fires
    within ``samples`` control steps.

    The detector is therefore a *step* detector: a change crept in over many
    control periods is followed, not flagged. That case (a new global peak
    appearing while the tracked power barely moves) is what a periodic
    re-scan is for — see ``ScanAndTrack(rescan_period=...)``.

    State is three scalars (plus three fixed configuration values) and the
    update is branch-light — MCU-portable by design (see ``AGENTS.md``).

    Parameters
    ----------
    threshold :
        Relative deviation ``|P − P_ref| / P_ref`` that counts as a change.
    samples :
        Consecutive out-of-band samples required to fire (debounce, so a
        single noisy measurement cannot trigger a full re-scan).
    smoothing :
        EMA coefficient for the in-band reference update. The default ``1.0``
        pins the reference to the last in-band sample — maximally tolerant of
        the plant's own recovery transients. Smaller values average further
        back, which catches changes spread over a few steps but **must stay
        well above (in-band drift rate / threshold)**: a lagging reference
        turns a legitimate slow recovery — e.g. the capacitor recharging
        after a full-range scan — into a spurious restart, and with it a
        restart *loop*.
    """

    def __init__(self, threshold: float = 0.2, samples: int = 3, smoothing: float = 1.0) -> None:
        if not (math.isfinite(threshold) and threshold > 0):
            raise ValueError(f"threshold must be a finite positive number; got {threshold=}")
        if samples < 1:
            raise ValueError(f"samples must be >= 1; got {samples=}")
        if not 0.0 < smoothing <= 1.0:
            raise ValueError(f"smoothing must be in (0, 1]; got {smoothing=}")
        self._threshold = threshold
        self._samples = samples
        self._alpha = smoothing
        self._ref: float | None = None
        self._count = 0
        self._armed = False

    def reset(self) -> None:
        """Forget the reference and disarm; re-arms once the power is stable."""
        self._ref = None
        self._count = 0
        self._armed = False

    def update(self, power: float) -> bool:
        """Feed one power sample; ``True`` means a sustained change was detected.

        After firing, the detector resets itself — the caller is expected to
        restart its global search and call ``update`` again once tracking
        resumes.
        """
        if self._ref is None:
            self._ref = power
            return False
        deviation = abs(power - self._ref) / max(abs(self._ref), 1e-9)

        if not self._armed:
            # Arming phase: follow the raw power until it is stable, so the
            # settling transient after a search never poisons the reference.
            if deviation <= self._threshold:
                self._count += 1
                if self._count >= self._samples:
                    self._armed = True
                    self._count = 0
            else:
                self._count = 0
            self._ref = power
            return False

        if deviation <= self._threshold:
            self._count = 0
            self._ref += self._alpha * (power - self._ref)
            return False
        self._count += 1
        if self._count >= self._samples:
            self.reset()
            return True
        return False


# A light that never stops changing must not keep a controller searching.
_MAX_RECHECKS = 2
# Two readings of a held duty that agree this well are settled.
_SETTLED = 0.03
_MAX_SETTLE_STEPS = 10


def _light_moved(before: float, after: float, tolerance: float) -> bool:
    """True if two readings of the same duty differ by more than ``tolerance``."""
    return abs(after - before) > tolerance * max(before, after)


class _LightCheck:
    """Reads one duty before and after a search, to see if the light moved.

    A reading counts only when two in a row agree, so a converter that is still
    settling does not look like a change of light.
    """

    def __init__(self, tolerance: float, duty: float) -> None:
        self._tolerance = tolerance
        self._rechecks = 0
        self.begin(duty)

    def begin(self, duty: float) -> None:
        """Start the check of a new search. ``duty`` is the duty in use now."""
        self.duty = duty
        self.before: float | None = None
        self.ending = False
        self.power = 0.0
        self._last: float | None = None
        self._reads = 0

    def read(self, power: float) -> bool:
        """Feed a reading of the held duty. True when ``self.power`` is settled."""
        last, self._last = self._last, power
        self._reads += 1
        if last is None or (
            _light_moved(last, power, 0.5 * self._tolerance) and self._reads < _MAX_SETTLE_STEPS
        ):
            return False
        self.power = 0.5 * (power + last)
        self._last = None
        self._reads = 0
        return True

    def again(self, best: float) -> bool:
        """After the second reading: True if the search must be done again.

        ``best`` is the largest power that the search read.
        """
        # A duty with very little power gives large relative changes from
        # noise alone, so compare with a tenth of the best power at least.
        floor = 0.1 * best
        moved = _light_moved(max(self.before, floor), max(self.power, floor), self._tolerance)
        if not moved or self._rechecks >= _MAX_RECHECKS:
            self._rechecks = 0
            return False
        # The reading just taken is the first one of the next search.
        self._rechecks += 1
        self.before = self.power
        self.ending = False
        return True


def _make_light_check(tolerance: float | None, duty: float) -> _LightCheck | None:
    if tolerance is None:
        return None
    _validate_finite_positive("verify_tolerance", tolerance)
    return _LightCheck(tolerance, duty)


def _validate_duty_range(min_duty: float, max_duty: float) -> None:
    if not 0.0 <= min_duty < max_duty <= 1.0:
        raise ValueError(f"need 0 <= min_duty < max_duty <= 1; got {min_duty=}, {max_duty=}")


def _validate_finite_positive(name: str, value: float) -> None:
    if not (math.isfinite(value) and value > 0):
        raise ValueError(f"{name} must be a finite positive number; got {name}={value!r}")


def _validate_rescan_period(rescan_period: int | None) -> None:
    if rescan_period is not None and rescan_period <= 0:
        raise ValueError(f"rescan_period must be positive or None; got {rescan_period=}")


def _make_restart_detector(
    restart_threshold: float | None, restart_samples: int
) -> PowerChangeDetector | None:
    return (
        None
        if restart_threshold is None
        else PowerChangeDetector(threshold=restart_threshold, samples=restart_samples)
    )


def _restart_due(
    detector: PowerChangeDetector | None,
    rescan_period: int | None,
    steps_since_restart: int,
    power: float,
) -> bool:
    """True if the periodic backstop is due, or the change detector fires on
    this sample. Preserves the original short-circuit order deliberately:
    when the backstop already fired, ``detector.update(power)`` is **not**
    called. The detector is stateful (a moving reference and a debounce
    counter) - feeding it a sample on a step that restarts for an unrelated
    reason would shift that state and change when it fires on later calls,
    even though this sample was never actually used to decide anything.
    Do not split this into two separate statements."""
    rescan_due = rescan_period is not None and steps_since_restart >= rescan_period
    return rescan_due or (detector is not None and detector.update(power))


def _make_local_tracker(
    duty: float, track_step: float, min_duty: float, max_duty: float
) -> PerturbAndObserve:
    return PerturbAndObserve(
        initial_duty=duty, step_size=track_step, min_duty=min_duty, max_duty=max_duty
    )
