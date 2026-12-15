"""The arguments a model may pass to a story tool.

Each model is the schema bound to the tool. ``runtime`` is on the model so a
strict schema can still be validated after the tool node injects it, and the
tool-call schema drops it before the model sees the tool. No argument names a
story, a user, or a revision. A create has no id.
"""

from __future__ import annotations

import copy
from typing import Annotated, Any, Literal

from langgraph.prebuilt.tool_node import ToolRuntime
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    WithJsonSchema,
    model_validator,
)

from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.story_bible.records import (
    ArcFields,
    AssertionFields,
    EntityFields,
    EventFields,
    NarrativeUnitFields,
    PropertyFields,
    RecordKind,
    Span,
    StoryFields,
    TimestampPoint,
)

_FORBID = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

# How an update treats a field the model did not send, and how it clears one.
# The commit's patch applies only the fields the model set. The schema does not
# offer null for a string or a list. ``caused_by`` is the field null clears.
_KEEP = " Leave this out to keep the stored value."
_CLEAR_TEXT = " Pass an empty string to clear it."
_CLEAR_NULL = " Pass null to clear it."
_CLEAR_LIST = " Pass an empty list to clear it."

# One example per span kind. create_event carries the full guide. create_property
# carries at and range. The other when fields point at one of those two.
_EVENT_WHEN = (
    "When the Event occurs. Empty means its time was not recorded. "
    "Each entry is one span. A time point has a timestamp or an event_id, "
    "not both. edge is start or end, and an at span that names an Event must "
    "give one. With no edge, after means that Event's end and before means "
    "its start. A timestamp is YYYY-MM-DD, YYYY-MM-DDTHH:MM, or "
    "YYYY-MM-DDTHH:MM:SS, with no time zone. A date alone is the start of "
    "that day. "
    'At: {"kind": "at", "at": {"timestamp": "1888-03-01"}}. '
    'Range: {"kind": "range", "start": {"timestamp": "1888-03-01"}, '
    '"end": {"timestamp": "1888-06-01"}}. '
    "Leave a range bound out when it was not recorded. "
    'After: {"kind": "after", "after": {"event_id": "event_arrival"}} '
    "means this Event does not start before that Event ends. "
    'Before: {"kind": "before", "before": {"event_id": "event_arrival"}} '
    "means this Event does not end after that Event starts. "
    "Use after or before for an order with no date. Do not invent a date."
)
_CLAIM_WHEN = (
    "When the claim is known to hold. Empty means a standing claim. "
    "Each entry is an at or range span, and a time point is the same as on "
    "create_event's when. "
    'At: {"kind": "at", "at": {"timestamp": "1888-03-01"}}. '
    'Range: {"kind": "range", "start": {"timestamp": "1888-03-01"}, '
    '"end": {"timestamp": "1888-06-01"}}. '
    "Leave a range bound out when it was not recorded. "
    "A save refuses after and before on a claim."
)
_ASSERTION_WHEN = (
    "When the claim is known to hold. The same shape as create_property's when."
)
_UPDATE_EVENT_WHEN = (
    "The same shape as create_event's when. Sending when replaces the whole "
    "list. An empty list clears it. Leave it out to keep the stored value."
)
_UPDATE_CLAIM_WHEN = (
    "The same shape as create_property's when. Sending when replaces the "
    "whole list. An empty list clears it. Leave it out to keep the stored value."
)

_NULL_STRINGS = (
    "name",
    "notes",
    "summary",
    "brief",
    "statement",
    "title",
    "description",
    "premise",
    "tone",
    "themes",
    "writing_style",
    "entity_id",
)
_NULL_LISTS = (
    "entity_ids",
    "event_ids",
    "arc_ids",
    "subject_ids",
    "when",
)


def _text(model: type[BaseModel], name: str, *, extra: str = "") -> str:
    description = model.model_fields[name].description
    if not description:
        msg = f"{model.__name__}.{name} has no description"
        raise RuntimeError(msg)
    return description + extra


def _point_schema() -> dict[str, Any]:
    """A time point as one object. The description says which keys to set."""
    return {
        "type": "object",
        "properties": {
            "timestamp": {"type": "string"},
            "event_id": {"type": "string"},
            "edge": {"type": "string", "enum": ["start", "end"]},
        },
    }


def _when_schema(kinds: tuple[str, ...], slots: tuple[str, ...]) -> dict[str, Any]:
    """A span list with no union. Validation still uses the ``Span`` types."""
    properties: dict[str, Any] = {
        "kind": {"type": "string", "enum": list(kinds)},
    }
    for slot in slots:
        properties[slot] = _point_schema()
    return {"type": "array", "items": {"type": "object", "properties": properties}}


# Explicit kinds and slots. A test compares these to the span models.
CLAIM_WHEN_SCHEMA = _when_schema(("at", "range"), ("at", "start", "end"))
EVENT_WHEN_SCHEMA = _when_schema(
    ("at", "range", "after", "before"),
    ("at", "start", "end", "after", "before"),
)

ClaimWhen = Annotated[list[Span], WithJsonSchema(copy.deepcopy(CLAIM_WHEN_SCHEMA))]
EventWhen = Annotated[list[Span], WithJsonSchema(copy.deepcopy(EVENT_WHEN_SCHEMA))]


def _is_null_schema(node: object) -> bool:
    return isinstance(node, dict) and node.get("type") == "null"


def lean_json_schema(node: Any, *, field: str | None = None) -> Any:
    """The schema a model is shown.

    An optional field is the value's schema, left out of ``required``, with no
    null branch and no ``default``. ``caused_by`` keeps null, because null
    clears it. ``title`` and ``default`` are dropped everywhere. The field
    named ``title`` is a property, so it stays.
    """
    if isinstance(node, list):
        return [lean_json_schema(item, field=field) for item in node]
    if not isinstance(node, dict):
        return node
    if field != "caused_by" and "anyOf" in node:
        options = node["anyOf"]
        if isinstance(options, list):
            kept = [option for option in options if not _is_null_schema(option)]
            if len(kept) == 1 and len(kept) < len(options):
                merged = dict(kept[0]) if isinstance(kept[0], dict) else {}
                for key, value in node.items():
                    if key in {"anyOf", "title", "default"}:
                        continue
                    if isinstance(merged, dict):
                        merged.setdefault(key, value)
                return lean_json_schema(merged, field=field)
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in {"title", "default"}:
            continue
        if key == "properties" and isinstance(value, dict):
            out[key] = {
                name: lean_json_schema(schema, field=name)
                for name, schema in value.items()
            }
            continue
        out[key] = lean_json_schema(value, field=field)
    return out


class _RuntimeArgs(BaseModel):
    """Base of every tool's arguments. ``runtime`` is injected, not supplied."""

    model_config = _FORBID

    runtime: ToolRuntime[AgentContext, Any]


def _reject_null(payload: BaseModel) -> None:
    """Null is not a way to clear a string or a list. ``caused_by`` may be null."""
    set_fields = payload.model_fields_set
    for name in _NULL_STRINGS:
        if name in set_fields and getattr(payload, name, None) is None:
            msg = (
                f"{name} cannot be null. Leave it out to keep the stored value, "
                "or pass a string."
            )
            raise ValueError(msg)
    for name in _NULL_LISTS:
        if name in set_fields and getattr(payload, name, None) is None:
            msg = (
                f"{name} cannot be null. Leave it out to keep the stored value, "
                "or pass an empty list to clear it."
            )
            raise ValueError(msg)


class ReadFramingArgs(_RuntimeArgs):
    """No arguments. The story comes from the conversation."""


class ReadRecordsArgs(_RuntimeArgs):
    kind: RecordKind = Field(
        description=(
            "Which kind to list: entity, property, assertion, event, unit, or arc."
        )
    )


class ReadRecordArgs(_RuntimeArgs):
    id: str = Field(
        description=(
            "The record to read. Use an id a tool returned or one from read_records."
        )
    )


class ReadNamedByArgs(_RuntimeArgs):
    id: str = Field(description="The record whose referrers to list.")


class ReadEventTimesArgs(_RuntimeArgs):
    """No arguments."""


class ReadStatementTimesArgs(_RuntimeArgs):
    """No arguments."""


class ReadInForceArgs(_RuntimeArgs):
    timestamp: str | None = Field(
        default=None,
        description=(
            "A story-time timestamp for the moment to read: YYYY-MM-DD, "
            "YYYY-MM-DDTHH:MM, or YYYY-MM-DDTHH:MM:SS, with no time zone. A date "
            "alone is the start of that day. Give this or an event_id, not both."
        ),
    )
    event_id: str | None = Field(
        default=None,
        description=(
            "An Event the moment sits on. Give edge too. Give this or a "
            "timestamp, not both."
        ),
    )
    edge: Literal["start", "end"] | None = Field(
        default=None,
        description=(
            "Which end of the Event the moment means, start or end. Required "
            "with event_id. A timestamp has no edge."
        ),
    )
    about: list[str] | None = Field(
        default=None,
        description=(
            "When given, keep only statements about these Entities or Events. "
            "Leave it out to list every statement that holds at the moment."
        ),
    )

    @model_validator(mode="after")
    def one_query_point(self) -> ReadInForceArgs:
        if self.timestamp is not None and self.event_id is not None:
            msg = "Give a timestamp or an event_id, not both."
            raise ValueError(msg)
        if self.timestamp is None and self.event_id is None:
            msg = "Give a timestamp, or an event_id and an edge."
            raise ValueError(msg)
        if self.timestamp is not None and self.edge is not None:
            msg = "A timestamp query has no edge."
            raise ValueError(msg)
        if self.event_id is not None and self.edge is None:
            msg = "An event_id query needs an edge of start or end."
            raise ValueError(msg)
        if self.timestamp is not None:
            try:
                TimestampPoint(timestamp=self.timestamp)
            except ValidationError as exc:
                msg = (
                    "timestamp must be YYYY-MM-DD, YYYY-MM-DDTHH:MM, or "
                    "YYYY-MM-DDTHH:MM:SS with no time zone"
                )
                raise ValueError(msg) from exc
        return self


class ReadHistoryArgs(_RuntimeArgs):
    limit: int = Field(
        gt=0,
        description="How many commits to return. A positive integer. Newest first.",
    )
    record_id: str | None = Field(
        default=None,
        description=(
            "When given, keep only commits that changed this record. Leave it "
            "out to list every commit."
        ),
    )


class ReadCommitArgs(_RuntimeArgs):
    commit_id: str = Field(description="The commit to read, from read_history.")


class SetFramingArgs(_RuntimeArgs):
    title: str | None = Field(
        default=None, description=_text(StoryFields, "title") + _KEEP + _CLEAR_TEXT
    )
    description: str | None = Field(
        default=None,
        description=_text(StoryFields, "description") + _KEEP + _CLEAR_TEXT,
    )
    premise: str | None = Field(
        default=None, description=_text(StoryFields, "premise") + _KEEP + _CLEAR_TEXT
    )
    tone: str | None = Field(
        default=None, description=_text(StoryFields, "tone") + _KEEP + _CLEAR_TEXT
    )
    themes: str | None = Field(
        default=None, description=_text(StoryFields, "themes") + _KEEP + _CLEAR_TEXT
    )
    writing_style: str | None = Field(
        default=None,
        description=_text(StoryFields, "writing_style") + _KEEP + _CLEAR_TEXT,
    )

    @model_validator(mode="after")
    def no_null_strings(self) -> SetFramingArgs:
        _reject_null(self)
        return self


class CreateEntityArgs(_RuntimeArgs):
    name: str = Field(description=_text(EntityFields, "name"))
    notes: str = Field(default="", description=_text(EntityFields, "notes"))


class CreatePropertyArgs(_RuntimeArgs):
    entity_id: str = Field(description=_text(PropertyFields, "entity_id"))
    statement: str = Field(description=_text(PropertyFields, "statement"))
    when: ClaimWhen = Field(default_factory=list, description=_CLAIM_WHEN)
    caused_by: str | None = Field(
        default=None, description=_text(PropertyFields, "caused_by")
    )


class CreateAssertionArgs(_RuntimeArgs):
    entity_ids: list[str] = Field(
        default_factory=list, description=_text(AssertionFields, "entity_ids")
    )
    event_ids: list[str] = Field(
        default_factory=list, description=_text(AssertionFields, "event_ids")
    )
    arc_ids: list[str] = Field(
        default_factory=list, description=_text(AssertionFields, "arc_ids")
    )
    statement: str = Field(description=_text(AssertionFields, "statement"))
    when: ClaimWhen = Field(default_factory=list, description=_ASSERTION_WHEN)
    caused_by: str | None = Field(
        default=None, description=_text(AssertionFields, "caused_by")
    )


class CreateEventArgs(_RuntimeArgs):
    title: str = Field(description=_text(EventFields, "title"))
    description: str = Field(default="", description=_text(EventFields, "description"))
    entity_ids: list[str] = Field(
        default_factory=list, description=_text(EventFields, "entity_ids")
    )
    when: EventWhen = Field(default_factory=list, description=_EVENT_WHEN)


class CreateArcArgs(_RuntimeArgs):
    title: str = Field(description=_text(ArcFields, "title"))
    description: str = Field(default="", description=_text(ArcFields, "description"))
    event_ids: list[str] = Field(
        default_factory=list, description=_text(ArcFields, "event_ids")
    )


class UpdateEntityArgs(_RuntimeArgs):
    id: str = Field(description="The Entity to change. Use an id a tool returned.")
    name: str | None = Field(
        default=None, description=_text(EntityFields, "name") + _KEEP
    )
    notes: str | None = Field(
        default=None, description=_text(EntityFields, "notes") + _KEEP + _CLEAR_TEXT
    )

    @model_validator(mode="after")
    def no_null_strings(self) -> UpdateEntityArgs:
        _reject_null(self)
        return self


class UpdatePropertyArgs(_RuntimeArgs):
    id: str = Field(description="The Property to change. Use an id a tool returned.")
    entity_id: str | None = Field(
        default=None, description=_text(PropertyFields, "entity_id") + _KEEP
    )
    statement: str | None = Field(
        default=None, description=_text(PropertyFields, "statement") + _KEEP
    )
    when: ClaimWhen | None = Field(default=None, description=_UPDATE_CLAIM_WHEN)
    caused_by: str | None = Field(
        default=None,
        description=_text(PropertyFields, "caused_by") + _KEEP + _CLEAR_NULL,
    )

    @model_validator(mode="after")
    def no_null_strings(self) -> UpdatePropertyArgs:
        _reject_null(self)
        return self


class UpdateAssertionArgs(_RuntimeArgs):
    id: str = Field(description="The Assertion to change. Use an id a tool returned.")
    entity_ids: list[str] | None = Field(
        default=None,
        description=_text(AssertionFields, "entity_ids") + _KEEP + _CLEAR_LIST,
    )
    event_ids: list[str] | None = Field(
        default=None,
        description=_text(AssertionFields, "event_ids") + _KEEP + _CLEAR_LIST,
    )
    arc_ids: list[str] | None = Field(
        default=None,
        description=_text(AssertionFields, "arc_ids") + _KEEP + _CLEAR_LIST,
    )
    statement: str | None = Field(
        default=None, description=_text(AssertionFields, "statement") + _KEEP
    )
    when: ClaimWhen | None = Field(default=None, description=_UPDATE_CLAIM_WHEN)
    caused_by: str | None = Field(
        default=None,
        description=_text(AssertionFields, "caused_by") + _KEEP + _CLEAR_NULL,
    )

    @model_validator(mode="after")
    def no_null_strings(self) -> UpdateAssertionArgs:
        _reject_null(self)
        return self


class UpdateEventArgs(_RuntimeArgs):
    id: str = Field(description="The Event to change. Use an id a tool returned.")
    title: str | None = Field(
        default=None, description=_text(EventFields, "title") + _KEEP
    )
    description: str | None = Field(
        default=None,
        description=_text(EventFields, "description") + _KEEP + _CLEAR_TEXT,
    )
    entity_ids: list[str] | None = Field(
        default=None,
        description=_text(EventFields, "entity_ids") + _KEEP + _CLEAR_LIST,
    )
    when: EventWhen | None = Field(default=None, description=_UPDATE_EVENT_WHEN)

    @model_validator(mode="after")
    def no_null_strings(self) -> UpdateEventArgs:
        _reject_null(self)
        return self


class UpdateArcArgs(_RuntimeArgs):
    id: str = Field(description="The Arc to change. Use an id a tool returned.")
    title: str | None = Field(
        default=None, description=_text(ArcFields, "title") + _KEEP
    )
    description: str | None = Field(
        default=None,
        description=_text(ArcFields, "description") + _KEEP + _CLEAR_TEXT,
    )
    event_ids: list[str] | None = Field(
        default=None,
        description=_text(ArcFields, "event_ids") + _KEEP + _CLEAR_LIST,
    )

    @model_validator(mode="after")
    def no_null_strings(self) -> UpdateArcArgs:
        _reject_null(self)
        return self


class DeleteRecordArgs(_RuntimeArgs):
    id: str = Field(
        description=(
            "The record to delete. Deleting an Entity also deletes the "
            "Properties it owns."
        )
    )


class RevertCommitsArgs(_RuntimeArgs):
    commit_ids: list[str] = Field(
        min_length=1,
        description=(
            "The commits to undo, from read_history. At least one. They are "
            "undone newest first, whatever order the ids are given in."
        ),
    )


def _reject_placement(payload: BaseModel) -> None:
    """Null is not how a unit is put on the story or at the end of a list."""
    if (
        "parent_id" in payload.model_fields_set
        and getattr(payload, "parent_id", None) is None
    ):
        msg = "parent_id cannot be null. Leave it out to put the unit on the story."
        raise ValueError(msg)
    if "index" in payload.model_fields_set and getattr(payload, "index", None) is None:
        msg = (
            "index cannot be null. Leave it out to put the unit at the end of the list."
        )
        raise ValueError(msg)


class CreateUnitArgs(_RuntimeArgs):
    title: str = Field(description=_text(NarrativeUnitFields, "title"))
    summary: str = Field(default="", description=_text(NarrativeUnitFields, "summary"))
    notes: str = Field(default="", description=_text(NarrativeUnitFields, "notes"))
    brief: str = Field(default="", description=_text(NarrativeUnitFields, "brief"))
    type: Literal["", "scene", "section"] = Field(
        default="", description=_text(NarrativeUnitFields, "type")
    )
    subject_ids: list[str] = Field(
        default_factory=list, description=_text(NarrativeUnitFields, "subject_ids")
    )
    parent_id: str | None = Field(
        default=None,
        description=(
            "The unit this one sits inside. Leave it out to put the unit on "
            "the story, in unit_ids."
        ),
    )
    index: int | None = Field(
        default=None,
        ge=0,
        description=(
            "The position in that list, counting from 0, after earlier "
            "create_unit, move_unit, and delete_unit calls in this message. "
            "Leave it out to add the unit at the end."
        ),
    )

    @model_validator(mode="after")
    def no_null_strings(self) -> CreateUnitArgs:
        _reject_null(self)
        _reject_placement(self)
        return self


class UpdateUnitArgs(_RuntimeArgs):
    id: str = Field(
        description="The Narrative Unit to change. Use an id a tool returned."
    )
    title: str | None = Field(
        default=None, description=_text(NarrativeUnitFields, "title") + _KEEP
    )
    summary: str | None = Field(
        default=None,
        description=_text(NarrativeUnitFields, "summary") + _KEEP + _CLEAR_TEXT,
    )
    notes: str | None = Field(
        default=None,
        description=_text(NarrativeUnitFields, "notes") + _KEEP + _CLEAR_TEXT,
    )
    brief: str | None = Field(
        default=None,
        description=_text(NarrativeUnitFields, "brief") + _KEEP + _CLEAR_TEXT,
    )
    type: Literal["", "scene", "section"] | None = Field(
        default=None,
        description=(
            _text(NarrativeUnitFields, "type")
            + _KEEP
            + " An empty string makes it an ordinary unit."
        ),
    )
    subject_ids: list[str] | None = Field(
        default=None,
        description=_text(NarrativeUnitFields, "subject_ids") + _KEEP + _CLEAR_LIST,
    )

    @model_validator(mode="after")
    def no_null_strings(self) -> UpdateUnitArgs:
        _reject_null(self)
        if "type" in self.model_fields_set and self.type is None:
            msg = (
                "type cannot be null. Leave it out to keep the stored value, "
                "or pass scene, section, or an empty string."
            )
            raise ValueError(msg)
        return self


class MoveUnitArgs(_RuntimeArgs):
    id: str = Field(
        description="The Narrative Unit to move. Use an id a tool returned."
    )
    parent_id: str | None = Field(
        default=None,
        description=(
            "The unit this one should sit inside. Leave it out to put the unit "
            "on the story. The same parent and a new index reorders it."
        ),
    )
    index: int | None = Field(
        default=None,
        ge=0,
        description=(
            "The position in the destination list after this unit leaves its "
            "current list, counting from 0, after earlier create_unit, "
            "move_unit, and delete_unit calls in this message. Leave it out "
            "to put the unit at the end."
        ),
    )

    @model_validator(mode="after")
    def no_null_strings(self) -> MoveUnitArgs:
        _reject_placement(self)
        return self


class DeleteUnitArgs(_RuntimeArgs):
    id: str = Field(
        description=(
            "The Narrative Unit to delete. A unit that still has units inside "
            "it is refused. A unit whose prose is not empty is refused."
        )
    )
