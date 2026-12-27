"""Measurement protocols: what the operator sets up, and the ordered list of
automatic measurements (the plan) for one session.

Plain stdlib only (no numpy), like `record.py`. This module holds data and the
planner. It does no hardware action and runs nothing.
"""

from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass, field, replace

from mpp_sdk.io.dimmer import BOARD_LAMP_POWER, alpha_for_power, lamp_power_fraction

from .heat import estimate_cooling
from .positions import angle_text

PLAN_SCHEMA = 1

CHECK_KEYS = ("adc_range", "link", "load_ohm", "lamp_link", "light")
"""Names of the setup checks. The server does all of them except `load_ohm`: no
sensor reads the load, so that item is a reminder."""

SETUP_KINDS = ("auto", "fact", "remind", "safety")
"""Who handles a setup item. `auto`: the server reads it. `fact`: the operator
may record it. `remind`: a line to read. `safety`: the operator must confirm it."""

SETUP_FACT_KEYS = ("lamp_position", "panels_cleaned")
"""Session fields that only a session from a protocol has. They are not in the
templates, or the report of each older session would list them as not recorded."""

# Copied from scripts/curve_tracer/limits.py (_LAMP_STEP_MAX_ON_S and
# _LAMP_STEP_MARGIN_S, _LAMP_WARMUP_DEFAULT_S, _LAMP_WARMUP_MAX_S); mpp_sdk must not import
# scripts/. A test reads that file and fails if a number changes.
LAMP_STEP_MAX_ON_S = 110.0
LAMP_STEP_MARGIN_S = 5.0
LAMP_WARMUP_DEFAULT_S = 3.0
LAMP_WARMUP_MAX_S = 30.0

RUN_OVERHEAD_S = 5.0
# Planning estimate only: the firmware timing gives at most about 19 s for 40 points.
SWEEP_EST_S = 25.0
# Time for the operator to move a panel and press Continue (planning estimate).
OPERATOR_EST_S = 60.0

ITEM_KINDS = ("sweep", "run", "operator")

_SAFE = re.compile(r"[a-z0-9][a-z0-9_-]*")


@dataclass(frozen=True)
class SetupItem:
    """One thing the operator sets up or checks before the measurement."""

    id: str
    title: str
    how: str
    expected: str | None
    pass_criteria: str
    check: str | None = None
    kind: str = "remind"

    def __post_init__(self) -> None:
        if self.check is not None and self.check not in CHECK_KEYS:
            raise ValueError(f"unknown check {self.check!r}")
        if self.kind not in SETUP_KINDS:
            raise ValueError(f"unknown setup kind {self.kind!r}")


@dataclass(frozen=True)
class AlgoPlan:
    """One algorithm in a scenario. `algorithm` is the label the server run
    request accepts (matched without case). `d0` is the list of start duties.
    Normally `repeats` runs are made for each start duty. With `cycle_d0`,
    `repeats` is the total and run k starts at `d0[(k + d0_offset) % len(d0)]`.
    Each algorithm gets a different offset, so the extra run of an uneven
    split rotates and all start duties get the same total.

    In a scenario planned by passes (`Scenario.passes`), `repeats` is the
    number of passes. With `cycle_d0` the algorithm is one treatment and its
    start duty in pass p (from 1) is `d0[(p - 1) % len(d0)]`. Without it, each
    start duty is one treatment that runs in every pass."""

    algorithm: str
    d0: tuple[float, ...]
    repeats: int
    uses_seed: bool = False
    cycle_d0: bool = False
    d0_offset: int = 0

    @property
    def n_runs(self) -> int:
        return self.repeats if self.cycle_d0 else self.repeats * len(self.d0)


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    algorithms: tuple[AlgoPlan, ...]
    duration_s: float
    # Dynamic scenario: the lamp power goes through these fractions of the base
    # lamp setting, `plateau_s` seconds each, during one run.
    profile_fractions: tuple[float, ...] | None = None
    plateau_s: float = 0.0
    # Above 0, the scenario is planned by passes: each pass has one run of each
    # treatment (algorithm and start duty) in random order, between two sweeps.
    # 0 keeps one shuffle of all the runs between two sweeps.
    passes: int = 0
    # Dynamic only: shuffle one repeat at a time, so a stopped session stays balanced.
    rounds: bool = False
    # Duty floor of the runs of this scenario. None keeps the floor of the server.
    min_duty: float | None = None

    def __post_init__(self) -> None:
        if self.passes < 0:
            raise ValueError("passes must be 0 or more")
        if self.passes:
            if self.profile_fractions is not None:
                raise ValueError("a dynamic scenario cannot be planned by passes")
            if any(a.repeats != self.passes for a in self.algorithms):
                raise ValueError("in a scenario by passes, repeats must equal passes")
            # The start duty of a pass comes from the pass number only, and it
            # is the same for every algorithm that cycles.
            cycling = [a for a in self.algorithms if a.cycle_d0]
            if any(a.d0_offset for a in cycling) or len({a.d0 for a in cycling}) > 1:
                raise ValueError(
                    "in a scenario by passes, the algorithms that cycle need the "
                    "same start duties and no offset"
                )
            for p in range(1, self.passes + 1):
                keys = [(a.algorithm, d0) for a, d0 in self.treatments(p)]
                if len(set(keys)) != len(keys):
                    raise ValueError(f"pass {p} has the same treatment twice")
        if self.profile_fractions is not None:
            if not self.profile_fractions:
                raise ValueError("a dynamic scenario needs at least one plateau")
            if not all(math.isfinite(f) and 0.0 < f <= 1.0 for f in self.profile_fractions):
                raise ValueError("profile fractions must be above 0 and at most 1")
            if not math.isfinite(self.plateau_s) or self.plateau_s <= 0.0:
                raise ValueError("plateau_s must be a finite number above 0")
            if abs(self.duration_s - self.plateau_s * len(self.profile_fractions)) > 1e-9:
                raise ValueError("duration_s must equal the sum of the plateaus")

    @property
    def dynamic(self) -> bool:
        return self.profile_fractions is not None

    @property
    def n_runs(self) -> int:
        return sum(a.n_runs for a in self.algorithms)

    def treatments(self, pass_no: int) -> list[tuple[AlgoPlan, float]]:
        """The (algorithm, start duty) pairs of one pass, counted from 1."""
        out = []
        for a in self.algorithms:
            if a.cycle_d0:
                out.append((a, a.d0[(pass_no - 1) % len(a.d0)]))
            else:
                out.extend((a, d0) for d0 in a.d0)
        return out


@dataclass(frozen=True)
class Block:
    """Runs at one panel condition. `b_angle` is None when there is no angle
    to set (single panel)."""

    b_angle: int | None
    scenario: Scenario


@dataclass(frozen=True)
class Protocol:
    id: str
    title: str
    version: int
    setup: tuple[SetupItem, ...]
    blocks: tuple[Block, ...]
    control_period_ms: float = 100.0
    lamp: dict | None = None
    # The caller chooses the panel B angles (one block each) and the passes.
    by_angle: bool = False

    @property
    def n_runs(self) -> int:
        return sum(b.scenario.n_runs for b in self.blocks)

    @property
    def needs_lamp(self) -> bool:
        return self.lamp is not None or any(b.scenario.dynamic for b in self.blocks)


_CLEANING = SetupItem(
    "panel-cleaning",
    "Clean the panels",
    "With the lamp off and the panels cool, wipe the glass of each panel with a soft "
    "tissue, isopropyl alcohol and a little tap water. Let it dry.",
    None,
    "The glass is clean and dry.",
    kind="fact",
)

_COMMON = (
    SetupItem(
        "link",
        "Probe and board",
        "Power the board. Connect the probe. Open the workbench page.",
        None,
        "The PICO connected pill is shown.",
        "link",
        kind="auto",
    ),
    SetupItem(
        "dimmer-safety",
        "Dimmer safety",
        "The lamp is on mains power. Keep your hands away from the dimmer board. "
        "Use the lamp only when you measure.",
        None,
        "You read hardware/dimmer/README.md.",
        kind="safety",
    ),
    SetupItem(
        "lamp",
        "Lamp",
        "Connect the lamp to the dimmer. Plug in the mains of the dimmer. Check the dimmer link.",
        None,
        "The dimmer link is OK. The lamp is off.",
        "lamp_link",
        kind="auto",
    ),
)

SINGLE_SETUP = (
    _CLEANING,
    SetupItem(
        "panel-placement",
        "Panel placement",
        "Put the panel in the light. Do not shade it.",
        "angle: n/a",
        "The panel stays in the same place for all runs.",
        kind="fact",
    ),
    SetupItem(
        "wiring",
        "Wiring",
        "Connect the panel to the converter input. Check the polarity.",
        "plus to plus, minus to minus",
        "Plus goes to plus. Minus goes to minus.",
    ),
    SetupItem(
        "load",
        "Load resistor",
        "Connect the resistor to the converter output (J4).",
        "10 Ohm, 10 W",
        "The resistor is 10 Ohm with a 10 W rating.",
        "load_ohm",
    ),
    SetupItem(
        "adc-range",
        "ADC range",
        "Set the board to the Low range (27.3 V full scale). "
        "One panel gives about 23.5 V open circuit.",
        "Low",
        "The board reports Low.",
        "adc_range",
        kind="auto",
    ),
    SetupItem(
        "range-jumpers",
        "Range jumpers",
        "The board does not sense them. A wrong output jumper makes the output cutoff wrong.",
        "JP6, JP7, JP8 and JP13 shorted (Low)",
        "The input and output jumpers match the ADC range.",
    ),
    *_COMMON,
)

TWO_PANEL_SETUP = (
    _CLEANING,
    SetupItem(
        "panel-placement",
        "Panel placement",
        "Put both panels in the light. Panel A stays at 90 degrees. "
        "The angle of panel B is set for each block.",
        "A: 90 degrees",
        "Panel A is fixed at 90 degrees.",
        kind="fact",
    ),
    SetupItem(
        "wiring",
        "Wiring",
        "Connect the two panels in series. Check the polarity.",
        "2 panels in series",
        "Plus goes to plus. Minus goes to minus.",
    ),
    SetupItem(
        "bypass-diodes",
        "Bypass diodes",
        "Check that each panel has its external bypass diode, in the right direction.",
        "one on each panel",
        "Both diodes are present and correct.",
    ),
    SetupItem(
        "load",
        "Load resistor",
        "Connect the 50 Ohm resistor to the converter output (J4).",
        "50 Ohm",
        "The load is 50 Ohm and is rated 10 W or more.",
        "load_ohm",
    ),
    SetupItem(
        "adc-range",
        "ADC range",
        "Set the board to the Mid range (51.5 V full scale). "
        "Two panels in series give 34 to 45 V open circuit by label, depending on the pair.",
        "Mid",
        "The board reports Mid. The reading agrees with a meter within 1 percent.",
        "adc_range",
        kind="auto",
    ),
    SetupItem(
        "range-jumpers",
        "Range jumpers",
        "The board does not sense them. A wrong output jumper makes the output cutoff wrong.",
        "one of JP6/JP7 and one of JP8/JP13 shorted (Mid)",
        "The input and output jumpers match the ADC range.",
    ),
    *_COMMON,
    # The reference sweeps of the session answer both light items.
    SetupItem(
        "light-calibration",
        "Light calibration",
        "The server counts the power peaks of the reference curve. If it has two peaks "
        "at 90 degrees, one panel gets less light: move or aim the lamp.",
        "one peak at 90 degrees",
        "The curve with both panels at 90 degrees has one power peak.",
        "light",
        kind="auto",
    ),
    SetupItem(
        "light-levels",
        "Light levels",
        "The server reads Voc, Isc and Pmax from the reference curve of each lamp level. "
        "Below a lamp power of about 0.19 the sweep aborts.",
        "a complete curve at each level",
        "Each level gives a complete curve.",
        "light",
        kind="auto",
    ),
)

# Dynamic scenario S3: lamp power 100, 60, 30 and 100 percent of the base
# setting. Fuzzy needed about 12 s to settle at a 100 ms control period, so a
# 10 s plateau is too short. 20 s per plateau gives 4 x 20 = 80 s per run.
S3_FRACTIONS = (1.0, 0.6, 0.3, 1.0)
S3_PLATEAU_S = 20.0
S3_REPEATS = 3

# The control period is 100 ms and Fuzzy needed 119 steps to settle in the old
# data. 30 s is about 300 steps for S1. S2 has more peaks and a scan, so 40 s
# gives about 400 steps.
S1_DURATION_S = 30.0
S2_DURATION_S = 40.0
_D0 = (0.20, 0.35, 0.50)
_LOCAL = ("P&O", "InCond", "Fuzzy")
_GLOBAL = ("Scan&Track", "PSO")

SCENARIO_S1 = Scenario(
    "S1",
    "Single peak",
    (
        *(AlgoPlan(a, _D0, 5) for a in _LOCAL),
        AlgoPlan("Scan&Track", (0.5,), 5),
        AlgoPlan("PSO", (0.5,), 5, uses_seed=True),
    ),
    S1_DURATION_S,
)
SCENARIO_S2 = Scenario(
    "S2",
    "Multi peak",
    (
        *(AlgoPlan(a, _D0, 10, cycle_d0=True, d0_offset=i) for i, a in enumerate(_LOCAL)),
        AlgoPlan("Scan&Track", (0.5,), 10),
        AlgoPlan("PSO", (0.5,), 10, uses_seed=True),
    ),
    S2_DURATION_S,
)

# Planning by passes. These numbers are a proposal, not a team decision yet.
PASSES_S1 = 12
PASSES_S2 = 12
PILOT_PASSES = 10
PILOT_D0 = (0.5,)


def _pass_algorithms(passes: int) -> tuple[AlgoPlan, ...]:
    """Five treatments in a pass. The local algorithms share one start duty,
    which rotates over `_D0` from pass to pass."""
    return (
        *(AlgoPlan(a, _D0, passes, cycle_d0=True) for a in _LOCAL),
        AlgoPlan("Scan&Track", (0.5,), passes),
        AlgoPlan("PSO", (0.5,), passes, uses_seed=True),
    )


SCENARIO_S1_PASSES = Scenario(
    "S1",
    "Single peak, by passes",
    _pass_algorithms(PASSES_S1),
    S1_DURATION_S,
    passes=PASSES_S1,
)
SCENARIO_S2_PASSES = Scenario(
    "S2",
    "Multi peak, by passes",
    _pass_algorithms(PASSES_S2),
    S2_DURATION_S,
    passes=PASSES_S2,
)
SCENARIO_PILOT_PASSES = Scenario(
    "S1",
    "Single peak, P&O only, by passes",
    (AlgoPlan("P&O", PILOT_D0, PILOT_PASSES, cycle_d0=True),),
    S1_DURATION_S,
    passes=PILOT_PASSES,
)


def _dynamic_scenario(
    plateau_s: float,
    repeats: int,
    fractions: tuple[float, ...] = S3_FRACTIONS,
    algorithms: tuple[str, ...] = (*_LOCAL, *_GLOBAL),
) -> Scenario:
    return Scenario(
        "S3",
        "Dynamic lamp",
        tuple(AlgoPlan(a, (0.5,), repeats, uses_seed=(a == "PSO")) for a in algorithms),
        plateau_s * len(fractions),
        fractions,
        plateau_s,
    )


SCENARIO_S3 = _dynamic_scenario(S3_PLATEAU_S, S3_REPEATS)

# All panel B angles in one session, by passes. One start duty, no rotation.
ANGLES_DEFAULT = (90, 75, 57)
ANGLES_MAX = 6
ANGLE_PASSES_DEFAULT = 10
ANGLE_PASSES_MAX = 20

# One-hour session. With the bench tuning every tracker reaches 95 % of the
# reference in under 8 s from duty 0.5, so the runs can be short.
# At 90 degrees the MPP is near duty 0.21: a start at 0.20 would test nothing.
# There is one preset for each panel B position that the rig can be in at the start.
# Both keep the 90 degree blocks together, so the operator tilts panel B only once.
ONE_HOUR_ANGLES = (90, 57)  # 57 is TWO_PEAKS_ANGLE
ONE_HOUR_PASSES = 3
ONE_HOUR_RUN_S = 15.0
ONE_HOUR_D0 = (0.35, 0.50, 0.70)
ONE_HOUR_PLATEAU_S = 12.0
ONE_HOUR_DYNAMIC_REPEATS = 2
# On the bench the panel curve collapses below a lamp power of about 0.19. At a base
# power of 0.59 the fraction 0.42 gives 0.25 (about 0.75 W), the fraction 0.3 gives 0.18.
ONE_HOUR_FRACTIONS = (1.0, 0.6, 0.42, 1.0)


# Panel B tilt that gave two power peaks on our rig. The presets use it by default; another rig
# passes its own angle (`plan_session(two_peak_angle=...)`).
TWO_PEAKS_ANGLE = 57

# Recall test: the light comes back to a level that was seen before, so a tracker
# that remembers its old peaks has a use for them. In dim light at 57 degrees the
# best peak needs a duty near 0.06 to 0.08, below the usual floor of 0.10.
RECALL_ID = "S4"
RECALL_FRACTIONS = (1.0, 0.6, 1.0, 0.6, 1.0)
RECALL_PLATEAU_S = 5.0
RECALL_REPEATS = 7
RECALL_ARMS = ("AEE", "AEE no memory", "PSO", "Scan&Track", "P&O")
RECALL_MIN_DUTY = 0.05


def angle_blocks(
    angles: tuple[int | None, ...],
    passes: int,
    *,
    duration_s: float = S2_DURATION_S,
    local_d0: tuple[float, ...] = (0.5,),
    local: tuple[str, ...] = _LOCAL,
    search: tuple[str, ...] = _GLOBAL,
) -> tuple[Block, ...]:
    """One block by passes for each panel B angle: S1 at 90 degrees, else S2.

    Every block has the same run time, so that the angles can be compared. The default
    is long enough for Fuzzy with the simulation tuning (about 24 s) to settle before
    the steady part. With more than one `local_d0`, the start duty of the local
    algorithms rotates from pass to pass."""
    if not 1 <= len(angles) <= ANGLES_MAX:
        raise ValueError(f"give 1 to {ANGLES_MAX} panel B angles")
    if not all(isinstance(a, int) and 0 <= a <= 90 for a in angles):
        raise ValueError("panel B angles must be integers from 0 to 90")
    if len(set(angles)) != len(angles):
        raise ValueError("panel B angles must be different from each other")
    if not 1 <= passes <= ANGLE_PASSES_MAX:
        raise ValueError(f"passes must be from 1 to {ANGLE_PASSES_MAX}")
    algorithms = (
        *(AlgoPlan(a, local_d0, passes, cycle_d0=len(local_d0) > 1) for a in local),
        *(AlgoPlan(a, (0.5,), passes, uses_seed=(a == "PSO")) for a in search),
    )
    return tuple(
        Block(
            angle,
            Scenario("S1", "Single peak, by passes", algorithms, duration_s, passes=passes)
            if angle == 90
            else Scenario("S2", "Multi peak, by passes", algorithms, duration_s, passes=passes),
        )
        for angle in angles
    )


def _one_hour_blocks(first_angle: int = 90) -> tuple[Block, ...]:
    static = angle_blocks(
        ONE_HOUR_ANGLES, ONE_HOUR_PASSES, duration_s=ONE_HOUR_RUN_S, local_d0=ONE_HOUR_D0
    )
    dynamic = Block(
        90,
        _dynamic_scenario(ONE_HOUR_PLATEAU_S, ONE_HOUR_DYNAMIC_REPEATS, ONE_HOUR_FRACTIONS),
    )
    # Both 90 degree blocks share one panel B position: static first, dynamic after it.
    at_90 = (static[0], dynamic)
    return (*at_90, *static[1:]) if first_angle == 90 else (*static[1:], *at_90)


# The comparison session: every tracker, in one measurement. With seven
# treatments, a Holm corrected pairwise Wilcoxon test can only reach 0.05 from
# 10 passes on; the 11th is a spare for one failed run. Adaptive P&O is a local
# tracker, so its start duty rotates too.
COMPARISON_LOCAL = ("P&O", "Adaptive P&O", "InCond", "Fuzzy")
COMPARISON_SEARCH = ("Scan&Track", "PSO", "AEE")
COMPARISON_PASSES = 11
COMPARISON_RUN_S = 15.0
COMPARISON_DYNAMIC_REPEATS = 3


def _recall_block() -> Block:
    scenario = _dynamic_scenario(
        RECALL_PLATEAU_S,
        RECALL_REPEATS,
        RECALL_FRACTIONS,
        RECALL_ARMS,
    )
    return Block(
        TWO_PEAKS_ANGLE,
        replace(scenario, id=RECALL_ID, title="Recall test", min_duty=RECALL_MIN_DUTY, rounds=True),
    )


# The control of the recall test: no light level comes back. AEE can still accept a
# peak remembered from another light, because its acceptance check passes in brighter light.
NEW_LEVELS_ID = "S5"
NEW_LEVELS_FRACTIONS = (1.0, 0.6, 0.8, 0.5, 0.7)
NEW_LEVELS_ARMS = ("AEE", "AEE no memory", "PSO", "Scan&Track")

# The new AEE against the frozen one, taking turns: static light and the recall test.
AEE_V2_ARMS = ("AEE v2", "AEE")


def _aee_v2_blocks() -> tuple[Block, ...]:
    static = angle_blocks(
        (TWO_PEAKS_ANGLE,),
        COMPARISON_PASSES,
        duration_s=COMPARISON_RUN_S,
        local=(),
        search=AEE_V2_ARMS,
    )
    recall = _recall_block()
    arms = _dynamic_scenario(RECALL_PLATEAU_S, RECALL_REPEATS, RECALL_FRACTIONS, AEE_V2_ARMS)
    scenario = replace(recall.scenario, algorithms=arms.algorithms)
    return (*static, replace(recall, scenario=scenario))


REPLICATION_PASSES = 8
REPLICATION_D0 = (0.12, 0.35, 0.50, 0.70)


def _new_levels_block() -> Block:
    scenario = _dynamic_scenario(
        RECALL_PLATEAU_S, RECALL_REPEATS, NEW_LEVELS_FRACTIONS, NEW_LEVELS_ARMS
    )
    return Block(
        TWO_PEAKS_ANGLE,
        replace(
            scenario,
            id=NEW_LEVELS_ID,
            title="New levels test",
            min_duty=RECALL_MIN_DUTY,
            rounds=True,
        ),
    )


def _comparison_blocks(first_angle: int = 90, recall: bool = False) -> tuple[Block, ...]:
    static = angle_blocks(
        ONE_HOUR_ANGLES,
        COMPARISON_PASSES,
        duration_s=COMPARISON_RUN_S,
        local_d0=ONE_HOUR_D0,
        local=COMPARISON_LOCAL,
        search=COMPARISON_SEARCH,
    )
    dynamic = _dynamic_scenario(
        ONE_HOUR_PLATEAU_S,
        COMPARISON_DYNAMIC_REPEATS,
        ONE_HOUR_FRACTIONS,
        (*COMPARISON_LOCAL, *COMPARISON_SEARCH),
    )
    # The changing light is measured at both angles: a memory of old peaks can
    # only matter when there is more than one peak. Each angle stays together.
    at = {s.b_angle: (s, Block(s.b_angle, dynamic)) for s in static}
    if recall:
        # While panel B is still at this angle, so it is tilted only once.
        at[TWO_PEAKS_ANGLE] = (*at[TWO_PEAKS_ANGLE], _recall_block())
    other = next(a for a in ONE_HOUR_ANGLES if a != first_angle)
    return (*at[first_angle], *at[other])


def _rehearsal_blocks(angle: int) -> tuple[Block, ...]:
    """Every tracker once, static and with a changing lamp, at one panel B angle.
    Run it before the comparison session: it finds a failing tracker in minutes."""
    static = angle_blocks(
        (angle,),
        1,
        duration_s=COMPARISON_RUN_S,
        local=COMPARISON_LOCAL,
        search=COMPARISON_SEARCH,
    )
    dynamic = _dynamic_scenario(
        ONE_HOUR_PLATEAU_S, 1, ONE_HOUR_FRACTIONS, (*COMPARISON_LOCAL, *COMPARISON_SEARCH)
    )
    return (*static, Block(angle, dynamic))


_PROTOCOLS = {
    p.id: p
    for p in (
        Protocol("single-panel", "Single panel", 1, SINGLE_SETUP, (Block(None, SCENARIO_S1),)),
        Protocol(
            "two-panel-static",
            "Two panels in series, static light",
            1,
            TWO_PANEL_SETUP,
            (Block(90, SCENARIO_S1), Block(45, SCENARIO_S2)),
        ),
        Protocol(
            "two-panel-dynamic",
            "Two panels in series, dynamic lamp",
            1,
            TWO_PANEL_SETUP,
            (Block(90, SCENARIO_S3),),
        ),
        Protocol(
            "two-panel-full",
            "Two panels in series, static and dynamic",
            1,
            TWO_PANEL_SETUP,
            (Block(90, SCENARIO_S1), Block(90, SCENARIO_S3), Block(45, SCENARIO_S2)),
        ),
        Protocol(
            "two-panel-static-passes",
            "Two panels in series, static light, by passes",
            1,
            TWO_PANEL_SETUP,
            (Block(90, SCENARIO_S1_PASSES), Block(45, SCENARIO_S2_PASSES)),
        ),
        Protocol(
            "two-panel-pilot-passes",
            "Two panels in series, pilot by passes (P&O only)",
            1,
            TWO_PANEL_SETUP,
            (Block(90, SCENARIO_PILOT_PASSES),),
        ),
        Protocol(
            "two-panel-angles-passes",
            "Two panels in series, all panel B angles, by passes",
            1,
            TWO_PANEL_SETUP,
            angle_blocks(ANGLES_DEFAULT, ANGLE_PASSES_DEFAULT),
            lamp={"power": BOARD_LAMP_POWER},
            by_angle=True,
        ),
        *(
            Protocol(
                protocol_id,
                f"Two panels in series, static and dynamic, in one hour, {angle} degrees first",
                1,
                TWO_PANEL_SETUP,
                _one_hour_blocks(angle),
                lamp={"power": BOARD_LAMP_POWER},
            )
            for protocol_id, angle in (("one-hour", 90), ("one-hour-two-peaks-first", 57))
        ),
        *(
            Protocol(
                protocol_id,
                f"Two panels in series, all seven trackers, {angle} degrees first",
                1,
                TWO_PANEL_SETUP,
                _comparison_blocks(angle),
                lamp={"power": BOARD_LAMP_POWER},
            )
            for protocol_id, angle in (("comparison", 90), ("comparison-two-peaks-first", 57))
        ),
        Protocol(
            "recall-new-levels",
            f"Two panels in series, new light levels only, panel B at {TWO_PEAKS_ANGLE} degrees",
            1,
            TWO_PANEL_SETUP,
            (_new_levels_block(),),
            lamp={"power": BOARD_LAMP_POWER},
        ),
        Protocol(
            "aee-v2",
            f"Two panels in series, AEE v2 against AEE, panel B at {TWO_PEAKS_ANGLE} degrees",
            1,
            TWO_PANEL_SETUP,
            _aee_v2_blocks(),
            lamp={"power": BOARD_LAMP_POWER},
        ),
        Protocol(
            "replication",
            "Two panels in series, AEE, PSO, Scan&Track and P&O by passes, panel B at 57 degrees",
            1,
            TWO_PANEL_SETUP,
            angle_blocks(
                (57,),
                REPLICATION_PASSES,
                duration_s=COMPARISON_RUN_S,
                local_d0=REPLICATION_D0,
                local=("P&O",),
                search=("AEE", "PSO", "Scan&Track"),
            ),
            lamp={"power": BOARD_LAMP_POWER},
        ),
        Protocol(
            "recall",
            f"Two panels in series, recall test only, panel B at {TWO_PEAKS_ANGLE} degrees",
            1,
            TWO_PANEL_SETUP,
            (_recall_block(),),
            lamp={"power": BOARD_LAMP_POWER},
        ),
        *(
            Protocol(
                protocol_id,
                f"Two panels in series, all seven trackers and recall test, {angle} degrees first",
                1,
                TWO_PANEL_SETUP,
                _comparison_blocks(angle, recall=True),
                lamp={"power": BOARD_LAMP_POWER},
            )
            for protocol_id, angle in (
                ("comparison-recall", 90),
                ("comparison-recall-two-peaks-first", 57),
            )
        ),
        *(
            Protocol(
                protocol_id,
                f"Rehearsal: each of the seven trackers once, panel B at {angle} degrees",
                1,
                TWO_PANEL_SETUP,
                _rehearsal_blocks(angle),
                lamp={"power": BOARD_LAMP_POWER},
            )
            for protocol_id, angle in (("rehearsal", 90), ("rehearsal-two-peaks", 57))
        ),
    )
}


# Ids from before the presets were named by condition. Saved sessions still hold them.
PROTOCOL_ALIASES = {
    "one-hour-57": "one-hour-two-peaks-first",
    "comparison-57": "comparison-two-peaks-first",
    "comparison-recall-57": "comparison-recall-two-peaks-first",
    "rehearsal-57": "rehearsal-two-peaks",
    "recall-new-57": "recall-new-levels",
    "replication-57": "replication",
    "aee-v2-57": "aee-v2",
}


def list_protocols() -> list[Protocol]:
    return list(_PROTOCOLS.values())


def get_protocol(protocol_id: str) -> Protocol:
    try:
        return _PROTOCOLS[PROTOCOL_ALIASES.get(protocol_id, protocol_id)]
    except KeyError:
        raise KeyError(
            f"unknown protocol {protocol_id!r}; known: {', '.join(_PROTOCOLS)}"
        ) from None


@dataclass(frozen=True)
class PlanItem:
    """One step of a plan. `name` is unique in the plan and safe as a record
    label. A run has `curve_ref`, the id of the sweep item it is graded against.

    In a plan by passes, a run also has `pass_no` (from 1) and
    `curve_ref_after`, the id of the sweep after its pass. The sweep that
    closes pass k has `pass_no` k. Other plans do not have these two fields."""

    id: str
    name: str
    kind: str
    block: str
    est_seconds: float
    text: str = ""
    algorithm: str | None = None
    algorithm_params: dict = field(default_factory=dict)
    initial_duty: float | None = None
    duration_s: float | None = None
    control_period_ms: float | None = None
    seed: int | None = None
    lamp: dict | None = None
    curve_ref: str | None = None
    # Dynamic run: plateaus of {start_s, duration_s, alpha_deg, power, curve_ref}.
    # The runner sends each alpha_deg to the dimmer at start_s.
    lamp_profile: tuple[dict, ...] | None = None
    pass_no: int | None = None
    curve_ref_after: str | None = None
    # Tilt of panel B in the block of this item. None for a single panel, and
    # in plans stored before this field existed.
    b_angle: int | None = None
    # Duty floor of a run. None keeps the floor of the server.
    min_duty: float | None = None

    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        # Left out when not set, so a plan without passes has the same JSON as
        # before and an older version of this code can still read it.
        for key in ("pass_no", "curve_ref_after", "b_angle", "min_duty"):
            if d[key] is None:
                del d[key]
        if self.lamp_profile is not None:
            d["lamp_profile"] = [dict(p) for p in self.lamp_profile]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> PlanItem:
        d = dict(d)
        if d.get("lamp_profile") is not None:
            d["lamp_profile"] = tuple(dict(p) for p in d["lamp_profile"])
        return cls(**d)


def lamp_on_seconds(item: PlanItem) -> float | None:
    """Lamp-on time of an item, or None when it does not use the lamp."""
    if item.lamp is None and not item.lamp_profile:
        return None
    return item.est_seconds - (RUN_OVERHEAD_S if item.kind == "run" else 0.0)


@dataclass(frozen=True)
class Plan:
    """The ordered measurements of one session. Same protocol and seed give the same plan."""

    protocol_id: str
    protocol_version: int
    seed: int
    items: tuple[PlanItem, ...]
    schema: int = PLAN_SCHEMA

    @property
    def total_estimated_seconds(self) -> float:
        return sum(i.est_seconds for i in self.items)

    @property
    def estimated_cooling_seconds(self) -> float:
        """Waiting for the dimmer to cool between lamp items (heat model, see heat.py)."""
        return estimate_cooling(
            (i.est_seconds, lamp_on_seconds(i)) for i in self.items if i.kind != "operator"
        )

    @property
    def total_with_cooling_seconds(self) -> float:
        return self.total_estimated_seconds + self.estimated_cooling_seconds

    def counts(self) -> dict[str, int]:
        return {k: sum(1 for i in self.items if i.kind == k) for k in ITEM_KINDS}

    def lamp_problems(self) -> list[str]:
        """Items whose lamp-on time is above the safe limit. Empty means OK."""
        out = []
        for i in self.items:
            if i.lamp is None:
                continue
            on = i.est_seconds - (RUN_OVERHEAD_S if i.kind == "run" else 0.0)
            on += LAMP_STEP_MARGIN_S
            if on > LAMP_STEP_MAX_ON_S + 1e-9:
                out.append(f"{i.id}: lamp on for {on:g} s, limit {LAMP_STEP_MAX_ON_S:g} s")
            # Each plateau opens a window as long as the rest of the run.
            for p in i.lamp_profile or ():
                window = (i.duration_s or 0.0) - p["start_s"] + LAMP_STEP_MARGIN_S
                if window > LAMP_STEP_MAX_ON_S + 1e-9:
                    out.append(
                        f"{i.id}: plateau at {p['start_s']:g} s needs a window of "
                        f"{window:g} s, limit {LAMP_STEP_MAX_ON_S:g} s"
                    )
        return out

    def to_dict(self) -> dict:
        return {
            "schema": self.schema,
            "protocol_id": self.protocol_id,
            "protocol_version": self.protocol_version,
            "seed": self.seed,
            "items": [i.to_dict() for i in self.items],
        }

    @classmethod
    def from_dict(cls, d: dict) -> Plan:
        if d.get("schema") != PLAN_SCHEMA:
            raise ValueError(f"unsupported plan schema {d.get('schema')!r}")
        return cls(
            protocol_id=d["protocol_id"],
            protocol_version=d["protocol_version"],
            seed=d["seed"],
            items=tuple(PlanItem.from_dict(i) for i in d["items"]),
        )


def algorithm_token(algorithm: str) -> str:
    """Short name of a tracker in a record label, for example `apo`."""
    short = {"p&o": "po", "adaptive p&o": "apo", "scan&track": "scan", "aee no memory": "aeenm"}
    algo = short.get(algorithm.lower(), algorithm.lower())
    return re.sub(r"[^a-z0-9]+", "", algo)


def run_label(algorithm: str, block: str, d0: float | None, repeat: int) -> str:
    """Readable, filesystem-safe label, for example `po-b45-d035-r2`."""
    algo = algorithm_token(algorithm)
    parts = [algo, block]
    if d0 is not None:
        parts.append(f"d{round(d0 * 100):03d}")
    parts.append(f"r{repeat}")
    label = "-".join(parts)
    if not _SAFE.fullmatch(label):
        raise ValueError(f"unsafe label {label!r}")
    return label


def _lamp_option(lamp: dict | None) -> dict | None:
    if lamp is None:
        return None
    levels = [k for k in ("alpha_deg", "power") if lamp.get(k) is not None]
    if len(levels) != 1:
        raise ValueError("lamp needs exactly one of alpha_deg and power")
    key = levels[0]
    value = lamp[key]
    warm = lamp.get("warmup_s", LAMP_WARMUP_DEFAULT_S)
    # The server accepts the closed ranges. A plan also refuses the OFF values
    # (alpha 180, power 0), because a lamp-on step with the lamp off is a mistake.
    if key == "alpha_deg" and not 0.0 <= value < 180.0:
        raise ValueError("lamp alpha_deg must be from 0 up to, not including, 180")
    if key == "power" and not 0.0 < value <= 1.0:
        raise ValueError("lamp power must be above 0 and at most 1")
    if not 0.0 <= warm <= LAMP_WARMUP_MAX_S:
        raise ValueError(f"lamp warmup_s must be from 0 to {LAMP_WARMUP_MAX_S:g}")
    return {key: value, "warmup_s": warm}


def _levels(lamp_opt: dict, fractions: tuple[float, ...]) -> list[dict]:
    """Lamp option for each fraction of the base lamp setting. Both the angle
    and the power fraction are stored. A fraction of 1 keeps the base angle."""
    if "alpha_deg" in lamp_opt:
        base_alpha = lamp_opt["alpha_deg"]
        base_power = lamp_power_fraction(base_alpha)
    else:
        base_power = lamp_opt["power"]
        base_alpha = alpha_for_power(base_power)
    out = []
    for f in fractions:
        try:
            alpha = base_alpha if f == 1.0 else alpha_for_power(f * base_power)
        except ValueError as e:
            raise ValueError(
                "lamp angle is too close to OFF (180 deg) to scale to a power fraction"
            ) from e
        level = {"alpha_deg": alpha, "warmup_s": lamp_opt["warmup_s"]}
        _lamp_option(level)
        out.append({"fraction": f, "alpha_deg": alpha, "power": f * base_power})
    return out


def _dynamic_block(
    sc: Scenario,
    bid: str,
    lamp_opt: dict,
    protocol: Protocol,
    rng: random.Random,
    seeds,
) -> list[PlanItem]:
    levels = _levels(lamp_opt, sc.profile_fractions or ())
    warm = lamp_opt["warmup_s"]

    def sweep(level: dict, when: str) -> PlanItem:
        tag = f"l{round(level['fraction'] * 100):03d}"
        return PlanItem(
            id=f"{bid}-sweep-{when}-{tag}",
            name=f"sweep-{bid}-{when}-{tag}",
            kind="sweep",
            block=bid,
            est_seconds=SWEEP_EST_S + warm,
            lamp={"alpha_deg": level["alpha_deg"], "warmup_s": warm},
        )

    distinct: dict[float, dict] = {}
    for lv in levels:
        distinct.setdefault(lv["fraction"], lv)
    before = {f: sweep(lv, "before") for f, lv in distinct.items()}
    profile = tuple(
        {
            "start_s": k * sc.plateau_s,
            "duration_s": sc.plateau_s,
            "alpha_deg": lv["alpha_deg"],
            "power": lv["power"],
            "curve_ref": before[lv["fraction"]].id,
        }
        for k, lv in enumerate(levels)
    )
    items = list(before.values())
    if sc.rounds:
        # A session that stops early keeps the same number of runs for every arm.
        runs = []
        for r in range(max(a.n_runs for a in sc.algorithms)):
            turn = [(a, a.d0[0], r + 1) for a in sc.algorithms if r < a.n_runs]
            rng.shuffle(turn)
            runs += turn
    else:
        runs = [(a, a.d0[0], r + 1) for a in sc.algorithms for r in range(a.n_runs)]
        rng.shuffle(runs)
    for k, (a, d0, rep) in enumerate(runs, 1):
        items.append(
            PlanItem(
                id=f"{bid}-run-{k:03d}",
                name=run_label(a.algorithm, bid, None, rep),
                kind="run",
                block=bid,
                est_seconds=sc.duration_s + warm + RUN_OVERHEAD_S,
                algorithm=a.algorithm,
                initial_duty=d0,
                duration_s=sc.duration_s,
                control_period_ms=protocol.control_period_ms,
                seed=next(seeds) if a.uses_seed else None,
                lamp={"alpha_deg": levels[0]["alpha_deg"], "warmup_s": warm},
                curve_ref=profile[0]["curve_ref"],
                lamp_profile=profile,
                min_duty=sc.min_duty,
            )
        )
    items.extend(sweep(lv, "after") for lv in distinct.values())
    return items


def _pass_block(
    sc: Scenario,
    bid: str,
    lamp_opt: dict | None,
    warm: float,
    protocol: Protocol,
    rng: random.Random,
    seeds,
    sweep,
) -> list[PlanItem]:
    """Randomized complete blocks: a sweep, then for each pass one run of each
    treatment in random order and a sweep. One shuffle for each pass is the
    only draw from `rng`."""
    # The start duty goes in the name only when the algorithm has more than one.
    duties: dict[str, set[float]] = {}
    for a in sc.algorithms:
        duties.setdefault(a.algorithm, set()).update(a.d0)
    before = sweep(bid, "before")
    items = [before]
    k = 0
    for p in range(1, sc.passes + 1):
        after = replace(sweep(bid, f"after-r{p}"), pass_no=p)
        runs = sc.treatments(p)
        rng.shuffle(runs)
        for a, d0 in runs:
            k += 1
            items.append(
                PlanItem(
                    id=f"{bid}-run-{k:03d}",
                    name=run_label(
                        a.algorithm, bid, d0 if len(duties[a.algorithm]) > 1 else None, p
                    ),
                    kind="run",
                    block=bid,
                    est_seconds=sc.duration_s + warm + RUN_OVERHEAD_S,
                    algorithm=a.algorithm,
                    initial_duty=d0,
                    duration_s=sc.duration_s,
                    control_period_ms=protocol.control_period_ms,
                    seed=next(seeds) if a.uses_seed else None,
                    lamp=lamp_opt,
                    curve_ref=before.id,
                    pass_no=p,
                    curve_ref_after=after.id,
                )
            )
        items.append(after)
        before = after
    return items


def _two_peak_angles(protocol: Protocol, angle: int) -> tuple[int | None, ...]:
    """Block angles of a fixed preset with `angle` in place of our two-peak tilt."""
    if protocol.by_angle or all(b.b_angle != TWO_PEAKS_ANGLE for b in protocol.blocks):
        raise ValueError("this protocol takes no two-peak angle")
    if not (isinstance(angle, int) and 0 <= angle < 90):
        raise ValueError("the two-peak angle must be an integer from 0 to 89")
    return tuple(angle if b.b_angle == TWO_PEAKS_ANGLE else b.b_angle for b in protocol.blocks)


def session_title(protocol: Protocol, two_peak_angle: int | None = None) -> str:
    """Title of a session of `protocol`, with the real tilt of panel B."""
    if two_peak_angle is None or two_peak_angle == TWO_PEAKS_ANGLE:
        return protocol.title
    old, new = f"{TWO_PEAKS_ANGLE} degrees", f"{two_peak_angle} degrees"
    if old in protocol.title:
        return protocol.title.replace(old, new)
    return f"{protocol.title}, two peaks at {new}"


def plan_session(
    protocol: Protocol,
    *,
    seed: int,
    b_angles: tuple[int | None, ...] | None = None,
    lamp: dict | None = None,
    passes: int | None = None,
    positions: list[dict] | None = None,
    two_peak_angle: int | None = None,
) -> Plan:
    """Turn a protocol into an ordered plan. `b_angles` replaces the angle of
    each block, in order. The run order inside a block, or inside each pass
    of a scenario by passes, comes from `seed`.

    A protocol `by_angle` has one block for each value of `b_angles`, and
    only it accepts `passes`. `positions` only names the angles in the operator
    steps. `two_peak_angle` is the tilt of panel B on this rig, for the two-peak
    blocks of a fixed preset."""
    if two_peak_angle is not None:
        if b_angles is not None:
            raise ValueError("give b_angles or two_peak_angle, not both")
        b_angles = _two_peak_angles(protocol, two_peak_angle)
    if protocol.by_angle:
        blocks = angle_blocks(
            ANGLES_DEFAULT if b_angles is None else b_angles,
            ANGLE_PASSES_DEFAULT if passes is None else passes,
        )
        protocol = replace(protocol, blocks=blocks)
        b_angles = None
    elif passes is not None:
        raise ValueError("this protocol has a fixed number of passes")
    if b_angles is not None and len(b_angles) != len(protocol.blocks):
        raise ValueError(f"b_angles needs {len(protocol.blocks)} values")
    lamp_opt = _lamp_option(lamp if lamp is not None else protocol.lamp)
    if protocol.needs_lamp and lamp_opt is None:
        raise ValueError("this protocol has a dynamic lamp scenario and needs a lamp")
    warm = lamp_opt["warmup_s"] if lamp_opt else 0.0
    rng = random.Random(seed)
    # A separate stream, so the PSO seeds do not depend on the run order draws.
    # All seeds of a plan are distinct.
    seeds = iter(random.Random(f"{seed}-pso").sample(range(1, 2**31), 500))
    items: list[PlanItem] = []

    def sweep(block: str, when: str) -> PlanItem:
        return PlanItem(
            id=f"{block}-sweep-{when}",
            name=f"sweep-{block}-{when}",
            kind="sweep",
            block=block,
            est_seconds=SWEEP_EST_S + warm,
            lamp=lamp_opt,
        )

    prev_angle: int | None = None
    several_dynamic = sum(b.scenario.dynamic for b in protocol.blocks) > 1
    for n, blk in enumerate(protocol.blocks):
        angle = b_angles[n] if b_angles is not None else blk.b_angle
        dyn = blk.scenario.dynamic
        if blk.scenario.id == RECALL_ID:
            # Never `dyn`: the reports group by block and must keep it apart.
            bid = f"rec{angle}"  # short: record labels have a length limit
        elif blk.scenario.id == NEW_LEVELS_ID:
            bid = f"new{angle}"
        elif dyn:
            # Two changing light blocks need their own item names.
            bid = f"dyn{angle}" if several_dynamic else "dyn"
        else:
            bid = "single" if angle is None else f"b{angle}"
        # The operator is asked only when the angle changes.
        if angle is not None and angle != prev_angle:
            items.append(
                PlanItem(
                    id=f"b{angle}-operator",
                    name=f"operator-b{angle}",
                    kind="operator",
                    block=bid,
                    est_seconds=OPERATOR_EST_S,
                    text=f"Set panel B to {angle_text(angle, positions)}, "
                    "then press Continue. The lamp is off.",
                )
            )
        prev_angle = angle
        first = len(items)
        if dyn:
            items.extend(_dynamic_block(blk.scenario, bid, lamp_opt, protocol, rng, seeds))
            items[first:] = [replace(i, b_angle=angle) for i in items[first:]]
            continue
        if blk.scenario.passes:
            items.extend(
                _pass_block(blk.scenario, bid, lamp_opt, warm, protocol, rng, seeds, sweep)
            )
            items[first:] = [replace(i, b_angle=angle) for i in items[first:]]
            continue
        before = sweep(bid, "before")
        items.append(before)
        runs = []
        for a in blk.scenario.algorithms:
            for r in range(a.n_runs):
                if a.cycle_d0:
                    runs.append((a, a.d0[(r + a.d0_offset) % len(a.d0)], r + 1))
                else:
                    runs.append((a, a.d0[r // a.repeats], r % a.repeats + 1))
        rng.shuffle(runs)
        for k, (a, d0, rep) in enumerate(runs, 1):
            items.append(
                PlanItem(
                    id=f"{bid}-run-{k:03d}",
                    name=run_label(a.algorithm, bid, d0 if len(a.d0) > 1 else None, rep),
                    kind="run",
                    block=bid,
                    est_seconds=blk.scenario.duration_s + warm + RUN_OVERHEAD_S,
                    algorithm=a.algorithm,
                    initial_duty=d0,
                    duration_s=blk.scenario.duration_s,
                    control_period_ms=protocol.control_period_ms,
                    seed=next(seeds) if a.uses_seed else None,
                    lamp=lamp_opt,
                    curve_ref=before.id,
                )
            )
        items.append(sweep(bid, "after"))
        items[first:] = [replace(i, b_angle=angle) for i in items[first:]]

    names = [i.name for i in items]
    if len(set(names)) != len(names):
        raise ValueError("plan names are not unique")
    plan = Plan(protocol.id, protocol.version, seed, tuple(items))
    # A plan that the server would refuse must not exist.
    problems = plan.lamp_problems()
    if problems:
        raise ValueError("lamp limits: " + "; ".join(problems))
    return plan


__all__ = [
    "CHECK_KEYS",
    "SETUP_FACT_KEYS",
    "SETUP_KINDS",
    "LAMP_STEP_MAX_ON_S",
    "PROTOCOL_ALIASES",
    "AlgoPlan",
    "Block",
    "Plan",
    "PlanItem",
    "Protocol",
    "Scenario",
    "SetupItem",
    "get_protocol",
    "list_protocols",
    "plan_session",
    "run_label",
    "session_title",
]
