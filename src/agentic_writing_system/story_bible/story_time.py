"""Resolve story time from the spans on a document.

Pure functions over a ``StoryDocument``. Nothing here is stored. The rules are
the ones in ``docs/story-bible.md`` ("A time point that names an Event").
``event_times`` and ``statement_times`` build the bodies
``docs/architecture/application.md`` specifies for the event-times and
statement-times reads. The in-force view and the agent's read tools call
``resolve_point`` rather than reading a span themselves.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.story_bible.records import (
    AfterSpan,
    AtSpan,
    BeforeSpan,
    Event,
    EventPoint,
    RangeSpan,
    Span,
    StoryDocument,
    TimePoint,
    TimestampPoint,
    timestamp_value,
)

# A field with a default is still sent on every response, as the story views do.
# The generated client types then do not treat it as optional.
_SENT_WHOLE = ConfigDict(
    extra="forbid", json_schema_serialization_defaults_required=True
)

type PointPlace = Literal["at", "start", "end"]
type EventEdge = Literal["start", "end"]
type UnresolvedCode = Literal["no_time", "several_spans", "bound_absent"]


class UnresolvedTime(BaseModel):
    """Why a time point did not resolve, and the Events followed to get there."""

    model_config = _SENT_WHOLE

    code: UnresolvedCode = Field(
        description=(
            "Why the chain stopped. no_time: the Event has no time span. "
            "several_spans: it has more than one time span. bound_absent: the "
            "end the point means is not recorded."
        )
    )
    event_ids: list[str] = Field(
        description=(
            "The Events the point named, in the order followed, ending at the "
            "one that stopped the chain."
        )
    )


class EventTimePoint(BaseModel):
    """One stored time point, read by the story-time rules."""

    model_config = _SENT_WHOLE

    point: TimePoint = Field(description="The time point as stored.")
    edge: EventEdge | None = Field(
        default=None,
        description=(
            "The end the point was read as. Null when the point is a timestamp."
        ),
    )
    timestamp: str | None = Field(
        default=None,
        description=(
            "The value the point resolves to, as YYYY-MM-DDTHH:MM:SS, so two "
            "values compare as text. Null when it does not resolve."
        ),
    )
    unresolved: UnresolvedTime | None = Field(
        default=None,
        description="Null when the point resolves. Otherwise why it did not.",
    )


class EventTimeAt(BaseModel):
    """An at span with its point resolved."""

    model_config = _SENT_WHOLE

    kind: Literal["at"] = Field(
        default="at",
        description="An at span. It records a time, not an order.",
    )
    at: EventTimePoint = Field(description="The point, read by the story-time rules.")


class EventTimeRange(BaseModel):
    """A range span. A bound the span does not store is null here too."""

    model_config = _SENT_WHOLE

    kind: Literal["range"] = Field(
        default="range",
        description="A range span. A bound the span does not store is null here too.",
    )
    start: EventTimePoint | None = Field(
        default=None,
        description=(
            "The start bound, read by the story-time rules. Null when the span "
            "stores none."
        ),
    )
    end: EventTimePoint | None = Field(
        default=None,
        description=(
            "The end bound, read by the story-time rules. Null when the span "
            "stores none."
        ),
    )
    ends_before_start: bool = Field(
        default=False,
        description=(
            "True when both bounds resolve and the start is after the end. A "
            "save does not refuse that when a bound is an Event; this is where "
            "it is reported."
        ),
    )


class EventTimeAfter(BaseModel):
    """An after span. The point is a bound, not a time the Event has."""

    model_config = _SENT_WHOLE

    kind: Literal["after"] = Field(
        default="after",
        description=(
            "An after span. The point is a bound the Event does not start "
            "before, not a time the Event has."
        ),
    )
    after: EventTimePoint = Field(
        description=(
            "The point, read by the story-time rules. Its timestamp is a time "
            "the Event does not start before, not a time the Event has."
        )
    )


class EventTimeBefore(BaseModel):
    """A before span. The point is a bound, not a time the Event has."""

    model_config = _SENT_WHOLE

    kind: Literal["before"] = Field(
        default="before",
        description=(
            "A before span. The point is a bound the Event does not end after, "
            "not a time the Event has."
        ),
    )
    before: EventTimePoint = Field(
        description=(
            "The point, read by the story-time rules. Its timestamp is a time "
            "the Event does not end after, not a time the Event has."
        )
    )


EventTimeSpan = Annotated[
    EventTimeAt | EventTimeRange | EventTimeAfter | EventTimeBefore,
    Field(discriminator="kind"),
]


class EventTime(BaseModel):
    """One Event's spans, in the order its when list stores them."""

    model_config = _SENT_WHOLE

    id: str = Field(description="The Event.")
    spans: list[EventTimeSpan] = Field(
        description=(
            "One entry for each span in the Event's when list, in the stored "
            "order. An Event with an empty when has an empty list."
        )
    )


class EventTimes(BaseModel):
    """The event-times body: every Event, in the story document's order."""

    model_config = _SENT_WHOLE

    events: list[EventTime] = Field(
        description=(
            "One entry for each Event, in the order the story document lists them."
        ),
    )
    untimed_order: list[str] = Field(
        description=(
            "Events with no time span that an order span connects, in an order "
            "that breaks none of those spans. Empty when the story records no "
            "such Event."
        )
    )


class StatementTime(BaseModel):
    """One Property or Assertion, its spans in the order ``when`` stores them."""

    model_config = _SENT_WHOLE

    id: str = Field(description="The Property or Assertion.")
    spans: list[EventTimeSpan] = Field(
        description=(
            "One entry for each span in the record's when list, in the stored "
            "order. An empty when has an empty list."
        )
    )


class StatementTimes(BaseModel):
    """The statement-times body: every Property, then every Assertion."""

    model_config = _SENT_WHOLE

    properties: list[StatementTime] = Field(
        description="Every Property, in the story document's order."
    )
    assertions: list[StatementTime] = Field(
        description="Every Assertion, in the story document's order."
    )


@dataclass(frozen=True)
class PointReading:
    """How one time point reads. ``edge`` is null when the point is a timestamp."""

    edge: EventEdge | None
    timestamp: str | None
    unresolved: UnresolvedTime | None


def normalized_timestamp(timestamp: str) -> str:
    """The timestamp as ``YYYY-MM-DDTHH:MM:SS``, so two values compare as text.

    A date alone is the start of that day. The year is four digits, including a
    year below 1000. ``strftime`` does not pad those years on Windows.
    """
    moment = timestamp_value(timestamp)
    return (
        f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}"
        f"T{moment.hour:02d}:{moment.minute:02d}:{moment.second:02d}"
    )


def resolve_point(
    document: StoryDocument, point: TimePoint, place: PointPlace
) -> PointReading:
    """Read one time point as the edge it means and the timestamp it reaches.

    ``place`` is where the point sits: ``at`` on an at span, or ``start`` or
    ``end`` on a range. A point that names an Event and stores no edge is the
    Event's end when it is a range's start, and the Event's start when it is a
    range's end. An at span has no such default; the rules refuse one that
    names an Event without an edge.

    A timestamp resolves to its normalised value. A point that names an Event
    follows that Event's single span, and the same rules again, until it
    reaches a timestamp or a reason it cannot. The reason's ``event_ids`` are
    the Events followed, ending at the one that stopped the chain.
    """
    return _read_point(_events_by_id(document), point, place)


def event_times(document: StoryDocument) -> EventTimes:
    """Each Event's spans, with every stored point resolved."""
    events = _events_by_id(document)
    return EventTimes(
        events=[
            EventTime(id=event.id, spans=_read_spans(events, event.when))
            for event in document.events
        ],
        untimed_order=_untimed_order(document),
    )


def statement_times(document: StoryDocument) -> StatementTimes:
    """Each Property and Assertion span, with every stored point resolved."""
    events = _events_by_id(document)
    return StatementTimes(
        properties=[
            StatementTime(id=prop.id, spans=_read_spans(events, prop.when))
            for prop in document.properties
        ],
        assertions=[
            StatementTime(id=assertion.id, spans=_read_spans(events, assertion.when))
            for assertion in document.assertions
        ],
    )


def _events_by_id(document: StoryDocument) -> dict[str, Event]:
    return {event.id: event for event in document.events}


def _read_spans(events: dict[str, Event], when: list[Span]) -> list[EventTimeSpan]:
    """One entry per stored span, points resolved, absent bounds left absent.

    An order span is read beside the others. ``after`` takes the place a range
    start does, and ``before`` the place a range end does, so a missing edge
    means the named Event's end or its start. The timestamp on that point is a
    bound the Event must respect. It is not a time the Event has.
    """
    spans: list[EventTimeSpan] = []
    for span in when:
        if isinstance(span, AtSpan):
            spans.append(EventTimeAt(at=_timed_point(events, span.at, "at")))
        elif isinstance(span, AfterSpan):
            spans.append(
                EventTimeAfter(after=_timed_point(events, span.after, "start"))
            )
        elif isinstance(span, BeforeSpan):
            spans.append(
                EventTimeBefore(before=_timed_point(events, span.before, "end"))
            )
        else:
            start = (
                _timed_point(events, span.start, "start")
                if span.start is not None
                else None
            )
            end = (
                _timed_point(events, span.end, "end") if span.end is not None else None
            )
            spans.append(
                EventTimeRange(
                    start=start,
                    end=end,
                    ends_before_start=_ends_before_start(start, end),
                )
            )
    return spans


def _edge_for(point: EventPoint, place: PointPlace) -> EventEdge:
    """The end of the named Event this point means."""
    if point.edge is not None:
        return point.edge
    if place == "start":
        return "end"
    if place == "end":
        return "start"
    msg = "an at span that names an Event must give an edge"
    raise ValueError(msg)


def _read_point(
    events: dict[str, Event], point: TimePoint, place: PointPlace
) -> PointReading:
    if isinstance(point, TimestampPoint):
        return PointReading(
            edge=None,
            timestamp=normalized_timestamp(point.timestamp),
            unresolved=None,
        )
    edge = _edge_for(point, place)
    timestamp, unresolved = _resolve_edge(events, point.event_id, edge, [])
    return PointReading(edge=edge, timestamp=timestamp, unresolved=unresolved)


def _resolve_edge(
    events: dict[str, Event],
    event_id: str,
    edge: EventEdge,
    followed: list[str],
) -> tuple[str | None, UnresolvedTime | None]:
    # A saved story has no span cycle and no dangling Event id. Either one here
    # is a document the rules would have refused, so it is not a reason code.
    if event_id in followed:
        cycle = " > ".join([*followed, event_id])
        msg = f"span cycle while resolving story time: {cycle}"
        raise ValueError(msg)
    try:
        event = events[event_id]
    except KeyError:
        msg = f"time point names unknown Event {event_id}"
        raise ValueError(msg) from None

    chain = [*followed, event_id]
    # An order span gives the Event no time, so it is not a start or an end.
    when = [span for span in event.when if isinstance(span, (AtSpan, RangeSpan))]
    if not when:
        return None, UnresolvedTime(code="no_time", event_ids=chain)
    if len(when) > 1:
        return None, UnresolvedTime(code="several_spans", event_ids=chain)

    span = when[0]
    if isinstance(span, AtSpan):
        bound: TimePoint | None = span.at
        bound_place: PointPlace = "at"
    elif edge == "start":
        bound = span.start
        bound_place = "start"
    else:
        bound = span.end
        bound_place = "end"

    if bound is None:
        return None, UnresolvedTime(code="bound_absent", event_ids=chain)
    if isinstance(bound, TimestampPoint):
        return normalized_timestamp(bound.timestamp), None
    return _resolve_edge(events, bound.event_id, _edge_for(bound, bound_place), chain)


def _timed_point(
    events: dict[str, Event], point: TimePoint, place: PointPlace
) -> EventTimePoint:
    reading = _read_point(events, point, place)
    return EventTimePoint(
        point=point,
        edge=reading.edge,
        timestamp=reading.timestamp,
        unresolved=reading.unresolved,
    )


def _ends_before_start(
    start: EventTimePoint | None, end: EventTimePoint | None
) -> bool:
    if start is None or end is None:
        return False
    if start.timestamp is None or end.timestamp is None:
        return False
    return start.timestamp > end.timestamp


def _has_time_span(event: Event) -> bool:
    return any(isinstance(span, (AtSpan, RangeSpan)) for span in event.when)


def _untimed_order(document: StoryDocument) -> list[str]:
    """Events with no time span that an order span connects, in precedence order.

    ``after`` X puts X before this Event. ``before`` X puts this Event before X.
    A timestamp point adds no edge. The path may go through a dated Event, which
    is a node and is then dropped. Where the edges do not order two Events, the
    earlier one in the story document comes first.

    A saved story has no cycle. A cycle here is not a reason code, the same
    policy as resolving a point.
    """
    events = _events_by_id(document)
    index = {event.id: position for position, event in enumerate(document.events)}
    successors: dict[str, set[str]] = {}
    indegree: dict[str, int] = {}
    untimed: set[str] = set()

    def add_node(event_id: str) -> None:
        if event_id not in events:
            msg = f"time point names unknown Event {event_id}"
            raise ValueError(msg)
        if event_id not in successors:
            successors[event_id] = set()
            indegree[event_id] = 0

    def add_edge(before: str, after: str) -> None:
        add_node(before)
        add_node(after)
        if after not in successors[before]:
            successors[before].add(after)
            indegree[after] += 1

    def note_untimed(event: Event) -> None:
        if not _has_time_span(event):
            untimed.add(event.id)
            add_node(event.id)

    for event in document.events:
        for span in event.when:
            if isinstance(span, AfterSpan):
                note_untimed(event)
                if isinstance(span.after, EventPoint):
                    named = events.get(span.after.event_id)
                    if named is None:
                        msg = f"time point names unknown Event {span.after.event_id}"
                        raise ValueError(msg)
                    note_untimed(named)
                    add_edge(span.after.event_id, event.id)
            elif isinstance(span, BeforeSpan):
                note_untimed(event)
                if isinstance(span.before, EventPoint):
                    named = events.get(span.before.event_id)
                    if named is None:
                        msg = f"time point names unknown Event {span.before.event_id}"
                        raise ValueError(msg)
                    note_untimed(named)
                    add_edge(event.id, span.before.event_id)

    ready = [
        (index[event_id], event_id)
        for event_id, degree in indegree.items()
        if degree == 0
    ]
    heapq.heapify(ready)
    ordered: list[str] = []
    while ready:
        _, event_id = heapq.heappop(ready)
        ordered.append(event_id)
        for nxt in successors[event_id]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                heapq.heappush(ready, (index[nxt], nxt))
    if len(ordered) != len(indegree):
        msg = "span cycle while ordering events with no time"
        raise ValueError(msg)
    return [event_id for event_id in ordered if event_id in untimed]
