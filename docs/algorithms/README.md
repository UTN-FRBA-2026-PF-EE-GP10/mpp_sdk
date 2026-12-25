# Algorithms

All trackers read the panel voltage and current and return a duty cycle.
A **local** tracker can stay on a local maximum under partial shading.
A **global** tracker searches for the best one.

| Tracker | Kind | In one line |
| --- | --- | --- |
| [Perturb & Observe](perturb_observe.md) | local | Classic hill climbing. |
| [Adaptive P&O](adaptive_perturb_observe.md) | local | Hill climbing with a variable step. |
| [Incremental Conductance](incremental_conductance.md) | local | Explicit test for the maximum. |
| [Fuzzy Logic](fuzzy_logic.md) | local | Graded steps. |
| [Scan-and-Track](scan_and_track.md) | global | Scan, then refine. |
| [Particle Swarm](particle_swarm.md) | global | Population search. |
| [Ant Explore-Exploit](explore_exploit.md) | global | Try remembered peaks first, then search. |

[Restart policy](restart_policy.md) says when a global tracker searches again.
[Model checking](../quint.md) covers the Quint models.
