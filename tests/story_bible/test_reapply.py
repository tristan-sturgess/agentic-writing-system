"""Whether a commit that conflicted may run again.

The comparison is the row's ``fields`` against the first snapshot. For the
story row that dict is the framing, including ``unit_ids``. Revision, names,
owner, schema version, and the timestamps are not compared.
"""

from __future__ import annotations

import pytest

from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import (
    CommitSource,
    GuardRow,
    RecordRow,
    Saved,
    StoryRow,
)
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.reapply import may_reapply
from agentic_writing_system.story_bible.records import (
    AfterSpan,
    AtSpan,
    EntityFields,
    EventFields,
    EventPoint,
    NarrativeUnitFields,
    TimestampPoint,
)
from agentic_writing_system.story_bible.writes import (
    CreateEntity,
    CreateEvent,
    CreateUnit,
    DeleteWrite,
    SetStoryWrite,
    UpdateEntity,
    UpdateEvent,
    Write,
)

_SOURCE = CommitSource(source="user")


async def _story(store: SqlStoryStore, user_id: str) -> str:
    return (await store.create(user_id)).story_id


async def _land(
    store: SqlStoryStore, user_id: str, story_id: str, writes: list[Write]
) -> Committed:
    outcome = await commit(store, user_id, story_id, writes, _SOURCE)
    assert isinstance(outcome, Committed)
    return outcome


async def _guard(
    store: SqlStoryStore,
    user_id: str,
    story_id: str,
    record_id: str | None,
    revision: int,
) -> None:
    outcome = await store.save(
        user_id,
        story_id,
        [GuardRow(record_id=record_id, expected_revision=revision)],
        _SOURCE,
    )
    assert isinstance(outcome, Saved)


@pytest.mark.asyncio
async def test_an_update_whose_fields_changed_is_not_reapplied(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="Mara", notes="kept"), ref="mara")],
    )
    entity_id = created.created[0].id
    first = await story_store.load(user_id, story_id)
    await _land(
        story_store,
        user_id,
        story_id,
        [UpdateEntity(id=entity_id, fields={"notes": "moved"})],
    )
    current = await story_store.load(user_id, story_id)
    blocked = may_reapply(
        [UpdateEntity(id=entity_id, fields={"name": "Mara K."})], first, current
    )
    assert blocked is not None
    assert len(blocked.rows) == 1
    row = blocked.rows[0]
    assert row.record_id == entity_id
    assert row.reason == "revision_mismatch"
    assert isinstance(row.current, RecordRow)
    assert row.current.fields["notes"] == "moved"
    assert row.current.fields["name"] == "Mara"


@pytest.mark.asyncio
async def test_an_update_whose_fields_are_unchanged_is_reapplied(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="Mara"), ref="mara")],
    )
    entity_id = created.created[0].id
    first = await story_store.load(user_id, story_id)
    await _guard(story_store, user_id, story_id, entity_id, first.records[0].revision)
    current = await story_store.load(user_id, story_id)
    assert current.records[0].revision == first.records[0].revision + 1
    assert current.records[0].fields == first.records[0].fields
    assert (
        may_reapply(
            [UpdateEntity(id=entity_id, fields={"notes": "later"})], first, current
        )
        is None
    )


@pytest.mark.asyncio
async def test_a_later_change_is_still_compared_with_the_first_snapshot(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="Mara"), ref="mara")],
    )
    entity_id = created.created[0].id
    first = await story_store.load(user_id, story_id)
    await _land(
        story_store,
        user_id,
        story_id,
        [UpdateEntity(id=entity_id, fields={"name": "Other"})],
    )
    await _land(
        story_store,
        user_id,
        story_id,
        [UpdateEntity(id=entity_id, fields={"name": "Third"})],
    )
    current = await story_store.load(user_id, story_id)
    blocked = may_reapply(
        [UpdateEntity(id=entity_id, fields={"notes": "later"})], first, current
    )
    assert blocked is not None
    assert isinstance(blocked.rows[0].current, RecordRow)
    assert blocked.rows[0].current.fields["name"] == "Third"

    await _land(
        story_store,
        user_id,
        story_id,
        [UpdateEntity(id=entity_id, fields={"name": "Mara"})],
    )
    restored = await story_store.load(user_id, story_id)
    assert (
        may_reapply(
            [UpdateEntity(id=entity_id, fields={"notes": "later"})], first, restored
        )
        is None
    )


@pytest.mark.asyncio
async def test_a_delete_whose_fields_are_unchanged_is_reapplied(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="Mara"), ref="mara")],
    )
    entity_id = created.created[0].id
    first = await story_store.load(user_id, story_id)
    await _guard(story_store, user_id, story_id, entity_id, 1)
    current = await story_store.load(user_id, story_id)
    assert may_reapply([DeleteWrite(id=entity_id)], first, current) is None


@pytest.mark.asyncio
async def test_a_delete_of_a_record_that_is_gone_is_not_reapplied(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="Mara"), ref="mara")],
    )
    entity_id = created.created[0].id
    first = await story_store.load(user_id, story_id)
    await _land(story_store, user_id, story_id, [DeleteWrite(id=entity_id)])
    current = await story_store.load(user_id, story_id)
    blocked = may_reapply([DeleteWrite(id=entity_id)], first, current)
    assert blocked is not None
    assert blocked.rows[0].record_id == entity_id
    assert blocked.rows[0].reason == "missing"
    assert blocked.rows[0].current is None


@pytest.mark.asyncio
async def test_a_guard_whose_revision_only_moved_is_reapplied(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateEvent(fields=EventFields(title="Arrival"), ref="arrival"),
            CreateEvent(
                fields=EventFields(
                    title="Letter",
                    when=[AfterSpan(after=EventPoint(event_id="@arrival"))],
                ),
                ref="letter",
            ),
        ],
    )
    ids = {item.ref: item.id for item in created.created if item.ref}
    first = await story_store.load(user_id, story_id)
    letter = next(row for row in first.records if row.record_id == ids["letter"])
    await _guard(story_store, user_id, story_id, ids["letter"], letter.revision)
    current = await story_store.load(user_id, story_id)
    write = UpdateEvent(
        id=ids["arrival"],
        fields={"when": [AtSpan(at=TimestampPoint(timestamp="1847-06-01"))]},
    )
    assert may_reapply([write], first, current) is None


@pytest.mark.asyncio
async def test_a_guard_whose_fields_changed_is_reapplied(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateEvent(fields=EventFields(title="Arrival"), ref="arrival"),
            CreateEvent(
                fields=EventFields(
                    title="Letter",
                    when=[AfterSpan(after=EventPoint(event_id="@arrival"))],
                ),
                ref="letter",
            ),
        ],
    )
    ids = {item.ref: item.id for item in created.created if item.ref}
    first = await story_store.load(user_id, story_id)
    await _land(
        story_store,
        user_id,
        story_id,
        [UpdateEvent(id=ids["letter"], fields={"title": "Renamed"})],
    )
    current = await story_store.load(user_id, story_id)
    write = UpdateEvent(
        id=ids["arrival"],
        fields={"when": [AtSpan(at=TimestampPoint(timestamp="1847-06-01"))]},
    )
    assert may_reapply([write], first, current) is None


@pytest.mark.asyncio
async def test_a_create_is_reapplied_even_when_its_slug_is_taken(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    first = await story_store.load(user_id, story_id)
    await _land(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="Someone else"))],
    )
    current = await story_store.load(user_id, story_id)
    assert (
        may_reapply([CreateEntity(fields=EntityFields(name="Mara"))], first, current)
        is None
    )
    await _land(
        story_store, user_id, story_id, [CreateEntity(fields=EntityFields(name="Mara"))]
    )
    taken = await story_store.load(user_id, story_id)
    assert (
        may_reapply([CreateEntity(fields=EntityFields(name="Mara"))], first, taken)
        is None
    )


@pytest.mark.asyncio
async def test_the_story_row_is_compared_by_its_fields_dict(
    story_store: SqlStoryStore, user_id: str
) -> None:
    # StoryRow.fields is the framing dict: title, description, premise, tone,
    # themes, writing_style, and unit_ids. A change to any of them, including
    # unit_ids, is a field change. Revision is not part of the comparison.
    story_id = await _story(story_store, user_id)
    first = await story_store.load(user_id, story_id)
    await _land(
        story_store, user_id, story_id, [SetStoryWrite(fields={"tone": "grim"})]
    )
    grim = await story_store.load(user_id, story_id)
    blocked = may_reapply([SetStoryWrite(fields={"tone": "dry"})], first, grim)
    assert blocked is not None
    assert blocked.rows[0].record_id is None
    assert blocked.rows[0].reason == "revision_mismatch"
    assert isinstance(blocked.rows[0].current, StoryRow)
    assert blocked.rows[0].current.fields["tone"] == "grim"

    await _guard(story_store, user_id, story_id, None, grim.story.revision)
    moved = await story_store.load(user_id, story_id)
    assert moved.story.revision == grim.story.revision + 1
    assert moved.story.fields == grim.story.fields
    assert may_reapply([SetStoryWrite(fields={"tone": "dry"})], grim, moved) is None

    base = await story_store.load(user_id, story_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateUnit(fields=NarrativeUnitFields(title="Chapter"), ref="chapter"),
            SetStoryWrite(fields={"unit_ids": ["@chapter"]}),
        ],
    )
    chapter = created.created[0].id
    placed = await story_store.load(user_id, story_id)
    placed_block = may_reapply([SetStoryWrite(fields={"tone": "dry"})], base, placed)
    assert placed_block is not None
    assert placed_block.rows[0].record_id is None
    assert isinstance(placed_block.rows[0].current, StoryRow)
    assert placed_block.rows[0].current.fields["unit_ids"] == [chapter]
    assert placed_block.rows[0].current.fields["tone"] == "grim"
