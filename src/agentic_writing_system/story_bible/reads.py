"""Reads of part of a story.

Pure functions over a ``StoryDocument``. The story endpoints return these
results as they are, and the read tools call the same functions. Nothing here
is stored. A revision is an argument, because the document does not carry one.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from agentic_writing_system.story_bible.records import (
    DOCUMENT_LISTS,
    PRIMARY_TEXT_FIELDS,
    AfterSpan,
    Arc,
    Assertion,
    BeforeSpan,
    Entity,
    Event,
    EventPoint,
    NarrativeUnit,
    Property,
    Record,
    RecordKind,
    StoryDocument,
)
from agentic_writing_system.story_bible.rules import reference_fields

_SENT_WHOLE = ConfigDict(
    extra="forbid", json_schema_serialization_defaults_required=True
)
_FORBID = ConfigDict(extra="forbid")

_REVISION = "The revision the next update or delete of this record must carry."


class EntityView(Entity):
    model_config = _SENT_WHOLE

    revision: int = Field(description=_REVISION)


class PropertyView(Property):
    model_config = _SENT_WHOLE

    revision: int = Field(description=_REVISION)


class AssertionView(Assertion):
    model_config = _SENT_WHOLE

    revision: int = Field(description=_REVISION)


class EventView(Event):
    model_config = _SENT_WHOLE

    revision: int = Field(description=_REVISION)


class NarrativeUnitView(NarrativeUnit):
    model_config = _SENT_WHOLE

    revision: int = Field(description=_REVISION)


class ArcView(Arc):
    model_config = _SENT_WHOLE

    revision: int = Field(description=_REVISION)


class OrderFromOther(BaseModel):
    """One order span stored on another Event, read from this Event's side."""

    model_config = _SENT_WHOLE

    holder_id: str = Field(description="The Event that stores the span.")
    relation: Literal["before", "after"] = Field(
        description=(
            "The order read from this Event. The holder storing after this "
            "Event is before from this side. The holder storing before this "
            "Event is after."
        )
    )
    this_edge: Literal["start", "end"] = Field(
        description=(
            "The end of this Event the point uses. The stored edge, or end "
            "when the holder stores after and gives none, or start when the "
            "holder stores before and gives none."
        )
    )
    holder_edge: Literal["start", "end"] = Field(
        description=(
            "The end of the holder the span constrains. start for an after "
            "span, end for a before span."
        )
    )
    span_index: int = Field(
        description="The span's position in the holder's when list."
    )


class EntityRead(Entity):
    model_config = _SENT_WHOLE

    kind: Literal["entity"] = Field(
        default="entity", description="The record kind. This record is an Entity."
    )
    revision: int = Field(description=_REVISION)


class PropertyRead(Property):
    model_config = _SENT_WHOLE

    kind: Literal["property"] = Field(
        default="property", description="The record kind. This record is a Property."
    )
    revision: int = Field(description=_REVISION)


class AssertionRead(Assertion):
    model_config = _SENT_WHOLE

    kind: Literal["assertion"] = Field(
        default="assertion",
        description="The record kind. This record is an Assertion.",
    )
    revision: int = Field(description=_REVISION)


class EventRead(Event):
    model_config = _SENT_WHOLE

    kind: Literal["event"] = Field(
        default="event", description="The record kind. This record is an Event."
    )
    revision: int = Field(description=_REVISION)
    orders_from_others: list[OrderFromOther] = Field(
        description=(
            "Order spans on other Events whose time point names this Event, "
            "each read from this side. The spans this Event stores stay in when."
        )
    )


class NarrativeUnitRead(NarrativeUnit):
    model_config = _SENT_WHOLE

    kind: Literal["unit"] = Field(
        default="unit",
        description="The record kind. This record is a Narrative Unit.",
    )
    revision: int = Field(description=_REVISION)


class ArcRead(Arc):
    model_config = _SENT_WHOLE

    kind: Literal["arc"] = Field(
        default="arc", description="The record kind. This record is an Arc."
    )
    revision: int = Field(description=_REVISION)


type RecordRead = Annotated[
    EntityRead | PropertyRead | AssertionRead | EventRead | NarrativeUnitRead | ArcRead,
    Field(discriminator="kind"),
]

_RECORD_READ: TypeAdapter[RecordRead] = TypeAdapter(RecordRead)


class KindCounts(BaseModel):
    """How many records of each kind the story holds."""

    model_config = _SENT_WHOLE

    entity: int = Field(description="How many Entities the story holds.")
    property: int = Field(description="How many Properties the story holds.")
    assertion: int = Field(description="How many Assertions the story holds.")
    event: int = Field(description="How many Events the story holds.")
    unit: int = Field(description="How many Narrative Units the story holds.")
    arc: int = Field(description="How many Arcs the story holds.")


class Framing(BaseModel):
    """The framing fields, the story's revision, and a count per kind."""

    model_config = _SENT_WHOLE

    revision: int = Field(
        description="The story's revision. A set_story write carries this."
    )
    title: str = Field(description="The name of the work.")
    description: str = Field(description="A short account of the project.")
    premise: str = Field(description="What the story is about.")
    tone: str = Field(description="The intended feeling.")
    themes: str = Field(description="The ideas the story is turning over.")
    writing_style: str = Field(
        description="How the prose should sound, once prose exists."
    )
    unit_ids: list[str] = Field(
        description="The top-level Narrative Units in reading order."
    )
    counts: KindCounts = Field(description="How many records of each kind.")


class RecordSummary(BaseModel):
    """One record in a list of a single kind."""

    model_config = _SENT_WHOLE

    id: str = Field(description="The record's id.")
    kind: RecordKind = Field(description="The record's kind.")
    text: str = Field(
        description=(
            "The primary text: an Entity's name, a Property or Assertion's "
            "statement, or an Event, Narrative Unit, or Arc's title."
        )
    )


class RecordList(BaseModel):
    """The records of one kind, in document order."""

    model_config = _SENT_WHOLE

    records: list[RecordSummary] = Field(
        description="The records of the asked kind, in the order the story lists them."
    )


class Referrer(BaseModel):
    """One record that names the record being read."""

    model_config = _SENT_WHOLE

    id: str | None = Field(
        description="The referring record. Null when the referrer is the story."
    )
    kind: str = Field(
        description="The referrer's kind, or story when unit_ids names the record."
    )
    text: str = Field(description="The referrer's primary text, or the story's title.")
    fields: list[str] = Field(
        description=(
            "The fields that name this record. A time point in when counts as when."
        )
    )


class NamedBy(BaseModel):
    """The records that name one record."""

    model_config = _FORBID

    records: list[Referrer] = Field(
        description=(
            "Each record that names this one, in document order, and the story "
            "when unit_ids does. Empty when nothing names it."
        )
    )


def _locate(
    document: StoryDocument, record_id: str
) -> tuple[RecordKind, Record] | None:
    for kind, attr in DOCUMENT_LISTS.items():
        records: list[Record] = getattr(document, attr)
        for record in records:
            if record.id == record_id:
                return kind, record
    return None


def _primary(kind: RecordKind, record: Record) -> str:
    return str(getattr(record, PRIMARY_TEXT_FIELDS[kind]))


def orders_from_others(document: StoryDocument, event_id: str) -> list[OrderFromOther]:
    """Order spans on other Events that name ``event_id``, from its side."""
    found: list[OrderFromOther] = []
    for event in document.events:
        if event.id == event_id:
            continue
        for index, span in enumerate(event.when):
            if isinstance(span, AfterSpan) and isinstance(span.after, EventPoint):
                if span.after.event_id != event_id:
                    continue
                edge = span.after.edge or "end"
                found.append(
                    OrderFromOther(
                        holder_id=event.id,
                        relation="before",
                        this_edge=edge,
                        holder_edge="start",
                        span_index=index,
                    )
                )
            elif isinstance(span, BeforeSpan) and isinstance(span.before, EventPoint):
                if span.before.event_id != event_id:
                    continue
                edge = span.before.edge or "start"
                found.append(
                    OrderFromOther(
                        holder_id=event.id,
                        relation="after",
                        this_edge=edge,
                        holder_edge="end",
                        span_index=index,
                    )
                )
    return found


def framing_of(document: StoryDocument, revision: int) -> Framing:
    """The framing fields, ``unit_ids``, the story revision, and a count per kind."""
    return Framing(
        revision=revision,
        title=document.title,
        description=document.description,
        premise=document.premise,
        tone=document.tone,
        themes=document.themes,
        writing_style=document.writing_style,
        unit_ids=list(document.unit_ids),
        counts=KindCounts(
            entity=len(document.entities),
            property=len(document.properties),
            assertion=len(document.assertions),
            event=len(document.events),
            unit=len(document.units),
            arc=len(document.arcs),
        ),
    )


def records_of_kind(document: StoryDocument, kind: RecordKind) -> RecordList:
    """The id, kind, and primary text of each record of ``kind``, in document order."""
    records: list[Record] = getattr(document, DOCUMENT_LISTS[kind])
    return RecordList(
        records=[
            RecordSummary(id=record.id, kind=kind, text=_primary(kind, record))
            for record in records
        ]
    )


def read_record(
    document: StoryDocument, record_id: str, revision: int
) -> RecordRead | None:
    """The record with its revision and kind. None when the id is not in the story.

    An Event also carries ``orders_from_others``.
    """
    located = _locate(document, record_id)
    if located is None:
        return None
    kind, record = located
    payload = record.model_dump()
    payload["kind"] = kind
    payload["revision"] = revision
    if kind == "event":
        payload["orders_from_others"] = [
            item.model_dump() for item in orders_from_others(document, record_id)
        ]
    return _RECORD_READ.validate_python(payload)


def named_by(document: StoryDocument, record_id: str) -> NamedBy | None:
    """The records that name ``record_id``.

    None when that record is not in the story.
    """
    if _locate(document, record_id) is None:
        return None
    by_id: dict[str, tuple[RecordKind, Record]] = {}
    for kind, attr in DOCUMENT_LISTS.items():
        for record in getattr(document, attr):
            by_id[record.id] = (kind, record)
    grouped: dict[str, list[str]] = {}
    order: list[str] = []
    for source, field in reference_fields(document).get(record_id, []):
        if source not in grouped:
            grouped[source] = []
            order.append(source)
        if field not in grouped[source]:
            grouped[source].append(field)
    referrers: list[Referrer] = []
    for source in order:
        if source == "story":
            referrers.append(
                Referrer(
                    id=None,
                    kind="story",
                    text=document.title,
                    fields=grouped[source],
                )
            )
            continue
        kind, record = by_id[source]
        referrers.append(
            Referrer(
                id=record.id,
                kind=kind,
                text=_primary(kind, record),
                fields=grouped[source],
            )
        )
    return NamedBy(records=referrers)
