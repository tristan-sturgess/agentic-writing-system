"""Story Bible validation rules and refusal payloads."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Collection, Iterable
from typing import Literal, NamedTuple, cast

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.story_bible.records import (
    DOCUMENT_LISTS,
    PRIMARY_TEXT_FIELDS,
    AfterSpan,
    Arc,
    Assertion,
    AtSpan,
    BeforeSpan,
    Event,
    EventPoint,
    NarrativeUnit,
    Property,
    RangeSpan,
    Record,
    RecordKind,
    Span,
    StoryDocument,
    TimePoint,
    TimestampPoint,
    timestamp_value,
)
from agentic_writing_system.story_bible.story_time import normalized_timestamp

_FORBID = ConfigDict(extra="forbid")

RuleProblemCode = Literal[
    "duplicate_id",
    "blank_primary_text",
    "unknown_id",
    "delete_still_named",
    "assertion_needs_two",
    "unit_not_placed",
    "unit_placed_twice",
    "unit_contains_itself",
    "unit_type",
    "duplicate_in_list",
    "range_start_after_end",
    "at_needs_edge",
    "order_span_not_on_event",
    "span_cycle",
    "order_contradicted",
]

ApplyProblemCode = Literal[
    "unknown_ref",
    "duplicate_ref",
    "blank_primary_text",
    "unknown_id",
    "kind_mismatch",
]

# Found by the commit, the import, and the revert, which read more than one document.
CommitProblemCode = Literal[
    "schema_version",
    "kind_changed",
    "unknown_commit",
    "unknown_turn",
    "nothing_to_revert",
]

ProblemCode = RuleProblemCode | ApplyProblemCode | CommitProblemCode


class Problem(BaseModel):
    model_config = _FORBID

    code: ProblemCode = Field(
        description="Which rule refused the save, so a caller can branch on it."
    )
    message: str = Field(description="What is wrong, and what to correct.")
    record_id: str | None = Field(
        default=None,
        description=(
            "The stored record the problem names. Null when the problem is on "
            "the story, or on a record a refused create would have minted, "
            "which was never stored."
        ),
    )
    field: str | None = Field(
        default=None,
        description="The field the problem names, when it names one.",
    )
    write_index: int | None = Field(
        default=None,
        description=(
            "The position of the write this problem belongs to, counting from "
            "zero. Null when the commit carried no writes, as an import or a "
            "revert does."
        ),
    )
    ids: list[str] = Field(
        default_factory=list,
        description=(
            "The ids at fault: unknown ids, repeated ids, or the Events on a "
            "chain that cannot hold."
        ),
    )
    legal_ids: list[str] = Field(
        default_factory=list,
        description=(
            "The ids that do exist for that kind, so a caller can correct the "
            "reference."
        ),
    )
    referring: list[str] = Field(
        default_factory=list,
        description=(
            "The records that still name a record a delete would remove. "
            "The story is included as story when unit_ids names it."
        ),
    )


class Refusal(BaseModel):
    model_config = _FORBID

    message: str = Field(
        description="A one-line summary of the problems. Nothing was written."
    )
    problems: list[Problem] = Field(
        description="Every problem the refusal carries, in a stable order."
    )


_ALL_KINDS: tuple[RecordKind, ...] = tuple(DOCUMENT_LISTS)


def _owner(record_id: str | None) -> str:
    return "The story" if record_id is None else record_id


def _append_unique(ids: list[str], value: str) -> None:
    if value and value not in ids:
        ids.append(value)


def _event_points(span: Span) -> list[EventPoint]:
    candidates: list[TimePoint | None]
    if isinstance(span, AtSpan):
        candidates = [span.at]
    elif isinstance(span, RangeSpan):
        candidates = [span.start, span.end]
    elif isinstance(span, AfterSpan):
        candidates = [span.after]
    else:
        candidates = [span.before]
    return [point for point in candidates if isinstance(point, EventPoint)]


def _event_ids_in_when(when: Iterable[Span]) -> list[str]:
    result: list[str] = []
    for span in when:
        for point in _event_points(span):
            _append_unique(result, point.event_id)
    return result


def named_ids(record: Record) -> list[str]:
    """Every id the record names, without duplicates, in a stable order."""
    result: list[str] = []
    if isinstance(record, Assertion):
        for eid in record.entity_ids:
            _append_unique(result, eid)
        for eid in record.event_ids:
            _append_unique(result, eid)
        for aid in record.arc_ids:
            _append_unique(result, aid)
    elif isinstance(record, Event):
        for eid in record.entity_ids:
            _append_unique(result, eid)
    elif isinstance(record, Arc):
        for eid in record.event_ids:
            _append_unique(result, eid)
    elif isinstance(record, NarrativeUnit):
        for cid in record.child_ids:
            _append_unique(result, cid)
        for sid in record.subject_ids:
            _append_unique(result, sid)
    elif isinstance(record, Property):
        _append_unique(result, record.entity_id)
        if record.caused_by is not None:
            _append_unique(result, record.caused_by)
    if isinstance(record, (Property, Assertion, Event)):
        for eid in _event_ids_in_when(record.when):
            _append_unique(result, eid)
    return result


def story_named_ids(document: StoryDocument) -> list[str]:
    return list(document.unit_ids)


def _all_records(document: StoryDocument) -> list[Record]:
    records: list[Record] = []
    for attr in DOCUMENT_LISTS.values():
        records.extend(getattr(document, attr))
    return records


def _ids_for_kinds(document: StoryDocument, kinds: tuple[RecordKind, ...]) -> list[str]:
    legal: list[str] = []
    for kind in kinds:
        attr = DOCUMENT_LISTS[kind]
        for rec in getattr(document, attr):
            legal.append(rec.id)
    return legal


def _events_by_id(document: StoryDocument) -> dict[str, Event]:
    return {e.id: e for e in document.events}


def _units_by_id(document: StoryDocument) -> dict[str, NarrativeUnit]:
    return {u.id: u for u in document.units}


def _unknown_in_list(
    *,
    record_id: str | None,
    field: str,
    values: list[str],
    legal_ids: list[str],
    legal_set: set[str],
    deleted_ids: set[str],
) -> list[Problem]:
    unknown = [v for v in values if v not in legal_set and v not in deleted_ids]
    if not unknown:
        return []
    return [
        Problem(
            code="unknown_id",
            message=(
                f"{_owner(record_id)} names ids in {field} that do not exist "
                f"for that field: {', '.join(unknown)}."
            ),
            record_id=record_id,
            field=field,
            ids=unknown,
            legal_ids=legal_ids,
        )
    ]


def _unknown_scalar(
    *,
    record_id: str,
    field: str,
    value: str | None,
    legal_ids: list[str],
    legal_set: set[str],
    deleted_ids: set[str],
) -> list[Problem]:
    if value is None or value in legal_set or value in deleted_ids:
        return []
    return [
        Problem(
            code="unknown_id",
            message=(
                f"{record_id} names an id in {field} that does not exist "
                f"for that field: {value}."
            ),
            record_id=record_id,
            field=field,
            ids=[value],
            legal_ids=legal_ids,
        )
    ]


def _check_unknown_ids_for_record(
    document: StoryDocument,
    record: Record,
    deleted_ids: set[str],
) -> list[Problem]:
    problems: list[Problem] = []
    rid = record.id

    if isinstance(record, Property):
        legal_entity = _ids_for_kinds(document, ("entity",))
        problems.extend(
            _unknown_scalar(
                record_id=rid,
                field="entity_id",
                value=record.entity_id,
                legal_ids=legal_entity,
                legal_set=set(legal_entity),
                deleted_ids=deleted_ids,
            )
        )
        legal_event = _ids_for_kinds(document, ("event",))
        problems.extend(
            _unknown_scalar(
                record_id=rid,
                field="caused_by",
                value=record.caused_by,
                legal_ids=legal_event,
                legal_set=set(legal_event),
                deleted_ids=deleted_ids,
            )
        )
        problems.extend(_check_when_unknown(document, rid, record.when, deleted_ids))
    elif isinstance(record, Assertion):
        for field, kinds in (
            ("entity_ids", ("entity",)),
            ("event_ids", ("event",)),
            ("arc_ids", ("arc",)),
        ):
            legal = _ids_for_kinds(document, cast(tuple[RecordKind, ...], kinds))
            values = getattr(record, field)
            problems.extend(
                _unknown_in_list(
                    record_id=rid,
                    field=field,
                    values=values,
                    legal_ids=legal,
                    legal_set=set(legal),
                    deleted_ids=deleted_ids,
                )
            )
        legal_event = _ids_for_kinds(document, ("event",))
        problems.extend(
            _unknown_scalar(
                record_id=rid,
                field="caused_by",
                value=record.caused_by,
                legal_ids=legal_event,
                legal_set=set(legal_event),
                deleted_ids=deleted_ids,
            )
        )
        problems.extend(_check_when_unknown(document, rid, record.when, deleted_ids))
    elif isinstance(record, Event):
        legal_entity = _ids_for_kinds(document, ("entity",))
        problems.extend(
            _unknown_in_list(
                record_id=rid,
                field="entity_ids",
                values=record.entity_ids,
                legal_ids=legal_entity,
                legal_set=set(legal_entity),
                deleted_ids=deleted_ids,
            )
        )
        problems.extend(_check_when_unknown(document, rid, record.when, deleted_ids))
    elif isinstance(record, Arc):
        legal_event = _ids_for_kinds(document, ("event",))
        problems.extend(
            _unknown_in_list(
                record_id=rid,
                field="event_ids",
                values=record.event_ids,
                legal_ids=legal_event,
                legal_set=set(legal_event),
                deleted_ids=deleted_ids,
            )
        )
    elif isinstance(record, NarrativeUnit):
        legal_unit = _ids_for_kinds(document, ("unit",))
        problems.extend(
            _unknown_in_list(
                record_id=rid,
                field="child_ids",
                values=record.child_ids,
                legal_ids=legal_unit,
                legal_set=set(legal_unit),
                deleted_ids=deleted_ids,
            )
        )
        legal_subject = _ids_for_kinds(document, ("entity", "event", "arc"))
        problems.extend(
            _unknown_in_list(
                record_id=rid,
                field="subject_ids",
                values=record.subject_ids,
                legal_ids=legal_subject,
                legal_set=set(legal_subject),
                deleted_ids=deleted_ids,
            )
        )
    return problems


def _check_when_unknown(
    document: StoryDocument,
    record_id: str,
    when: list[Span],
    deleted_ids: set[str],
) -> list[Problem]:
    legal_event = _ids_for_kinds(document, ("event",))
    legal_set = set(legal_event)
    unknown: list[str] = []
    for eid in _event_ids_in_when(when):
        if eid not in legal_set and eid not in deleted_ids:
            if not any(v == eid for v in unknown):
                unknown.append(eid)
    if not unknown:
        return []
    return [
        Problem(
            code="unknown_id",
            message=(
                f"{record_id} uses Event ids as time points in when that do not "
                f"exist: {', '.join(unknown)}."
            ),
            record_id=record_id,
            field="when",
            ids=unknown,
            legal_ids=legal_event,
        )
    ]


def _check_story_unit_ids(
    document: StoryDocument,
    deleted_ids: set[str],
) -> list[Problem]:
    legal_unit = _ids_for_kinds(document, ("unit",))
    return _unknown_in_list(
        record_id=None,
        field="unit_ids",
        values=document.unit_ids,
        legal_ids=legal_unit,
        legal_set=set(legal_unit),
        deleted_ids=deleted_ids,
    )


def _find_duplicate_ids(document: StoryDocument) -> list[Problem]:
    seen: dict[str, int] = {}
    for kind in DOCUMENT_LISTS:
        for rec in getattr(document, DOCUMENT_LISTS[kind]):
            seen[rec.id] = seen.get(rec.id, 0) + 1
    problems: list[Problem] = []
    for record_id, count in sorted(seen.items()):
        if count > 1:
            problems.append(
                Problem(
                    code="duplicate_id",
                    message=f"More than one record has the id {record_id}.",
                    record_id=record_id,
                    ids=[record_id],
                )
            )
    return problems


def _find_blank_primary_text(document: StoryDocument) -> list[Problem]:
    problems: list[Problem] = []
    for kind, attr in DOCUMENT_LISTS.items():
        field_name = PRIMARY_TEXT_FIELDS[kind]
        for rec in getattr(document, attr):
            text = getattr(rec, field_name)
            if not text or text.isspace():
                problems.append(
                    Problem(
                        code="blank_primary_text",
                        message=f"{rec.id} has a blank {field_name}.",
                        record_id=rec.id,
                        field=field_name,
                    )
                )
    return problems


def _find_assertion_needs_two(document: StoryDocument) -> list[Problem]:
    problems: list[Problem] = []
    for assertion in document.assertions:
        named: set[str] = set()
        named.update(assertion.entity_ids)
        named.update(assertion.event_ids)
        named.update(assertion.arc_ids)
        if len(named) < 2:
            problems.append(
                Problem(
                    code="assertion_needs_two",
                    message=(
                        f"{assertion.id} names fewer than two records. An "
                        "Assertion names at least two Entities, Events, or Arcs."
                    ),
                    record_id=assertion.id,
                    ids=sorted(named),
                )
            )
    return problems


def _find_unit_placement_problems(document: StoryDocument) -> list[Problem]:
    problems: list[Problem] = []
    for unit in document.units:
        story_count = document.unit_ids.count(unit.id)
        child_refs = [
            parent.id
            for parent in document.units
            for cid in parent.child_ids
            if cid == unit.id
        ]
        total = story_count + len(child_refs)
        if total == 0:
            problems.append(
                Problem(
                    code="unit_not_placed",
                    message=(
                        f"{unit.id} is in no list. A Narrative Unit is in the "
                        "story's unit_ids or in one unit's child_ids."
                    ),
                    record_id=unit.id,
                )
            )
        elif total > 1:
            referring: list[str] = ["story"] * story_count + child_refs
            problems.append(
                Problem(
                    code="unit_placed_twice",
                    message=(
                        f"{unit.id} is listed more than once, in: "
                        f"{', '.join(referring)}. A Narrative Unit is in exactly "
                        "one list, once."
                    ),
                    record_id=unit.id,
                    referring=referring,
                )
            )
    return problems


def _find_unit_contains_itself(document: StoryDocument) -> list[Problem]:
    units = _units_by_id(document)
    problems: list[Problem] = []

    for unit in document.units:
        unit_id = unit.id
        if unit_id in unit.child_ids:
            problems.append(
                Problem(
                    code="unit_contains_itself",
                    message=f"{unit_id} lists itself in child_ids.",
                    record_id=unit_id,
                    field="child_ids",
                    ids=[unit_id, unit_id],
                )
            )
            continue

        def visit(root_id: str, current: str, path: list[str]) -> list[str] | None:
            if current == root_id:
                return path + [root_id]
            child = units.get(current)
            if child is None:
                return None
            for cid in child.child_ids:
                if cid in path:
                    continue
                found = visit(root_id, cid, path + [current])
                if found is not None:
                    return found
            return None

        for cid in unit.child_ids:
            cycle = visit(unit_id, cid, [unit_id])
            if cycle is not None:
                problems.append(
                    Problem(
                        code="unit_contains_itself",
                        message=(
                            f"{unit_id} contains itself through child_ids: "
                            f"{' > '.join(cycle)}."
                        ),
                        record_id=unit_id,
                        field="child_ids",
                        ids=cycle,
                    )
                )
                break
    return problems


def _find_unit_type_problems(document: StoryDocument) -> list[Problem]:
    """A section sits in a scene, and a scene's children are sections."""
    units = _units_by_id(document)
    parent_of: dict[str, str | None] = {}
    for unit_id in document.unit_ids:
        parent_of.setdefault(unit_id, None)
    for unit in document.units:
        for child_id in unit.child_ids:
            parent_of[child_id] = unit.id
    problems: list[Problem] = []
    for unit in document.units:
        parent_id = parent_of.get(unit.id)
        parent = units.get(parent_id) if parent_id else None
        if unit.type == "section":
            if unit.child_ids:
                problems.append(
                    _type_problem(
                        unit.id,
                        (
                            f"{unit.id} is a section and has units inside it. "
                            "A section has no children."
                        ),
                    )
                )
            if parent is None or parent.type != "scene":
                problems.append(
                    _type_problem(
                        unit.id,
                        (
                            f"{unit.id} is a section and its parent is not a "
                            "scene. A section sits inside a scene."
                        ),
                    )
                )
            continue
        if unit.type == "scene":
            for child_id in unit.child_ids:
                child = units.get(child_id)
                if child is not None and child.type != "section":
                    problems.append(
                        _type_problem(
                            unit.id,
                            (
                                f"{unit.id} is a scene and {child.id} is not a "
                                "section. A scene's children are sections."
                            ),
                        )
                    )
                    break
            if parent is not None and parent.type != "":
                problems.append(
                    _type_problem(
                        unit.id,
                        (
                            f"{unit.id} is a scene inside {parent.id}. A scene "
                            "sits on the story or inside an ordinary unit."
                        ),
                    )
                )
            continue
        for child_id in unit.child_ids:
            child = units.get(child_id)
            if child is not None and child.type == "section":
                problems.append(
                    _type_problem(
                        unit.id,
                        (
                            f"{unit.id} contains {child.id}, a section. A "
                            "section sits inside a scene."
                        ),
                    )
                )
                break
    return problems


def _type_problem(unit_id: str, message: str) -> Problem:
    return Problem(
        code="unit_type",
        message=message,
        record_id=unit_id,
        field="type",
    )


def _id_lists(record: Record) -> list[tuple[str, list[str]]]:
    """The lists of ids on a record that must not repeat an id.

    A unit's `child_ids` is not here: `unit_placed_twice` covers it, with a unit
    that sits in two different lists.
    """
    if isinstance(record, Assertion):
        return [
            ("entity_ids", record.entity_ids),
            ("event_ids", record.event_ids),
            ("arc_ids", record.arc_ids),
        ]
    if isinstance(record, Event):
        return [("entity_ids", record.entity_ids)]
    if isinstance(record, Arc):
        return [("event_ids", record.event_ids)]
    if isinstance(record, NarrativeUnit):
        return [("subject_ids", record.subject_ids)]
    return []


def _find_duplicates_in_lists(document: StoryDocument) -> list[Problem]:
    problems: list[Problem] = []
    for record in _all_records(document):
        for field, values in _id_lists(record):
            repeated: list[str] = []
            seen: set[str] = set()
            for value in values:
                if value in seen:
                    _append_unique(repeated, value)
                seen.add(value)
            if repeated:
                problems.append(
                    Problem(
                        code="duplicate_in_list",
                        message=(
                            f"{record.id} lists ids more than once in {field}: "
                            f"{', '.join(repeated)}. List each id once."
                        ),
                        record_id=record.id,
                        field=field,
                        ids=repeated,
                    )
                )
    return problems


def _find_ranges_that_start_after_they_end(document: StoryDocument) -> list[Problem]:
    """Only a range between two timestamps is checked.

    An Event bound depends on that Event's own spans. docs/story-bible.md lists
    the unchecked case as a known issue.
    """
    problems: list[Problem] = []
    for record in _all_records(document):
        if not isinstance(record, (Property, Assertion, Event)):
            continue
        for span in record.when:
            if not isinstance(span, RangeSpan):
                continue
            start, end = span.start, span.end
            if not isinstance(start, TimestampPoint):
                continue
            if not isinstance(end, TimestampPoint):
                continue
            if timestamp_value(start.timestamp) > timestamp_value(end.timestamp):
                problems.append(
                    Problem(
                        code="range_start_after_end",
                        message=(
                            f"{record.id} has a range in when that starts after "
                            f"it ends: start {start.timestamp}, end {end.timestamp}."
                        ),
                        record_id=record.id,
                        field="when",
                    )
                )
    return problems


def _find_at_spans_that_need_an_edge(document: StoryDocument) -> list[Problem]:
    """An `at` that names an Event and gives no `edge` is refused.

    A `range` bound may leave `edge` out: its place in the span says which end
    is meant. An `at` has no such place, and the named Event may later become
    a period, so the span has to say which end it means.
    """
    problems: list[Problem] = []
    for record in _all_records(document):
        if not isinstance(record, (Property, Assertion, Event)):
            continue
        for index, span in enumerate(record.when):
            if not isinstance(span, AtSpan) or not isinstance(span.at, EventPoint):
                continue
            if span.at.edge is not None:
                continue
            problems.append(
                Problem(
                    code="at_needs_edge",
                    message=(
                        f"{record.id} has an at span in when at position {index} "
                        f"that names {span.at.event_id} and gives no edge. "
                        f"edge must be start or end."
                    ),
                    record_id=record.id,
                    field="when",
                    ids=[span.at.event_id],
                )
            )
    return problems


def _find_order_spans_not_on_events(document: StoryDocument) -> list[Problem]:
    """An order span records an order, and only an Event holds one.

    A Property or an Assertion says when a claim holds. The refusal names the
    record, the span's position, and the Event that span names when it names one.
    """
    problems: list[Problem] = []
    for record in _all_records(document):
        if not isinstance(record, (Property, Assertion)):
            continue
        for index, span in enumerate(record.when):
            if not isinstance(span, (AfterSpan, BeforeSpan)):
                continue
            point = span.after if isinstance(span, AfterSpan) else span.before
            named = (
                f" that names {point.event_id}" if isinstance(point, EventPoint) else ""
            )
            article = "an" if isinstance(span, AfterSpan) else "a"
            problems.append(
                Problem(
                    code="order_span_not_on_event",
                    message=(
                        f"{record.id} has {article} {span.kind} span in when "
                        f"at position {index}{named}. "
                        f"An order span is only on an Event."
                    ),
                    record_id=record.id,
                    field="when",
                    ids=[point.event_id] if isinstance(point, EventPoint) else [],
                )
            )
    return problems


def _order_edge(span: AfterSpan | BeforeSpan) -> Literal["start", "end"] | None:
    """The end an order span names. A missing edge is the range default."""
    point = span.after if isinstance(span, AfterSpan) else span.before
    if not isinstance(point, EventPoint):
        return None
    if point.edge is not None:
        return point.edge
    return "end" if isinstance(span, AfterSpan) else "start"


def _spans_naming(event: Event, other_id: str) -> list[AfterSpan | BeforeSpan] | None:
    """Order spans on `event` that name `other_id`.

    None when some other kind of span names it too, so the cycle is not one
    order written on both Events.
    """
    found: list[AfterSpan | BeforeSpan] = []
    for span in event.when:
        if other_id not in [point.event_id for point in _event_points(span)]:
            continue
        if not isinstance(span, (AfterSpan, BeforeSpan)):
            return None
        found.append(span)
    return found


def _same_recorded_order(left: Event, right: Event) -> bool:
    """True when the two Events state one precedence, one `before` and one `after`.

    Defaults count: `after` with no edge is the named Event's end, and `before`
    with no edge is its start. Edges that name different ends are a different
    cycle, not the same order written twice.
    """
    left_spans = _spans_naming(left, right.id)
    right_spans = _spans_naming(right, left.id)
    if left_spans is None or right_spans is None:
        return False
    if len(left_spans) != 1 or len(right_spans) != 1:
        return False
    one, two = left_spans[0], right_spans[0]
    if isinstance(one, BeforeSpan) and isinstance(two, AfterSpan):
        return _order_edge(one) == "start" and _order_edge(two) == "end"
    if isinstance(one, AfterSpan) and isinstance(two, BeforeSpan):
        return _order_edge(one) == "end" and _order_edge(two) == "start"
    return False


def _already_recorded_on(
    event_id: str, chain: list[str], events: dict[str, Event]
) -> str | None:
    """The other Event, when this cycle is one order written on both."""
    if len(chain) != 3 or chain[0] != event_id or chain[2] != event_id:
        return None
    other_id = chain[1]
    if other_id == event_id:
        return None
    event = events.get(event_id)
    other = events.get(other_id)
    if event is None or other is None:
        return None
    if not _same_recorded_order(event, other):
        return None
    return other_id


def unit_and_units_below(document: StoryDocument, unit_id: str) -> list[str]:
    """The unit and every unit reached through its snapshot `child_ids`.

    The same links the containment check walks. A unit the snapshot does not
    hold contributes nothing, because a guard needs a row that already exists.
    """
    units = _units_by_id(document)
    if unit_id not in units:
        return []
    ordered: list[str] = []
    seen: set[str] = set()
    pending: list[str] = [unit_id]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        ordered.append(current)
        unit = units.get(current)
        if unit is None:
            continue
        pending.extend(reversed(unit.child_ids))
    return ordered


def event_ids_in_spans(spans: Iterable[Span]) -> list[str]:
    """Event ids used as time points, in order, without duplicates."""
    return _event_ids_in_when(spans)


def events_reached_by_time_points(document: StoryDocument, event_id: str) -> list[str]:
    """The event and every event its snapshot reaches by following time points.

    One direction, the direction a span records. This is the walk the span-cycle
    check uses, kept going instead of stopping at the first return to the start.
    """
    events = _events_by_id(document)
    if event_id not in events:
        return []
    ordered: list[str] = []
    seen: set[str] = set()
    pending: list[str] = [event_id]
    while pending:
        current = pending.pop()
        if current in seen or current not in events:
            continue
        seen.add(current)
        ordered.append(current)
        pending.extend(reversed(_event_ids_in_when(events[current].when)))
    return ordered


def events_on_order_chain(document: StoryDocument, event_id: str) -> list[str]:
    """Events the document connects to this one in either direction.

    A time point on any span is an undirected edge. The chain qualifies when
    an Event on it has an `after` or a `before`, whether that span names an
    Event or a timestamp: the order check reads both. With none, the result
    is empty: a chain of time spans alone is not this guard. The event itself
    is included when the chain qualifies. An event the document does not hold
    is empty.
    """
    events = _events_by_id(document)
    if event_id not in events:
        return []
    neighbors: dict[str, set[str]] = {event.id: set() for event in document.events}
    ordered_events: set[str] = set()
    for event in document.events:
        for span in event.when:
            if isinstance(span, (AfterSpan, BeforeSpan)):
                ordered_events.add(event.id)
            for point in _event_points(span):
                other = point.event_id
                if other == event.id or other not in neighbors:
                    continue
                neighbors[event.id].add(other)
                neighbors[other].add(event.id)
    index = {event.id: position for position, event in enumerate(document.events)}
    ordered: list[str] = []
    seen: set[str] = set()
    pending_events: deque[str] = deque([event_id])
    has_order = False
    while pending_events:
        current = pending_events.popleft()
        if current in seen:
            continue
        seen.add(current)
        ordered.append(current)
        if current in ordered_events:
            has_order = True
        linked = sorted(neighbors[current], key=lambda item: index.get(item, 0))
        for other in linked:
            if other not in seen:
                pending_events.append(other)
    if not has_order:
        return []
    return ordered


def _span_cycle_chain(event_id: str, events: dict[str, Event]) -> list[str] | None:
    start = events.get(event_id)
    if start is None:
        return None
    if event_id in _event_ids_in_when(start.when):
        return [event_id, event_id]

    def explore(current: str, stack: list[str]) -> list[str] | None:
        current_event = events.get(current)
        if current_event is None:
            return None
        for ref in _event_ids_in_when(current_event.when):
            if ref == event_id:
                return stack + [current, event_id]
            if ref in stack:
                continue
            found = explore(ref, stack + [current])
            if found is not None:
                return found
        return None

    for ref in _event_ids_in_when(start.when):
        if ref in events:
            chain = explore(ref, [event_id])
            if chain is not None:
                return chain
    return None


def _find_span_cycles(document: StoryDocument) -> list[Problem]:
    events = _events_by_id(document)
    problems: list[Problem] = []
    for event in document.events:
        chain = _span_cycle_chain(event.id, events)
        if chain is None:
            continue
        other = _already_recorded_on(event.id, chain, events)
        if other is None:
            message = (
                f"{event.id} uses Events as time points that lead back "
                f"to it: {' > '.join(chain)}."
            )
        else:
            message = (
                f"The order between {event.id} and {other} is already "
                f"recorded on {other}."
            )
        problems.append(
            Problem(
                code="span_cycle",
                message=message,
                record_id=event.id,
                field="when",
                ids=chain,
            )
        )
    return problems


class _Moment(NamedTuple):
    event_id: str
    edge: Literal["start", "end"]


class _SpanUse(NamedTuple):
    holder_id: str
    position: int


class _Bound(NamedTuple):
    """One side of a moment's time, and how the check reached it.

    ``events`` runs from the event a timestamp comes from to this moment.
    ``spans`` are the order spans that carried it. A timestamp written on a
    span adds no event of its own.
    """

    timestamp: str
    events: tuple[str, ...]
    spans: tuple[_SpanUse, ...]


def _extend_bound(bound: _Bound, event_id: str, span: _SpanUse | None) -> _Bound:
    events = bound.events
    if not events or events[-1] != event_id:
        events = (*events, event_id)
    spans = bound.spans
    if span is not None and span not in spans:
        spans = (*spans, span)
    return _Bound(bound.timestamp, events, spans)


def _chain_between(lower: _Bound, upper: _Bound) -> tuple[str, ...]:
    """Events from the later timestamp to the earlier one, meeting in the middle."""
    head = list(lower.events)
    tail = list(upper.events)
    if head and tail and head[-1] == tail[-1]:
        tail = tail[:-1]
    tail.reverse()
    walked: list[str] = []
    for event_id in [*head, *tail]:
        if event_id not in walked:
            walked.append(event_id)
    return tuple(walked)


def _time_spans(event: Event) -> list[AtSpan | RangeSpan]:
    return [span for span in event.when if isinstance(span, (AtSpan, RangeSpan))]


def _stored_edge(
    point: EventPoint, place: Literal["start", "end", "at"]
) -> Literal["start", "end"] | None:
    """Which end of the named Event this point means. An `at` must say."""
    if point.edge is not None:
        return point.edge
    if place == "start":
        return "end"
    if place == "end":
        return "start"
    return None


def _find_order_contradictions(document: StoryDocument) -> list[Problem]:
    """An order span that cannot hold with the timestamps the story records.

    The four facts in the Story Bible doc, and nothing else. A crossed bound
    is not published, so one contradiction does not mark an unrelated span,
    and a chain with no order span is not a refusal.
    """
    known = _events_by_id(document)
    lowers: dict[_Moment, _Bound] = {}
    uppers: dict[_Moment, _Bound] = {}
    # The first witness for each span and pair of timestamps.
    found: dict[tuple[str, int, str, str], tuple[str, ...]] = {}
    pending: deque[tuple[Literal["lower", "upper"], _Moment]] = deque()
    lower_of: defaultdict[_Moment, list[tuple[_Moment, _SpanUse | None]]] = defaultdict(
        list
    )
    upper_of: defaultdict[_Moment, list[tuple[_Moment, _SpanUse | None]]] = defaultdict(
        list
    )

    def record(lower: _Bound, upper: _Bound) -> None:
        if not lower.spans and not upper.spans:
            return
        walked = _chain_between(lower, upper)
        seen: list[_SpanUse] = []
        for span in (*lower.spans, *upper.spans):
            if span not in seen:
                seen.append(span)
        for span in seen:
            key = (span.holder_id, span.position, lower.timestamp, upper.timestamp)
            found.setdefault(key, walked)

    def offer_lower(moment: _Moment, bound: _Bound) -> None:
        upper = uppers.get(moment)
        if upper is not None and bound.timestamp > upper.timestamp:
            record(bound, upper)
            return
        current = lowers.get(moment)
        if current is not None and bound.timestamp <= current.timestamp:
            return
        lowers[moment] = bound
        pending.append(("lower", moment))

    def offer_upper(moment: _Moment, bound: _Bound) -> None:
        lower = lowers.get(moment)
        if lower is not None and bound.timestamp < lower.timestamp:
            record(lower, bound)
            return
        current = uppers.get(moment)
        if current is not None and bound.timestamp >= current.timestamp:
            return
        uppers[moment] = bound
        pending.append(("upper", moment))

    def pin(moment: _Moment, timestamp: str) -> None:
        bound = _Bound(normalized_timestamp(timestamp), (moment.event_id,), ())
        offer_lower(moment, bound)
        offer_upper(moment, bound)

    def link_equal(left: _Moment, right: _Moment) -> None:
        lower_of[left].append((right, None))
        lower_of[right].append((left, None))
        upper_of[left].append((right, None))
        upper_of[right].append((left, None))

    for event in document.events:
        start = _Moment(event.id, "start")
        end = _Moment(event.id, "end")
        time_spans = _time_spans(event)
        if len(time_spans) == 1 and isinstance(time_spans[0], AtSpan):
            link_equal(start, end)
            point = time_spans[0].at
            if isinstance(point, EventPoint):
                edge = _stored_edge(point, "at")
                if edge is not None and point.event_id in known:
                    link_equal(start, _Moment(point.event_id, edge))
        elif len(time_spans) == 1 and isinstance(time_spans[0], RangeSpan):
            only_range = time_spans[0]
            if isinstance(only_range.start, EventPoint):
                edge = _stored_edge(only_range.start, "start")
                if edge is not None and only_range.start.event_id in known:
                    link_equal(start, _Moment(only_range.start.event_id, edge))
            if isinstance(only_range.end, EventPoint):
                edge = _stored_edge(only_range.end, "end")
                if edge is not None and only_range.end.event_id in known:
                    link_equal(end, _Moment(only_range.end.event_id, edge))
        for position, order_span in enumerate(event.when):
            if not isinstance(order_span, (AfterSpan, BeforeSpan)):
                continue
            use = _SpanUse(event.id, position)
            order_point = (
                order_span.after
                if isinstance(order_span, AfterSpan)
                else order_span.before
            )
            held = start if isinstance(order_span, AfterSpan) else end
            if isinstance(order_point, TimestampPoint):
                continue
            edge = _order_edge(order_span)
            if edge is None or order_point.event_id not in known:
                continue
            named = _Moment(order_point.event_id, edge)
            if isinstance(order_span, AfterSpan):
                # start(holder) >= the named moment, read in both directions.
                lower_of[named].append((held, use))
                upper_of[held].append((named, use))
            else:
                # end(holder) <= the named moment.
                upper_of[named].append((held, use))
                lower_of[held].append((named, use))

    for event in document.events:
        start = _Moment(event.id, "start")
        end = _Moment(event.id, "end")
        time_spans = _time_spans(event)
        if len(time_spans) == 1 and isinstance(time_spans[0], AtSpan):
            point = time_spans[0].at
            if isinstance(point, TimestampPoint):
                pin(start, point.timestamp)
                pin(end, point.timestamp)
        elif len(time_spans) == 1 and isinstance(time_spans[0], RangeSpan):
            only_range = time_spans[0]
            if isinstance(only_range.start, TimestampPoint):
                pin(start, only_range.start.timestamp)
            if isinstance(only_range.end, TimestampPoint):
                pin(end, only_range.end.timestamp)
        else:
            for time_span in time_spans:
                points: list[TimePoint | None]
                if isinstance(time_span, AtSpan):
                    points = [time_span.at]
                else:
                    points = [time_span.start, time_span.end]
                for bound_point in points:
                    if not isinstance(bound_point, TimestampPoint):
                        continue
                    stamp = normalized_timestamp(bound_point.timestamp)
                    came = _Bound(stamp, (event.id,), ())
                    offer_upper(start, came)
                    offer_lower(end, came)

    def drain() -> None:
        while pending:
            kind, moment = pending.popleft()
            if kind == "lower":
                bound = lowers.get(moment)
                if bound is None:
                    continue
                if moment.edge == "start":
                    offer_lower(_Moment(moment.event_id, "end"), bound)
                for dest, used in lower_of.get(moment, []):
                    offer_lower(dest, _extend_bound(bound, dest.event_id, used))
            else:
                bound = uppers.get(moment)
                if bound is None:
                    continue
                if moment.edge == "end":
                    offer_upper(_Moment(moment.event_id, "start"), bound)
                for dest, used in upper_of.get(moment, []):
                    offer_upper(dest, _extend_bound(bound, dest.event_id, used))

    drain()

    for event in document.events:
        for position, order_span in enumerate(event.when):
            if not isinstance(order_span, (AfterSpan, BeforeSpan)):
                continue
            order_point = (
                order_span.after
                if isinstance(order_span, AfterSpan)
                else order_span.before
            )
            if not isinstance(order_point, TimestampPoint):
                continue
            use = _SpanUse(event.id, position)
            bound = _Bound(
                normalized_timestamp(order_point.timestamp),
                (event.id,),
                (use,),
            )
            if isinstance(order_span, AfterSpan):
                offer_lower(_Moment(event.id, "start"), bound)
            else:
                offer_upper(_Moment(event.id, "end"), bound)

    drain()

    problems: list[Problem] = []
    order = {event.id: position for position, event in enumerate(document.events)}

    def sort_key(
        item: tuple[tuple[str, int, str, str], tuple[str, ...]],
    ) -> tuple[int, int, str, str]:
        holder, position, low, high = item[0]
        return (order.get(holder, 0), position, low, high)

    for (holder, position, low, high), walked in sorted(found.items(), key=sort_key):
        holder_event = known.get(holder)
        if holder_event is None or position >= len(holder_event.when):
            continue
        held_span = holder_event.when[position]
        if not isinstance(held_span, (AfterSpan, BeforeSpan)):
            continue
        article = "an" if isinstance(held_span, AfterSpan) else "a"
        problems.append(
            Problem(
                code="order_contradicted",
                message=(
                    f"{holder} has {article} {held_span.kind} span in when at "
                    f"position {position} that cannot hold: {low} is after {high}."
                ),
                record_id=holder,
                field="when",
                ids=list(walked),
            )
        )
    return problems


def _note_reference(
    found: dict[str, list[tuple[str, str]]], target: str, source: str, field: str
) -> None:
    rows = found.setdefault(target, [])
    if (source, field) not in rows:
        rows.append((source, field))


def reference_fields(document: StoryDocument) -> dict[str, list[tuple[str, str]]]:
    """Each id a record names, with the record and the field that names it.

    The story is the source ``story`` when ``unit_ids`` names the id. A field
    that names the same id twice is listed once. This is the walk a delete
    uses, and the walk a named-by read uses.
    """
    found: dict[str, list[tuple[str, str]]] = {}
    for prop in document.properties:
        _note_reference(found, prop.entity_id, prop.id, "entity_id")
        if prop.caused_by:
            _note_reference(found, prop.caused_by, prop.id, "caused_by")
        for eid in _event_ids_in_when(prop.when):
            _note_reference(found, eid, prop.id, "when")
    for assertion in document.assertions:
        for eid in assertion.entity_ids:
            _note_reference(found, eid, assertion.id, "entity_ids")
        for eid in assertion.event_ids:
            _note_reference(found, eid, assertion.id, "event_ids")
        for aid in assertion.arc_ids:
            _note_reference(found, aid, assertion.id, "arc_ids")
        if assertion.caused_by:
            _note_reference(found, assertion.caused_by, assertion.id, "caused_by")
        for eid in _event_ids_in_when(assertion.when):
            _note_reference(found, eid, assertion.id, "when")
    for event in document.events:
        for eid in event.entity_ids:
            _note_reference(found, eid, event.id, "entity_ids")
        for eid in _event_ids_in_when(event.when):
            _note_reference(found, eid, event.id, "when")
    for arc in document.arcs:
        for eid in arc.event_ids:
            _note_reference(found, eid, arc.id, "event_ids")
    for unit in document.units:
        for cid in unit.child_ids:
            _note_reference(found, cid, unit.id, "child_ids")
        for sid in unit.subject_ids:
            _note_reference(found, sid, unit.id, "subject_ids")
    for uid in document.unit_ids:
        _note_reference(found, uid, "story", "unit_ids")
    return found


def _build_referrers(document: StoryDocument) -> dict[str, list[str]]:
    referrers: dict[str, list[str]] = {}
    for target, pairs in reference_fields(document).items():
        sources: list[str] = []
        for source, _field in pairs:
            if source not in sources:
                sources.append(source)
        referrers[target] = sources
    return referrers


def _find_delete_still_named(
    document: StoryDocument,
    deleted_ids: set[str],
) -> list[Problem]:
    if not deleted_ids:
        return []
    referrers = _build_referrers(document)
    problems: list[Problem] = []
    for deleted_id in sorted(deleted_ids):
        refs = sorted(
            set(referrers.get(deleted_id, [])), key=lambda x: (x != "story", x)
        )
        if refs:
            problems.append(
                Problem(
                    code="delete_still_named",
                    message=(
                        f"{deleted_id} cannot be deleted while other records "
                        f"name it: {', '.join(refs)}. Edit or delete those first."
                    ),
                    record_id=deleted_id,
                    ids=[deleted_id],
                    referring=refs,
                )
            )
    return problems


def check_document(
    document: StoryDocument,
    deleted_ids: Collection[str] = (),
) -> list[Problem]:
    """Return every rule violation, in a deterministic order, or an empty list."""
    # An id the writes deleted and then created again is a record of the document.
    deleted_set = set(deleted_ids) - set(_ids_for_kinds(document, _ALL_KINDS))
    problems: list[Problem] = []

    problems.extend(_find_duplicate_ids(document))
    problems.extend(_find_blank_primary_text(document))

    for kind in DOCUMENT_LISTS:
        for rec in getattr(document, DOCUMENT_LISTS[kind]):
            problems.extend(_check_unknown_ids_for_record(document, rec, deleted_set))

    problems.extend(_check_story_unit_ids(document, deleted_set))
    problems.extend(_find_delete_still_named(document, deleted_set))
    problems.extend(_find_assertion_needs_two(document))
    problems.extend(_find_unit_placement_problems(document))
    problems.extend(_find_unit_contains_itself(document))
    problems.extend(_find_unit_type_problems(document))
    problems.extend(_find_duplicates_in_lists(document))
    problems.extend(_find_ranges_that_start_after_they_end(document))
    problems.extend(_find_at_spans_that_need_an_edge(document))
    problems.extend(_find_order_spans_not_on_events(document))
    cycles = _find_span_cycles(document)
    problems.extend(cycles)
    # A cycle has no consistent times. The cycle refusal names that chain.
    if not cycles:
        problems.extend(_find_order_contradictions(document))

    return problems
