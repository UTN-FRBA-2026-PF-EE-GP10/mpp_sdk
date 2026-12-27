"""Particle Swarm Optimization (PSO) global MPPT for a SEPIC converter."""

import math
import random

from . import restart
from .base import MPPTAlgorithm
from .perturb_observe import PerturbAndObserve


class ParticleSwarm(MPPTAlgorithm):
    """Particle Swarm Optimization global MPPT (partial-shading capable).

    A small swarm of candidate duty cycles ("particles") searches the operating
    range for the global power peak. Because the rig evaluates one duty at a time
    (one panel, one converter), particles are evaluated **sequentially** — one
    per control step — so a full PSO iteration takes ``n_particles`` steps. After
    ``max_iterations`` the swarm has converged near the global MPP and control is
    handed to a local :class:`PerturbAndObserve` for low-ripple steady state.

    Each particle ``i`` keeps a position ``x_i`` (duty), velocity ``v_i``, and
    personal best ``p_i``. The swarm shares a global best ``g``. After every
    particle in an iteration has been evaluated, the standard update is applied:

        v_i ← w·v_i + c1·r1·(p_i − x_i) + c2·r2·(g − x_i)
        x_i ← clip(x_i + v_i,  D_min,  D_max)

    with ``r1, r2 ∼ U(0,1)``. Particles are initialised spread across the duty
    range, so the first iteration doubles as a coarse scan that locates the
    global peak's basin.

    Once handed off, a change-detection restart (on by default) watches the
    tracked power: if it moves by more than ``restart_threshold`` the shading
    pattern changed, so the swarm is re-seeded across the full range and the
    global search re-runs. Without this the controller is a plain P&O after
    convergence and stays trapped on whatever peak the change left it on.

    State is ``~4·n_particles`` floats — tiny, MCU-friendly for small swarms.

    Parameters
    ----------
    initial_duty :
        Accepted only for interface uniformity with the local trackers. The swarm
        is seeded across the whole duty range, so the start point does not bias
        the search. It is not the value of ``duty`` before the first ``step``:
        that is the first particle, or mid range with ``verify_tolerance``.
    n_particles :
        Swarm size. More ⇒ more reliable global search, longer per iteration.
    inertia, cognitive, social :
        PSO weights ``w``, ``c1``, ``c2``.
    max_iterations :
        Iterations before switching to local tracking.
    track_step :
        Step size of the P&O tracker used after convergence.
    seed :
        RNG seed for reproducible runs.
    restart_threshold :
        Relative power change ``|ΔP|/P`` during tracking that re-seeds the
        swarm and re-runs the global search. ``None`` disables it.
    restart_samples :
        Consecutive out-of-band samples required before restarting (debounce
        against measurement noise).
    rescan_period :
        Re-run the global search every N tracking steps. ``None`` disables
        it. This is the safety net for the one change the restart detector
        cannot see: a new, higher peak appearing elsewhere while the tracked
        power barely moves.
    verify_tolerance :
        Read one duty before a search and again after it (mid range for the first search,
        which then ignores ``initial_duty``). Search again if
        its power moved by more than this fraction, so the light changed
        during the search. Costs a few steps for each search at best, and three
        full searches at worst. It can search again in steady light: do not
        use it on the bench as it is. ``None`` (default) disables it.
    """

    def __init__(
        self,
        initial_duty: float = 0.5,
        n_particles: int = 5,
        inertia: float = 0.5,
        cognitive: float = 1.5,
        social: float = 1.5,
        max_iterations: int = 4,
        track_step: float = 0.001,
        min_duty: float = 0.05,
        max_duty: float = 0.95,
        seed: int = 0,
        restart_threshold: float | None = 0.2,
        restart_samples: int = 3,
        rescan_period: int | None = None,
        verify_tolerance: float | None = None,
    ) -> None:
        restart._validate_duty_range(min_duty, max_duty)
        if n_particles < 2:
            raise ValueError(f"n_particles must be >= 2; got {n_particles=}")
        if max_iterations < 1:
            raise ValueError(f"max_iterations must be >= 1; got {max_iterations=}")
        restart._validate_finite_positive("track_step", track_step)
        restart._validate_rescan_period(rescan_period)
        self._rescan_period = rescan_period
        self._min = min_duty
        self._max = max_duty
        self._w = inertia
        self._c1 = cognitive
        self._c2 = social
        self._max_iter = max_iterations
        self._track_step = track_step
        self._seed = seed
        self._rng = random.Random(seed)
        self._n = n_particles
        self._detector = restart._make_restart_detector(restart_threshold, restart_samples)

        self._seed_swarm()
        self._duty = self._x[0]
        if verify_tolerance is not None:
            # The first check reads mid range: a start near a limit gives no power.
            self._duty = 0.5 * (min_duty + max_duty)
        self._check = restart._make_light_check(verify_tolerance, self._duty)

    def _seed_swarm(self) -> None:
        """(Re)spread particles evenly across the duty range and clear all bests.

        The even spread makes the first iteration a coarse scan that locates
        the global peak's basin — both on construction and on a restart after
        a shading change (stale bests must be forgotten, not reused).
        """
        span = self._max - self._min
        self._x = [self._min + span * (k + 0.5) / self._n for k in range(self._n)]
        self._v = [0.0] * self._n
        self._pbest_x = list(self._x)
        self._pbest_f = [-math.inf] * self._n
        self._gbest_x = self._x[0]
        self._gbest_f = -math.inf

        self._optimizing = True
        self._tracker: PerturbAndObserve | None = None
        self._eval_idx = 0
        self._pending: int | None = None
        self._iteration = 0
        self._steps_tracking = 0
        if self._detector is not None:
            self._detector.reset()

    def _update_swarm(self) -> None:
        for k in range(len(self._x)):
            r1 = self._rng.random()
            r2 = self._rng.random()
            self._v[k] = (
                self._w * self._v[k]
                + self._c1 * r1 * (self._pbest_x[k] - self._x[k])
                + self._c2 * r2 * (self._gbest_x - self._x[k])
            )
            self._x[k] = max(self._min, min(self._max, self._x[k] + self._v[k]))

    def _hand_off(self) -> float:
        self._optimizing = False
        self._tracker = restart._make_local_tracker(
            self._gbest_x, self._track_step, self._min, self._max
        )
        self._duty = self._gbest_x
        return self._gbest_x

    def step(self, voltage: float, current: float) -> float:
        if not self._optimizing:
            self._steps_tracking += 1
            if restart._restart_due(
                self._detector, self._rescan_period, self._steps_tracking, voltage * current
            ):
                self._seed_swarm()  # shading changed (or backstop expired) — re-search
                if self._check is not None:
                    self._check.begin(self._duty)

        if self._optimizing:
            check = self._check
            if check is not None:
                if check.ending:
                    if not check.read(voltage * current):
                        return self._duty
                    if not check.again(self._gbest_f):
                        return self._hand_off()
                    self._seed_swarm()
                elif check.before is None:
                    if not check.read(voltage * current):
                        return self._duty
                    check.before = check.power
            # The measurement belongs to the previously commanded particle.
            if self._pending is not None:
                f = voltage * current
                k = self._pending
                if f > self._pbest_f[k]:
                    self._pbest_f[k] = f
                    self._pbest_x[k] = self._x[k]
                if f > self._gbest_f:
                    self._gbest_f = f
                    self._gbest_x = self._x[k]

            if self._eval_idx < len(self._x):
                d = self._x[self._eval_idx]
                self._pending = self._eval_idx
                self._eval_idx += 1
                self._duty = d
                return d

            # Iteration complete: move the swarm, or hand off to local tracking.
            self._iteration += 1
            if self._iteration >= self._max_iter:
                if check is not None:
                    # Back to the duty read before the search: did the light move?
                    check.ending = True
                    self._pending = None
                    self._duty = check.duty
                    return self._duty
                return self._hand_off()

            self._update_swarm()
            self._eval_idx = 0
            d = self._x[self._eval_idx]
            self._pending = self._eval_idx
            self._eval_idx += 1
            self._duty = d
            return d

        self._duty = self._tracker.step(voltage, current)
        return self._duty

    @property
    def duty(self) -> float:
        return self._duty

    @property
    def optimizing(self) -> bool:
        return self._optimizing
