"""Reads of part of a story."""

from __future__ import annotations

from agentic_writing_system.story_bible.in_force import in_force
from agentic_writing_system.story_bible.reads import (
    OrderFromOther,
    framing_of,
    named_by,
    read_record,
    records_of_kind,
)
from agentic_writing_system.story_bible.records import StoryDocument, TimestampPoint
from tests.story_bible.examples import valid_document


def test_framing_carries_the_revision_and_a_count_per_kind() -> None:
    document = valid_document()
    framing = framing_of(document, 4)
    assert framing.revision == 4
    assert framing.title == document.title
    assert framing.unit_ids == ["unit_act_one"]
    assert framing.counts.entity == 2
    assert framing.counts.event == 3
    assert framing.counts.unit == 2
    assert framing.counts.arc == 1


def test_records_of_a_kind_are_in_document_order() -> None:
    listed = records_of_kind(valid_document(), "event")
    assert [item.id for item in listed.records] == [
        "event_arrival",
        "event_the_market",
        "event_the_letter",
    ]
    assert listed.records[0].text == "Arrival"
    assert listed.records[0].kind == "event"


def test_an_order_stored_on_another_event_is_read_from_this_side() -> None:
    document = StoryDocument.model_validate(
        {
            "events": [
                {
                    "id": "event_arrival",
                    "title": "Arrival",
                    "when": [{"kind": "at", "at": {"timestamp": "1847-03-01"}}],
                },
                {
                    "id": "event_letter",
                    "title": "The letter",
                    "when": [
                        {"kind": "after", "after": {"event_id": "event_arrival"}},
                        {
                            "kind": "before",
                            "before": {"event_id": "event_arrival", "edge": "end"},
                        },
                    ],
                },
            ]
        }
    )
    arrival = read_record(document, "event_arrival", 2)
    assert arrival is not None
    assert arrival.kind == "event"
    assert arrival.orders_from_others == [
        OrderFromOther(
            holder_id="event_letter",
            relation="before",
            this_edge="end",
            holder_edge="start",
            span_index=0,
        ),
        OrderFromOther(
            holder_id="event_letter",
            relation="after",
            this_edge="end",
            holder_edge="end",
            span_index=1,
        ),
    ]
    letter = read_record(document, "event_letter", 2)
    assert letter is not None
    assert letter.kind == "event"
    assert letter.orders_from_others == []
    assert read_record(document, "event_missing", 2) is None


def test_named_by_lists_the_fields_and_the_story() -> None:
    document = valid_document()
    arrival = named_by(document, "event_arrival")
    assert arrival is not None
    by_id = {item.id: item.fields for item in arrival.records}
    assert by_id["event_the_letter"] == ["when"]
    assert by_id["prop_mara_distrustful"] == ["when"]
    assert by_id["arc_mara_leaves"] == ["event_ids"]
    assert by_id["assertion_letter_follows_arrival"] == ["event_ids"]
    story = named_by(document, "unit_act_one")
    assert story is not None
    assert story.records[-1].id is None
    assert story.records[-1].kind == "story"
    assert story.records[-1].fields == ["unit_ids"]
    assert named_by(document, "event_missing") is None


def test_about_keeps_statements_that_name_one_of_the_ids() -> None:
    document = valid_document()
    point = TimestampPoint(timestamp="1847-03-02")
    limited = in_force(document, point, about=["entity_mara"])
    assert limited.statements
    assert all("entity_mara" in item.about for item in limited.statements)
    assert all(item.statement for item in limited.statements)
    mara = next(
        item for item in limited.statements if item.id == "prop_mara_distrustful"
    )
    assert mara.about == ["entity_mara"]
    none = in_force(document, point, about=["event_the_market"])
    assert all("event_the_market" in item.about for item in none.statements)
