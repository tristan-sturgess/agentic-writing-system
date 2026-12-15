"""Tests for Story Bible rule checking."""

from __future__ import annotations

import pytest

from agentic_writing_system.story_bible.records import (
    AfterSpan,
    Assertion,
    AtSpan,
    BeforeSpan,
    Entity,
    Event,
    EventPoint,
    NarrativeUnit,
    RangeSpan,
    StoryDocument,
    TimestampPoint,
)
from agentic_writing_system.story_bible.rules import (
    Problem,
    check_document,
    named_ids,
    story_named_ids,
)
from tests.story_bible.examples import valid_document


def test_valid_document_has_no_problems() -> None:
    assert check_document(valid_document()) == []


def test_named_ids_and_story_named_ids() -> None:
    doc = valid_document()
    prop = doc.properties[0]
    ids = named_ids(prop)
    assert "entity_mara" in ids
    assert "event_arrival" in ids
    assert len(ids) == len(set(ids))
    assert story_named_ids(doc) == ["unit_act_one"]


def test_duplicate_id() -> None:
    doc = valid_document()
    dup = Entity(id="entity_mara", name="Duplicate Mara")
    doc.entities.append(dup)
    problems = check_document(doc)
    assert len(problems) == 1
    assert problems[0].code == "duplicate_id"
    assert problems[0].ids == ["entity_mara"]


def test_blank_primary_text() -> None:
    doc = valid_document()
    doc.events[0].title = "   "
    problems = check_document(doc)
    p = next(x for x in problems if x.code == "blank_primary_text")
    assert p.record_id == "event_arrival"
    assert p.field == "title"


def test_unknown_id_entity_ids() -> None:
    doc = valid_document()
    doc.events[0].entity_ids = ["entity_missing"]
    problems = check_document(doc)
    p = next(x for x in problems if x.code == "unknown_id" and x.field == "entity_ids")
    assert p.record_id == "event_arrival"
    assert p.ids == ["entity_missing"]
    assert "entity_mara" in p.legal_ids
    assert "entity_john" in p.legal_ids


def test_unknown_id_story_unit_ids() -> None:
    doc = valid_document()
    doc.unit_ids = ["unit_missing"]
    p = next(x for x in check_document(doc) if x.code == "unknown_id")
    assert p.record_id is None
    assert p.field == "unit_ids"
    assert p.ids == ["unit_missing"]
    assert "unit_act_one" in p.legal_ids


def test_delete_still_named() -> None:
    doc = valid_document()
    doc.events = [e for e in doc.events if e.id != "event_arrival"]
    problems = check_document(doc, deleted_ids=["event_arrival"])
    assert {x.code for x in problems} == {"delete_still_named"}
    p = problems[0]
    assert p.record_id == "event_arrival"
    assert p.referring == [
        "arc_mara_leaves",
        "assertion_letter_follows_arrival",
        "event_the_letter",
        "prop_mara_distrustful",
    ]
    assert "arc_mara_leaves" in p.message


def test_deleted_unit_still_in_unit_ids_names_the_story() -> None:
    doc = valid_document()
    doc.units = [u for u in doc.units if u.id == "unit_chapter_one"]
    problems = check_document(doc, deleted_ids=["unit_act_one"])
    p = next(x for x in problems if x.code == "delete_still_named")
    assert p.referring == ["story"]


def test_an_id_deleted_and_created_again_is_not_a_refused_delete() -> None:
    doc = valid_document()
    assert check_document(doc, deleted_ids=["event_arrival"]) == []


def test_assertion_needs_two() -> None:
    doc = valid_document()
    doc.assertions.append(
        Assertion(
            id="assertion_lonely",
            entity_ids=["entity_mara"],
            statement="Only one.",
        )
    )
    p = next(x for x in check_document(doc) if x.code == "assertion_needs_two")
    assert p.record_id == "assertion_lonely"


def test_unit_not_placed() -> None:
    doc = valid_document()
    doc.units.append(NarrativeUnit(id="unit_orphan", title="Orphan"))
    p = next(x for x in check_document(doc) if x.code == "unit_not_placed")
    assert p.record_id == "unit_orphan"


def test_unit_placed_twice() -> None:
    doc = valid_document()
    doc.unit_ids.append("unit_chapter_one")
    p = next(x for x in check_document(doc) if x.code == "unit_placed_twice")
    assert p.record_id == "unit_chapter_one"
    assert "story" in p.referring
    assert "unit_act_one" in p.referring


def test_a_scene_holds_sections_and_an_ordinary_unit_does_not() -> None:
    doc = valid_document()
    scene = NarrativeUnit(
        id="unit_scene",
        title="The gate",
        type="scene",
        child_ids=["unit_meet", "unit_fight"],
    )
    meet = NarrativeUnit(id="unit_meet", title="They meet", type="section")
    fight = NarrativeUnit(id="unit_fight", title="They fight", type="section")
    doc.units.extend([scene, meet, fight])
    chapter = next(unit for unit in doc.units if unit.id == "unit_chapter_one")
    chapter.child_ids = ["unit_scene"]
    assert check_document(doc) == []

    fight.child_ids = ["unit_meet"]
    nested = next(
        item
        for item in check_document(doc)
        if item.code == "unit_type" and item.record_id == "unit_fight"
    )
    assert nested.field == "type"
    assert "no children" in nested.message
    fight.child_ids = []

    chapter.child_ids = ["unit_meet"]
    scene.child_ids = []
    misplaced = next(
        item
        for item in check_document(doc)
        if item.code == "unit_type" and item.record_id == "unit_meet"
    )
    assert misplaced.field == "type"
    assert "scene" in misplaced.message


def test_unit_contains_itself() -> None:
    doc = valid_document()
    act = next(u for u in doc.units if u.id == "unit_act_one")
    act.child_ids = ["unit_act_one"]
    p = next(x for x in check_document(doc) if x.code == "unit_contains_itself")
    assert p.record_id == "unit_act_one"
    assert p.ids[0] == "unit_act_one"


@pytest.mark.parametrize(
    ("records", "record_id", "field", "values", "repeated"),
    [
        (
            "events",
            "event_arrival",
            "entity_ids",
            ["entity_mara", "entity_john", "entity_mara"],
            ["entity_mara"],
        ),
        (
            "assertions",
            "assertion_mara_john",
            "entity_ids",
            ["entity_mara", "entity_john", "entity_john"],
            ["entity_john"],
        ),
        (
            "assertions",
            "assertion_letter_follows_arrival",
            "event_ids",
            ["event_arrival", "event_the_letter", "event_arrival"],
            ["event_arrival"],
        ),
        (
            "assertions",
            "assertion_mara_leaves_is_maras",
            "arc_ids",
            ["arc_mara_leaves", "arc_mara_leaves"],
            ["arc_mara_leaves"],
        ),
        (
            "arcs",
            "arc_mara_leaves",
            "event_ids",
            ["event_arrival", "event_the_market", "event_arrival", "event_the_market"],
            ["event_arrival", "event_the_market"],
        ),
        (
            "units",
            "unit_chapter_one",
            "subject_ids",
            ["event_arrival", "event_arrival"],
            ["event_arrival"],
        ),
    ],
)
def test_an_id_repeated_in_a_list_is_refused(
    records: str, record_id: str, field: str, values: list[str], repeated: list[str]
) -> None:
    doc = valid_document()
    record = next(r for r in getattr(doc, records) if r.id == record_id)
    setattr(record, field, values)
    problems = check_document(doc)
    assert [p.code for p in problems] == ["duplicate_in_list"]
    assert problems[0].record_id == record_id
    assert problems[0].field == field
    assert problems[0].ids == repeated
    assert record_id in problems[0].message
    assert field in problems[0].message


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("1847-03-05", "1847-03-02"),
        # A date alone is the start of that day.
        ("1847-03-02T10:00", "1847-03-02"),
    ],
)
def test_a_range_that_starts_after_it_ends_is_refused(start: str, end: str) -> None:
    doc = valid_document()
    doc.events[1].when = [
        AtSpan(at=TimestampPoint(timestamp="1847-03-03")),
        RangeSpan(
            start=TimestampPoint(timestamp=start), end=TimestampPoint(timestamp=end)
        ),
    ]
    problems = check_document(doc)
    assert [p.code for p in problems] == ["range_start_after_end"]
    assert problems[0].record_id == "event_the_market"
    assert problems[0].field == "when"
    assert start in problems[0].message
    assert end in problems[0].message


def test_a_range_with_equal_bounds_is_allowed() -> None:
    doc = valid_document()
    doc.properties[0].when = [
        RangeSpan(
            start=TimestampPoint(timestamp="1847-03-02"),
            end=TimestampPoint(timestamp="1847-03-02T00:00:00"),
        )
    ]
    assert check_document(doc) == []


def test_a_range_with_an_event_bound_is_not_checked() -> None:
    doc = valid_document()
    # The market is at 1847-03-03, after this end. The docs list it as a known issue.
    doc.properties[0].when = [
        RangeSpan(
            start=EventPoint(event_id="event_the_market"),
            end=TimestampPoint(timestamp="1847-03-02"),
        )
    ]
    assert check_document(doc) == []


@pytest.mark.parametrize(
    ("records", "record_id"),
    [
        ("properties", "prop_mara_distrustful"),
        ("assertions", "assertion_mara_john"),
        ("events", "event_the_letter"),
    ],
)
def test_an_at_span_that_names_an_event_without_an_edge_is_refused(
    records: str, record_id: str
) -> None:
    doc = valid_document()
    record = next(r for r in getattr(doc, records) if r.id == record_id)
    record.when = [
        AtSpan(at=TimestampPoint(timestamp="1847-03-02")),
        AtSpan(at=EventPoint(event_id="event_the_market")),
    ]
    problems = check_document(doc)
    assert [p.code for p in problems] == ["at_needs_edge"]
    problem = problems[0]
    assert problem.record_id == record_id
    assert problem.field == "when"
    assert problem.ids == ["event_the_market"]
    assert "position 1" in problem.message
    assert "edge must be start or end" in problem.message


def test_an_order_span_on_a_property_is_refused() -> None:
    doc = valid_document()
    doc.properties[0].when = [
        AtSpan(at=TimestampPoint(timestamp="1847-03-02")),
        AfterSpan(after=EventPoint(event_id="event_the_market")),
    ]
    problems = check_document(doc)
    assert [p.code for p in problems] == ["order_span_not_on_event"]
    problem = problems[0]
    assert problem.record_id == "prop_mara_distrustful"
    assert problem.field == "when"
    assert problem.ids == ["event_the_market"]
    assert "position 1" in problem.message
    assert "event_the_market" in problem.message


def test_an_order_span_on_an_assertion_is_refused() -> None:
    doc = valid_document()
    doc.assertions[0].when = [
        BeforeSpan(before=TimestampPoint(timestamp="1847-03-02")),
    ]
    problems = check_document(doc)
    assert [p.code for p in problems] == ["order_span_not_on_event"]
    problem = problems[0]
    assert problem.record_id == "assertion_mara_john"
    assert problem.field == "when"
    assert problem.ids == []
    assert "position 0" in problem.message
    assert "before" in problem.message


def test_span_cycle_self() -> None:
    doc = valid_document()
    arrival = doc.events[0]
    doc.events[0] = arrival.model_copy(
        update={"when": [AtSpan(at=EventPoint(event_id="event_arrival", edge="start"))]}
    )
    problems = check_document(doc)
    assert [p.code for p in problems] == ["span_cycle"]
    p = problems[0]
    assert p.record_id == "event_arrival"
    assert p.field == "when"
    assert p.ids == ["event_arrival", "event_arrival"]


def test_an_order_span_chain_is_a_span_cycle() -> None:
    doc = valid_document()
    doc.events[0] = doc.events[0].model_copy(
        update={"when": [AfterSpan(after=EventPoint(event_id="event_the_market"))]}
    )
    doc.events[1] = doc.events[1].model_copy(
        update={"when": [AfterSpan(after=EventPoint(event_id="event_arrival"))]}
    )
    problems = check_document(doc)
    assert [p.code for p in problems] == ["span_cycle", "span_cycle"]
    arrival = next(p for p in problems if p.record_id == "event_arrival")
    assert arrival.field == "when"
    assert arrival.ids == ["event_arrival", "event_the_market", "event_arrival"]
    assert "already recorded" not in arrival.message


@pytest.mark.parametrize(
    ("arrival_when", "market_when"),
    [
        (
            [BeforeSpan(before=EventPoint(event_id="event_the_market"))],
            [AfterSpan(after=EventPoint(event_id="event_arrival"))],
        ),
        (
            [AfterSpan(after=EventPoint(event_id="event_the_market"))],
            [BeforeSpan(before=EventPoint(event_id="event_arrival"))],
        ),
        (
            [BeforeSpan(before=EventPoint(event_id="event_the_market", edge="start"))],
            [AfterSpan(after=EventPoint(event_id="event_arrival", edge="end"))],
        ),
    ],
)
def test_an_order_written_on_both_events_is_already_recorded(
    arrival_when: list[BeforeSpan | AfterSpan],
    market_when: list[BeforeSpan | AfterSpan],
) -> None:
    doc = valid_document()
    doc.events[0] = doc.events[0].model_copy(update={"when": arrival_when})
    doc.events[1] = doc.events[1].model_copy(update={"when": market_when})
    problems = check_document(doc)
    assert [p.code for p in problems] == ["span_cycle", "span_cycle"]
    arrival = next(p for p in problems if p.record_id == "event_arrival")
    assert "already recorded" in arrival.message
    assert "event_the_market" in arrival.message
    assert "event_the_market" in arrival.ids
    market = next(p for p in problems if p.record_id == "event_the_market")
    assert "already recorded" in market.message
    assert "event_arrival" in market.message
    assert "event_arrival" in market.ids


def test_order_spans_on_different_ends_stay_an_ordinary_cycle() -> None:
    doc = valid_document()
    doc.events[0] = doc.events[0].model_copy(
        update={
            "when": [
                BeforeSpan(before=EventPoint(event_id="event_the_market", edge="end"))
            ]
        }
    )
    doc.events[1] = doc.events[1].model_copy(
        update={
            "when": [AfterSpan(after=EventPoint(event_id="event_arrival", edge="end"))]
        }
    )
    problems = check_document(doc)
    arrival = next(p for p in problems if p.record_id == "event_arrival")
    assert arrival.code == "span_cycle"
    assert "already recorded" not in arrival.message
    assert arrival.ids == ["event_arrival", "event_the_market", "event_arrival"]


def test_span_cycle_chain() -> None:
    doc = valid_document()
    doc.events[0] = doc.events[0].model_copy(
        update={
            "when": [AtSpan(at=EventPoint(event_id="event_the_market", edge="end"))]
        }
    )
    doc.events[1] = doc.events[1].model_copy(
        update={"when": [AtSpan(at=EventPoint(event_id="event_arrival", edge="start"))]}
    )
    problems = check_document(doc)
    assert [p.code for p in problems] == ["span_cycle", "span_cycle"]
    p = next(x for x in problems if x.record_id == "event_arrival")
    assert "event_the_market" in p.ids


def _order_problems(document: StoryDocument) -> list[Problem]:
    return [
        problem
        for problem in check_document(document)
        if problem.code == "order_contradicted"
    ]


def _dated(event_id: str, timestamp: str) -> Event:
    return Event(
        id=event_id,
        title=event_id,
        when=[AtSpan(at=TimestampPoint(timestamp=timestamp))],
    )


def _assert_order(
    problem: Problem,
    holder: str,
    ids: list[str],
    position: int,
    kind: str,
    earlier: str,
    later: str,
) -> None:
    assert problem.record_id == holder
    assert problem.field == "when"
    assert problem.ids == ids
    assert f"position {position}" in problem.message
    assert f"{kind} span" in problem.message
    assert earlier in problem.message
    assert later in problem.message
    assert "cannot hold" in problem.message


def test_an_order_span_is_refused_when_a_later_event_is_dated_earlier() -> None:
    doc = StoryDocument(
        events=[
            _dated("event_arrival", "1847-03-01"),
            Event(
                id="event_departure",
                title="Departure",
                when=[
                    AtSpan(at=TimestampPoint(timestamp="1847-02-01")),
                    AfterSpan(after=EventPoint(event_id="event_arrival")),
                ],
            ),
        ]
    )
    problems = _order_problems(doc)
    assert len(problems) == 1
    _assert_order(
        problems[0],
        "event_departure",
        ["event_arrival", "event_departure"],
        1,
        "after",
        "1847-02-01T00:00:00",
        "1847-03-01T00:00:00",
    )


def test_equal_timestamps_hold_for_an_order_span() -> None:
    doc = StoryDocument(
        events=[
            _dated("event_arrival", "1847-03-01"),
            Event(
                id="event_departure",
                title="Departure",
                when=[
                    AtSpan(at=TimestampPoint(timestamp="1847-03-01")),
                    AfterSpan(after=EventPoint(event_id="event_arrival")),
                ],
            ),
        ]
    )
    assert _order_problems(doc) == []


def test_a_later_date_holds_for_an_order_span() -> None:
    doc = StoryDocument(
        events=[
            _dated("event_arrival", "1847-03-01"),
            Event(
                id="event_departure",
                title="Departure",
                when=[
                    AtSpan(at=TimestampPoint(timestamp="1847-04-01")),
                    AfterSpan(after=EventPoint(event_id="event_arrival")),
                ],
            ),
        ]
    )
    assert _order_problems(doc) == []


def _letter_chain(arrival: str, departure: str) -> StoryDocument:
    return StoryDocument(
        events=[
            _dated("event_arrival", arrival),
            Event(
                id="event_letter",
                title="Letter",
                when=[AfterSpan(after=EventPoint(event_id="event_arrival"))],
            ),
            Event(
                id="event_departure",
                title="Departure",
                when=[
                    AtSpan(at=TimestampPoint(timestamp=departure)),
                    AfterSpan(after=EventPoint(event_id="event_letter")),
                ],
            ),
        ]
    )


def test_an_order_is_carried_through_an_event_with_no_time() -> None:
    """The departure cannot start before the arrival, though the letter has no time."""
    problems = _order_problems(_letter_chain("1847-03-01", "1847-02-01"))
    assert [problem.record_id for problem in problems] == [
        "event_letter",
        "event_departure",
    ]
    chain = ["event_arrival", "event_letter", "event_departure"]
    _assert_order(
        problems[0],
        "event_letter",
        chain,
        0,
        "after",
        "1847-02-01T00:00:00",
        "1847-03-01T00:00:00",
    )
    _assert_order(
        problems[1],
        "event_departure",
        chain,
        1,
        "after",
        "1847-02-01T00:00:00",
        "1847-03-01T00:00:00",
    )
    assert _order_problems(_letter_chain("1847-03-01", "1847-06-01")) == []


def test_moving_either_dated_event_names_the_same_spans() -> None:
    """The holders and the chain do not depend on which date moved."""
    departure_too_early = _order_problems(_letter_chain("1847-03-01", "1847-02-01"))
    arrival_too_late = _order_problems(_letter_chain("1847-07-01", "1847-06-01"))

    def shape(
        problems: list[Problem],
    ) -> list[tuple[str | None, str | None, list[str]]]:
        return [(problem.record_id, problem.field, problem.ids) for problem in problems]

    assert shape(departure_too_early) == shape(arrival_too_late)
    assert "1847-07-01T00:00:00" in arrival_too_late[0].message
    assert "1847-06-01T00:00:00" in arrival_too_late[0].message


def test_a_before_span_is_carried_through_an_event_with_no_time() -> None:
    doc = StoryDocument(
        events=[
            _dated("event_feast", "1847-06-01"),
            Event(
                id="event_letter",
                title="Letter",
                when=[BeforeSpan(before=EventPoint(event_id="event_feast"))],
            ),
            Event(
                id="event_reply",
                title="Reply",
                when=[
                    AtSpan(at=TimestampPoint(timestamp="1847-07-01")),
                    BeforeSpan(before=EventPoint(event_id="event_letter")),
                ],
            ),
        ]
    )
    problems = _order_problems(doc)
    assert [problem.record_id for problem in problems] == [
        "event_letter",
        "event_reply",
    ]
    chain = ["event_reply", "event_letter", "event_feast"]
    _assert_order(
        problems[0],
        "event_letter",
        chain,
        0,
        "before",
        "1847-06-01T00:00:00",
        "1847-07-01T00:00:00",
    )
    _assert_order(
        problems[1],
        "event_reply",
        chain,
        1,
        "before",
        "1847-06-01T00:00:00",
        "1847-07-01T00:00:00",
    )


def test_after_with_edge_start_uses_the_named_events_start() -> None:
    war = Event(
        id="event_war",
        title="War",
        when=[
            RangeSpan(
                start=TimestampPoint(timestamp="1847-03-01"),
                end=TimestampPoint(timestamp="1847-06-01"),
            )
        ],
    )
    during = Event(
        id="event_during",
        title="During",
        when=[
            AtSpan(at=TimestampPoint(timestamp="1847-04-01")),
            AfterSpan(after=EventPoint(event_id="event_war", edge="start")),
        ],
    )
    assert _order_problems(StoryDocument(events=[war, during])) == []

    afterwards = during.model_copy(
        update={
            "id": "event_afterwards",
            "when": [
                AtSpan(at=TimestampPoint(timestamp="1847-04-01")),
                AfterSpan(after=EventPoint(event_id="event_war")),
            ],
        }
    )
    problems = _order_problems(StoryDocument(events=[war, afterwards]))
    assert len(problems) == 1
    _assert_order(
        problems[0],
        "event_afterwards",
        ["event_war", "event_afterwards"],
        1,
        "after",
        "1847-04-01T00:00:00",
        "1847-06-01T00:00:00",
    )


def test_an_order_span_after_a_timestamp_cannot_hold_before_that_date() -> None:
    doc = StoryDocument(
        events=[
            Event(
                id="event_departure",
                title="Departure",
                when=[
                    AtSpan(at=TimestampPoint(timestamp="1847-03-01")),
                    AfterSpan(after=TimestampPoint(timestamp="1847-04-01")),
                ],
            )
        ]
    )
    problems = _order_problems(doc)
    assert len(problems) == 1
    _assert_order(
        problems[0],
        "event_departure",
        ["event_departure"],
        1,
        "after",
        "1847-03-01T00:00:00",
        "1847-04-01T00:00:00",
    )


def test_several_times_must_lie_within_the_events_start_and_end() -> None:
    doc = StoryDocument(
        events=[
            Event(
                id="event_visit",
                title="Visit",
                when=[
                    AtSpan(at=TimestampPoint(timestamp="1847-03-01")),
                    AtSpan(at=TimestampPoint(timestamp="1847-06-01")),
                    BeforeSpan(before=TimestampPoint(timestamp="1847-02-01")),
                ],
            )
        ]
    )
    problems = _order_problems(doc)
    assert len(problems) == 1
    _assert_order(
        problems[0],
        "event_visit",
        ["event_visit"],
        2,
        "before",
        "1847-02-01T00:00:00",
        "1847-06-01T00:00:00",
    )


def test_a_timestamp_reached_through_another_events_time_contradicts_an_order() -> None:
    doc = StoryDocument(
        events=[
            _dated("event_arrival", "1847-06-01"),
            Event(
                id="event_bell",
                title="Bell",
                when=[AtSpan(at=EventPoint(event_id="event_arrival", edge="end"))],
            ),
            Event(
                id="event_departure",
                title="Departure",
                when=[
                    AtSpan(at=TimestampPoint(timestamp="1847-03-01")),
                    AfterSpan(after=EventPoint(event_id="event_bell")),
                ],
            ),
        ]
    )
    problems = _order_problems(doc)
    assert len(problems) == 1
    _assert_order(
        problems[0],
        "event_departure",
        ["event_arrival", "event_bell", "event_departure"],
        1,
        "after",
        "1847-03-01T00:00:00",
        "1847-06-01T00:00:00",
    )


def test_an_order_with_no_timestamps_is_not_refused() -> None:
    doc = StoryDocument(
        events=[
            Event(id="event_arrival", title="Arrival"),
            Event(
                id="event_letter",
                title="Letter",
                when=[AfterSpan(after=EventPoint(event_id="event_arrival"))],
            ),
            Event(
                id="event_departure",
                title="Departure",
                when=[AfterSpan(after=EventPoint(event_id="event_letter"))],
            ),
        ]
    )
    assert check_document(doc) == []


def test_a_span_cycle_is_not_read_as_an_order_contradiction() -> None:
    doc = StoryDocument(
        events=[
            Event(
                id="event_arrival",
                title="Arrival",
                when=[
                    AtSpan(at=TimestampPoint(timestamp="1847-03-01")),
                    AfterSpan(after=EventPoint(event_id="event_departure")),
                ],
            ),
            Event(
                id="event_departure",
                title="Departure",
                when=[
                    AtSpan(at=TimestampPoint(timestamp="1847-02-01")),
                    AfterSpan(after=EventPoint(event_id="event_arrival")),
                ],
            ),
        ]
    )
    assert [problem.code for problem in check_document(doc)] == [
        "span_cycle",
        "span_cycle",
    ]


def test_a_range_inverted_through_events_is_not_an_order_refusal() -> None:
    doc = StoryDocument(
        events=[
            _dated("event_toast", "1847-06-01"),
            _dated("event_oath", "1847-03-01"),
            Event(
                id="event_contradiction",
                title="Contradiction",
                when=[
                    RangeSpan(
                        start=EventPoint(event_id="event_toast", edge="start"),
                        end=EventPoint(event_id="event_oath", edge="end"),
                    )
                ],
            ),
        ]
    )
    assert check_document(doc) == []


def test_one_contradiction_does_not_mark_an_unrelated_order_span() -> None:
    doc = _letter_chain("1847-03-01", "1847-02-01")
    doc.events.extend(
        [
            _dated("event_feast", "1847-03-01"),
            Event(
                id="event_party",
                title="Party",
                when=[
                    AtSpan(at=TimestampPoint(timestamp="1847-06-01")),
                    AfterSpan(after=EventPoint(event_id="event_feast")),
                ],
            ),
        ]
    )
    assert [problem.record_id for problem in _order_problems(doc)] == [
        "event_letter",
        "event_departure",
    ]
