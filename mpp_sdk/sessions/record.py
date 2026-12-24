"""One bench session: a filled-in copy of a checklist template,
tracked from setup to teardown, with its curves and runs linked in rather
than copied.

Plain stdlib only (no numpy) - mirrors mpp_sdk/curves/record.py's and
mpp_sdk/runs/record.py's own reasoning: this module must stay importable
anywhere, including off a fresh checkout with none of the optional extras
installed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ..curves.record import (
    now_utc,  # re-exported below, not duplicated
    optional_distance_cm,
)

_SCHEMA = 1

STEP_KINDS = ("check", "number", "text", "curve", "run")
"""What a step asks for. `check`: done or not, no value. `number`: a
value with a `unit` (a meter reading, a percentage). `text`: free text.
`curve` / `run`: the step expects one or more linked curves/runs (see
`SessionStep.curve_ids`/`run_ids`) - the panel-label numbers or a meter
reading are `number` steps even though a curve or run informs them; only
a step whose whole point is "capture and attach this" is `curve`/`run`."""

MAX_REPEATS = 20
"""Upper bound on a step's `repeats`, well below the 100 linked ids a
step may hold."""

STEP_STATUSES = ("todo", "done", "failed", "skipped")
"""A step's progress. Distinct from `kind`: a `check` step is `done` once
verified, not because it holds a value - status is the one field every
kind shares."""


@dataclass(frozen=True)
class SessionStep:
    """One checklist item, filled in from a `mpp_sdk.sessions.templates.
    TemplateStep`. `curve_ids`/`run_ids` are ids as served by
    `/api/curves`/`/api/runs` (filename stems) - a session never copies
    curve or run data, it links to it, so a linked item stays exactly as
    fresh (or as deleted) as the library entry it points at."""

    id: str
    section: str
    title: str
    instructions: str
    kind: str
    status: str = "todo"
    # float for a `number` step, str for `text`, unused (None) for
    # `check`/`curve`/`run` - not enforced against `kind` here, the same
    # way CurveRecord doesn't enforce `measurement` against a fixed enum
    # (see MEASUREMENT_KINDS's docstring): a hand-edited session file must
    # not become unreadable over a value that no longer matches its kind.
    value: float | str | None = None
    unit: str | None = None
    notes: str = field(default="")
    curve_ids: tuple[str, ...] = field(default_factory=tuple)
    run_ids: tuple[str, ...] = field(default_factory=tuple)
    # Copied from the template: how many curves or runs to link. The
    # reader computes the median and spread over the linked items.
    repeats: int = 1

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "section": self.section,
            "title": self.title,
            "instructions": self.instructions,
            "kind": self.kind,
            "status": self.status,
            "value": self.value,
            "unit": self.unit,
            "notes": self.notes,
            "curve_ids": list(self.curve_ids),
            "run_ids": list(self.run_ids),
            "repeats": self.repeats,
        }

    @classmethod
    def from_dict(cls, d: dict) -> SessionStep:
        return cls(
            id=d["id"],
            section=d["section"],
            title=d["title"],
            instructions=d["instructions"],
            kind=d["kind"],
            status=d.get("status", "todo"),
            value=d.get("value"),
            unit=d.get("unit"),
            notes=d.get("notes", ""),
            curve_ids=tuple(d.get("curve_ids", ())),
            run_ids=tuple(d.get("run_ids", ())),
            repeats=d.get("repeats", 1),
        )


@dataclass(frozen=True)
class OpenQuestion:
    """One unresolved question carried on the session, e.g. "how do we
    record panel temperature" - answered in place, not closed and
    forgotten, so the answer travels with the session it came from."""

    id: str
    text: str
    answer: str = field(default="")

    def to_dict(self) -> dict:
        return {"id": self.id, "text": self.text, "answer": self.answer}

    @classmethod
    def from_dict(cls, d: dict) -> OpenQuestion:
        return cls(id=d["id"], text=d["text"], answer=d.get("answer", ""))


@dataclass(frozen=True)
class SessionRecord:
    """One bench session. Unlike `CurveRecord`/`RunRecord`, this carries
    its own `id`: a session is mutable (edited step by step over a
    session, via PATCH), so its id has to be stable and known up front
    for a client to keep referring to the same session - it is not, as
    for curves/runs, just the filename stem an API layer derives on read.
    `mpp_sdk.sessions.library.save` mints it once, at creation."""

    id: str
    title: str
    template_id: str
    template_version: int
    setup: str
    created_at: datetime
    updated_at: datetime
    fields: dict[str, str]
    steps: tuple[SessionStep, ...]
    open_questions: tuple[OpenQuestion, ...] = field(default_factory=tuple)
    # The measurement protocol and its plan (`Plan.to_dict()`), set only for a
    # guided session. Old files have neither.
    protocol_id: str | None = None
    plan: dict | None = None
    # Progress of an automatic session: item id -> {status, curve_id | run_id,
    # started_at, finished_at, error}. Empty for old files.
    results: dict = field(default_factory=dict)
    # Lamp-to-panel distance of this setup, copied to the curves of the session.
    distance_cm: float | None = None
    # A dimmed campaign: its reference curves are saved as "dimmed".
    dimmed: bool = False
    # Mount positions ({name, angle}) at the start of the session. Old files
    # have none.
    positions: list | None = None

    @property
    def n_steps(self) -> int:
        return len(self.steps)

    @property
    def n_done(self) -> int:
        return sum(1 for s in self.steps if s.status == "done")

    @property
    def n_failed(self) -> int:
        return sum(1 for s in self.steps if s.status == "failed")

    def to_dict(self) -> dict:
        extra: dict = {}
        if self.protocol_id is not None:
            extra["protocol_id"] = self.protocol_id
        if self.plan is not None:
            extra["plan"] = self.plan
        if self.results:
            extra["results"] = self.results
        if self.distance_cm is not None:
            extra["distance_cm"] = self.distance_cm
        if self.dimmed:
            extra["dimmed"] = True
        if self.positions:
            extra["positions"] = [dict(p) for p in self.positions]
        return {
            **extra,
            "schema": _SCHEMA,
            "id": self.id,
            "title": self.title,
            "template_id": self.template_id,
            "template_version": self.template_version,
            "setup": self.setup,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "fields": dict(self.fields),
            "steps": [s.to_dict() for s in self.steps],
            "open_questions": [q.to_dict() for q in self.open_questions],
        }

    @classmethod
    def from_dict(cls, d: dict) -> SessionRecord:
        schema = d.get("schema")
        if schema != _SCHEMA:
            raise ValueError(f"unsupported session record schema {schema!r}, expected {_SCHEMA}")
        try:
            return cls(
                id=d["id"],
                title=d["title"],
                template_id=d["template_id"],
                template_version=d["template_version"],
                setup=d["setup"],
                created_at=datetime.fromisoformat(d["created_at"]),
                updated_at=datetime.fromisoformat(d["updated_at"]),
                fields=dict(d.get("fields", {})),
                steps=tuple(SessionStep.from_dict(s) for s in d["steps"]),
                open_questions=tuple(
                    OpenQuestion.from_dict(q) for q in d.get("open_questions", ())
                ),
                protocol_id=d.get("protocol_id"),
                plan=d.get("plan"),
                results=dict(d.get("results") or {}),
                distance_cm=optional_distance_cm(d.get("distance_cm")),
                dimmed=bool(d.get("dimmed", False)),
                positions=d.get("positions"),
            )
        except KeyError as exc:
            raise ValueError(f"session record missing field {exc.args[0]!r}") from exc
        except (TypeError, ValueError) as exc:
            raise ValueError(f"session record has an invalid field: {exc}") from exc


__all__ = [
    "SessionRecord",
    "SessionStep",
    "OpenQuestion",
    "STEP_KINDS",
    "STEP_STATUSES",
    "now_utc",
]
