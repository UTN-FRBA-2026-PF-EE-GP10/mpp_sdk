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
| [Probe and Track](probe_and_track.md) | global | Three fixed probes, then P&O. Not run on a converter. |

## Add a tracker

Follow [add a tracker](../adding_a_tracker.md). To run it on the bench, also do the places that
`AGENTS.md` ("Add an algorithm") lists, then [compare on the rig](../methodology.md#compare-a-new-tracker-on-the-rig).

[Restart policy](restart_policy.md) says when a global tracker searches again.
[Model checking](../quint.md) covers the Quint models. [Porting](../porting.md) covers the move to the Pico.
