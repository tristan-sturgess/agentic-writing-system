"""Pydantic models for the flat Story Bible document and its records."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Annotated, Any, Literal, overload

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag
from pydantic.functional_validators import AfterValidator

SCHEMA_VERSION = 1

RecordKind = Literal["entity", "property", "assertion", "event", "unit", "arc"]

_FORBID = ConfigDict(extra="forbid")

_DATE_ONLY_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DATETIME_MIN_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$")
_DATETIME_SEC_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})$")


def _validate_story_timestamp(value: str) -> str:
    year: int
    if match := _DATE_ONLY_RE.match(value):
        year = int(match.group(1))
        month = int(match.group(2))
        day = int(match.group(3))
        if not 1 <= year <= 9999:
            msg = "year must be between 0001 and 9999"
            raise ValueError(msg)
        date(year, month, day)
        return value
    if match := _DATETIME_MIN_RE.match(value):
        year = int(match.group(1))
        if not 1 <= year <= 9999:
            msg = "year must be between 0001 and 9999"
            raise ValueError(msg)
        datetime.strptime(value, "%Y-%m-%dT%H:%M")
        return value
    if match := _DATETIME_SEC_RE.match(value):
        year = int(match.group(1))
        if not 1 <= year <= 9999:
            msg = "year must be between 0001 and 9999"
            raise ValueError(msg)
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%S")
        return value
    msg = (
        "timestamp must be YYYY-MM-DD, YYYY-MM-DDTHH:MM, or YYYY-MM-DDTHH:MM:SS "
        "with no time zone"
    )
    raise ValueError(msg)


StoryTimestamp = Annotated[str, AfterValidator(_validate_story_timestamp)]


def timestamp_value(timestamp: str) -> datetime:
    """The moment a story timestamp names. A date alone is the start of that day."""
    return datetime.fromisoformat(timestamp)


class TimestampPoint(BaseModel):
    model_config = _FORBID

    timestamp: StoryTimestamp = Field(
        description=(
            "A story-time timestamp: YYYY-MM-DD, YYYY-MM-DDTHH:MM, or "
            "YYYY-MM-DDTHH:MM:SS, with no time zone. A date alone is the start "
            "of that day."
        )
    )


class EventPoint(BaseModel):
    model_config = _FORBID

    event_id: str = Field(description="The Event this time point names.")
    edge: Literal["start", "end"] | None = Field(
        default=None,
        description=(
            "Which end of that Event is meant, start or end. Left out, the "
            "place the point sits decides. An at span that names an Event "
            "must give one."
        ),
    )


def _time_point_shape(value: Any) -> str | None:
    """Which shape a time point is, from the one key it carries.

    Validating only that shape gives one error for one mistake. A plain union
    would try both shapes and report the failures of each.
    """
    if isinstance(value, TimestampPoint):
        return "timestamp"
    if isinstance(value, EventPoint):
        return "event_id"
    if isinstance(value, dict):
        keys = [key for key in ("timestamp", "event_id") if key in value]
        if len(keys) == 1:
            return keys[0]
    return None


TimePoint = Annotated[
    Annotated[TimestampPoint, Tag("timestamp")]
    | Annotated[EventPoint, Tag("event_id")],
    Discriminator(
        _time_point_shape,
        custom_error_type="time_point_shape",
        custom_error_message="A time point has exactly one of timestamp or event_id",
    ),
]


class AtSpan(BaseModel):
    model_config = _FORBID

    kind: Literal["at"] = Field(
        default="at",
        description=(
            "Known at one time point. It says nothing about any other point, "
            "including the stretch between two at spans."
        ),
    )
    at: TimePoint = Field(description="The time point the claim or Event is known at.")


class RangeSpan(BaseModel):
    model_config = _FORBID

    kind: Literal["range"] = Field(
        default="range",
        description=(
            "Known across a period. Either bound may be absent. A missing "
            "bound means that bound is unknown."
        ),
    )
    start: TimePoint | None = Field(
        default=None,
        description="When the period begins. Absent means that bound was not recorded.",
    )
    end: TimePoint | None = Field(
        default=None,
        description=(
            "When the period ends. Absent means that bound was not recorded. "
            "On a statement, an absent end means the claim still applies after "
            "it starts."
        ),
    )


class AfterSpan(BaseModel):
    model_config = _FORBID

    kind: Literal["after"] = Field(
        default="after",
        description=(
            "Only on an Event. The Event does not start before this point. "
            "The span gives no time."
        ),
    )
    after: TimePoint = Field(
        description=(
            "The point the Event does not start before. With no edge, a point "
            "that names an Event means that Event's end."
        )
    )


class BeforeSpan(BaseModel):
    model_config = _FORBID

    kind: Literal["before"] = Field(
        default="before",
        description=(
            "Only on an Event. The Event does not end after this point. "
            "The span gives no time."
        ),
    )
    before: TimePoint = Field(
        description=(
            "The point the Event does not end after. With no edge, a point "
            "that names an Event means that Event's start."
        )
    )


Span = Annotated[
    AtSpan | RangeSpan | AfterSpan | BeforeSpan,
    Field(discriminator="kind"),
]


def _validate_record_id(value: str) -> str:
    if not value:
        msg = "id must be non-empty"
        raise ValueError(msg)
    if any(ch.isspace() for ch in value):
        msg = "id must not contain whitespace"
        raise ValueError(msg)
    if value.startswith("@"):
        msg = "id must not start with @"
        raise ValueError(msg)
    return value


RecordId = Annotated[str, AfterValidator(_validate_record_id)]


class _RecordBase(BaseModel):
    model_config = _FORBID


# --- Entity -----------------------------------------------------------------


class EntityFields(_RecordBase):
    name: str = Field(description="Display name. Renaming does not change the id.")
    notes: str = Field(
        default="",
        description=(
            "Free text. Notes can stay prose. They do not have to be split "
            "into Properties."
        ),
    )


class Entity(EntityFields):
    id: RecordId = Field(
        description="Stable id, minted once from the name and then frozen."
    )


class EntityPatch(_RecordBase):
    name: str = Field(
        default="",
        description="Display name. Renaming does not change the id.",
    )
    notes: str = Field(
        default="",
        description=(
            "Free text. Notes can stay prose. They do not have to be split "
            "into Properties."
        ),
    )


# --- Property ---------------------------------------------------------------


class PropertyFields(_RecordBase):
    entity_id: str = Field(description="The Entity that owns this Property.")
    statement: str = Field(
        description=(
            "The claim, in natural language. It does not use a fixed vocabulary."
        )
    )
    when: list[Span] = Field(
        default_factory=list,
        description=(
            "When the claim is known to hold. Empty means no time was recorded, "
            "which is how a standing claim is stored."
        ),
    )
    caused_by: str | None = Field(
        default=None,
        description=(
            "The Event that brought the claim about, if there is one. It says "
            "why the claim changed, not when it holds."
        ),
    )


class Property(PropertyFields):
    id: RecordId = Field(
        description="Stable id, minted once from the statement and then frozen."
    )


class PropertyPatch(_RecordBase):
    entity_id: str = Field(
        default="", description="The Entity that owns this Property."
    )
    statement: str = Field(
        default="",
        description=(
            "The claim, in natural language. It does not use a fixed vocabulary."
        ),
    )
    when: list[Span] = Field(
        default_factory=list,
        description=(
            "When the claim is known to hold. Empty means no time was recorded, "
            "which is how a standing claim is stored."
        ),
    )
    caused_by: str | None = Field(
        default=None,
        description=(
            "The Event that brought the claim about, if there is one. It says "
            "why the claim changed, not when it holds."
        ),
    )


# --- Assertion --------------------------------------------------------------


class AssertionFields(_RecordBase):
    entity_ids: list[str] = Field(
        default_factory=list,
        description="Entities in the relationship.",
    )
    event_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Events in the relationship. A causal claim between two Events "
            "names them here."
        ),
    )
    arc_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Arcs in the relationship. An Assertion that names an Arc says "
            "what that Arc is about."
        ),
    )
    statement: str = Field(
        description="The claim. One independently meaningful relationship."
    )
    when: list[Span] = Field(
        default_factory=list,
        description=(
            "When the claim is known to hold. The same span list as on a Property."
        ),
    )
    caused_by: str | None = Field(
        default=None,
        description="The Event that brought the claim about, if there is one.",
    )


class Assertion(AssertionFields):
    id: RecordId = Field(
        description="Stable id, minted once from the statement and then frozen."
    )


class AssertionPatch(_RecordBase):
    entity_ids: list[str] = Field(
        default_factory=list,
        description="Entities in the relationship.",
    )
    event_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Events in the relationship. A causal claim between two Events "
            "names them here."
        ),
    )
    arc_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Arcs in the relationship. An Assertion that names an Arc says "
            "what that Arc is about."
        ),
    )
    statement: str = Field(
        default="",
        description="The claim. One independently meaningful relationship.",
    )
    when: list[Span] = Field(
        default_factory=list,
        description=(
            "When the claim is known to hold. The same span list as on a Property."
        ),
    )
    caused_by: str | None = Field(
        default=None,
        description="The Event that brought the claim about, if there is one.",
    )


# --- Event ------------------------------------------------------------------


class EventFields(_RecordBase):
    title: str = Field(description="Short name.")
    description: str = Field(default="", description="What happens.")
    entity_ids: list[str] = Field(
        default_factory=list,
        description="Entities that take part, including places.",
    )
    when: list[Span] = Field(
        default_factory=list,
        description=(
            "When the Event occurs. The same span list as on a Property, and "
            "on an Event it may also hold order spans. Empty means its time "
            "is unspecified."
        ),
    )


class Event(EventFields):
    id: RecordId = Field(
        description="Stable id, minted once from the title and then frozen."
    )


class EventPatch(_RecordBase):
    title: str = Field(default="", description="Short name.")
    description: str = Field(default="", description="What happens.")
    entity_ids: list[str] = Field(
        default_factory=list,
        description="Entities that take part, including places.",
    )
    when: list[Span] = Field(
        default_factory=list,
        description=(
            "When the Event occurs. The same span list as on a Property, and "
            "on an Event it may also hold order spans. Empty means its time "
            "is unspecified."
        ),
    )


# --- Narrative unit ---------------------------------------------------------


_BRIEF = (
    "Why this unit is here, what should land, and the contract for its prose: "
    "what must happen, what must not happen, and what must not change. When "
    "the telling differs from the story, it also says whose point of view, "
    "what to push, and what to hold back. Empty when the unit has none."
)
_UNIT_TYPE = (
    "scene, section, or empty. Empty is an ordinary unit, such as an act or "
    "a chapter. A section is one part of a scene."
)


class NarrativeUnitFields(_RecordBase):
    title: str = Field(description="Short name.")
    type: Literal["", "scene", "section"] = Field(default="", description=_UNIT_TYPE)
    summary: str = Field(default="", description="What this unit presents.")
    notes: str = Field(default="", description="Planning notes.")
    brief: str = Field(default="", description=_BRIEF)
    child_ids: list[str] = Field(
        default_factory=list,
        description="The Narrative Units inside this one, in reading order.",
    )
    subject_ids: list[str] = Field(
        default_factory=list,
        description=(
            "What this unit depicts: Entity, Event, and Arc ids. The set is unordered."
        ),
    )
    prose: str = Field(
        default="",
        description=(
            "The text of this unit. Empty until the writer or a scene run writes it."
        ),
    )


class NarrativeUnit(NarrativeUnitFields):
    id: RecordId = Field(
        description="Stable id, minted once from the title and then frozen."
    )


class NarrativeUnitPatch(_RecordBase):
    title: str = Field(default="", description="Short name.")
    type: Literal["", "scene", "section"] = Field(default="", description=_UNIT_TYPE)
    summary: str = Field(default="", description="What this unit presents.")
    notes: str = Field(default="", description="Planning notes.")
    brief: str = Field(default="", description=_BRIEF)
    child_ids: list[str] = Field(
        default_factory=list,
        description="The Narrative Units inside this one, in reading order.",
    )
    subject_ids: list[str] = Field(
        default_factory=list,
        description=(
            "What this unit depicts: Entity, Event, and Arc ids. The set is unordered."
        ),
    )
    prose: str = Field(
        default="",
        description=(
            "The text of this unit. Empty until the writer or a scene run writes it."
        ),
    )


# --- Arc --------------------------------------------------------------------


class ArcFields(_RecordBase):
    title: str = Field(description="Short name.")
    description: str = Field(
        default="",
        description=(
            "What the thread does and what it is about, in prose. Who or what "
            "it is about is an Assertion, not this text."
        ),
    )
    event_ids: list[str] = Field(
        default_factory=list,
        description=(
            "The Events that make up the thread. List order is the thread's "
            "own order, which may differ from story time. An Event is listed once."
        ),
    )


class Arc(ArcFields):
    id: RecordId = Field(
        description="Stable id, minted once from the title and then frozen."
    )


class ArcPatch(_RecordBase):
    title: str = Field(default="", description="Short name.")
    description: str = Field(
        default="",
        description=(
            "What the thread does and what it is about, in prose. Who or what "
            "it is about is an Assertion, not this text."
        ),
    )
    event_ids: list[str] = Field(
        default_factory=list,
        description=(
            "The Events that make up the thread. List order is the thread's "
            "own order, which may differ from story time. An Event is listed once."
        ),
    )


Record = Entity | Property | Assertion | Event | NarrativeUnit | Arc


@overload
def apply_patch(record: Entity, patch: EntityPatch) -> Entity: ...


@overload
def apply_patch(record: Property, patch: PropertyPatch) -> Property: ...


@overload
def apply_patch(record: Assertion, patch: AssertionPatch) -> Assertion: ...


@overload
def apply_patch(record: Event, patch: EventPatch) -> Event: ...


@overload
def apply_patch(record: NarrativeUnit, patch: NarrativeUnitPatch) -> NarrativeUnit: ...


@overload
def apply_patch(record: Arc, patch: ArcPatch) -> Arc: ...


def apply_patch(
    record: Entity | Property | Assertion | Event | NarrativeUnit | Arc,
    patch: EntityPatch
    | PropertyPatch
    | AssertionPatch
    | EventPatch
    | NarrativeUnitPatch
    | ArcPatch,
) -> Entity | Property | Assertion | Event | NarrativeUnit | Arc:
    """Return a copy of `record`; only fields set on `patch` are replaced."""
    updates = {name: getattr(patch, name) for name in patch.model_fields_set}
    return record.model_copy(update=updates)


# --- Story document ---------------------------------------------------------


class StoryFields(_RecordBase):
    title: str = Field(default="", description="The name of the work.")
    description: str = Field(default="", description="A short account of the project.")
    premise: str = Field(default="", description="What the story is about.")
    tone: str = Field(default="", description="The intended feeling.")
    themes: str = Field(default="", description="The ideas the story is turning over.")
    writing_style: str = Field(
        default="",
        description="How the prose should sound, once prose exists.",
    )
    unit_ids: list[str] = Field(
        default_factory=list,
        description="The top-level Narrative Units in reading order.",
    )


class StoryPatch(_RecordBase):
    title: str = Field(default="", description="The name of the work.")
    description: str = Field(default="", description="A short account of the project.")
    premise: str = Field(default="", description="What the story is about.")
    tone: str = Field(default="", description="The intended feeling.")
    themes: str = Field(default="", description="The ideas the story is turning over.")
    writing_style: str = Field(
        default="",
        description="How the prose should sound, once prose exists.",
    )
    unit_ids: list[str] = Field(
        default_factory=list,
        description="The top-level Narrative Units in reading order.",
    )


class StoryDocument(StoryFields):
    model_config = _FORBID

    schema_version: int = Field(
        default=SCHEMA_VERSION,
        description="The version of this document shape. 1.",
    )
    entities: list[Entity] = Field(
        default_factory=list,
        description="The story's Entities, in the order they were created.",
    )
    properties: list[Property] = Field(
        default_factory=list,
        description=(
            "The story's Properties, in the order they were created. A "
            "Property carries its entity_id. It is not nested under its Entity."
        ),
    )
    assertions: list[Assertion] = Field(
        default_factory=list,
        description="The story's Assertions, in the order they were created.",
    )
    events: list[Event] = Field(
        default_factory=list,
        description="The story's Events, in the order they were created.",
    )
    units: list[NarrativeUnit] = Field(
        default_factory=list,
        description="The story's Narrative Units, in the order they were created.",
    )
    arcs: list[Arc] = Field(
        default_factory=list,
        description="The story's Arcs, in the order they were created.",
    )


RecordModel = (
    type[Entity]
    | type[Property]
    | type[Assertion]
    | type[Event]
    | type[NarrativeUnit]
    | type[Arc]
)

RECORD_MODELS: dict[RecordKind, RecordModel] = {
    "entity": Entity,
    "property": Property,
    "assertion": Assertion,
    "event": Event,
    "unit": NarrativeUnit,
    "arc": Arc,
}

FIELDS_MODELS: dict[
    RecordKind,
    type[EntityFields]
    | type[PropertyFields]
    | type[AssertionFields]
    | type[EventFields]
    | type[NarrativeUnitFields]
    | type[ArcFields],
] = {
    "entity": EntityFields,
    "property": PropertyFields,
    "assertion": AssertionFields,
    "event": EventFields,
    "unit": NarrativeUnitFields,
    "arc": ArcFields,
}

PATCH_MODELS: dict[
    RecordKind,
    type[EntityPatch]
    | type[PropertyPatch]
    | type[AssertionPatch]
    | type[EventPatch]
    | type[NarrativeUnitPatch]
    | type[ArcPatch],
] = {
    "entity": EntityPatch,
    "property": PropertyPatch,
    "assertion": AssertionPatch,
    "event": EventPatch,
    "unit": NarrativeUnitPatch,
    "arc": ArcPatch,
}

ID_PREFIXES: dict[RecordKind, str] = {
    "entity": "entity_",
    "property": "prop_",
    "assertion": "assertion_",
    "event": "event_",
    "unit": "unit_",
    "arc": "arc_",
}

PRIMARY_TEXT_FIELDS: dict[RecordKind, Literal["name", "statement", "title"]] = {
    "entity": "name",
    "property": "statement",
    "assertion": "statement",
    "event": "title",
    "unit": "title",
    "arc": "title",
}

DOCUMENT_LISTS: dict[RecordKind, str] = {
    "entity": "entities",
    "property": "properties",
    "assertion": "assertions",
    "event": "events",
    "unit": "units",
    "arc": "arcs",
}
