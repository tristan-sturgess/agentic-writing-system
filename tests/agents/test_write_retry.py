"""Write tools retry a conflict a bounded number of times, on the real store.

The seam is a store wrapper. Production code has no hook for it. The snapshot
a load returns is the one the tool plans against, so a hand commit after that
read and before the save is a real race.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, cast

import pytest
from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.prebuilt.tool_node import ToolRuntime
from langgraph.types import StreamWriter

from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.agents.story_tools import story_tools
from agentic_writing_system.agents.story_tools.call import WRITE_ATTEMPTS
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import (
    CommitRecord,
    CommitSource,
    Conflict,
    GuardRow,
    RowOp,
    Saved,
    StoredStory,
    StoryRow,
    StoryStore,
)
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.story_bible.records import (
    AfterSpan,
    AtSpan,
    EntityFields,
    EventFields,
    EventPoint,
    TimestampPoint,
)
from agentic_writing_system.story_bible.writes import (
    CreateEntity,
    CreateEvent,
    UpdateEntity,
    UpdateEvent,
    Write,
)

_SOURCE = CommitSource(source="user")


class _Delegating:
    def __init__(self, inner: SqlStoryStore) -> None:
        self._inner = inner

    async def create(self, user_id: str) -> StoryRow:
        return await self._inner.create(user_id)

    async def load(self, user_id: str, story_id: str) -> StoredStory:
        return await self._inner.load(user_id, story_id)

    async def save(
        self,
        user_id: str,
        story_id: str,
        changeset: Sequence[RowOp],
        source: CommitSource,
    ) -> Saved | Conflict:
        return await self._inner.save(user_id, story_id, changeset, source)

    async def history(
        self, user_id: str, story_id: str, **kwargs: Any
    ) -> list[CommitRecord]:
        return await self._inner.history(user_id, story_id, **kwargs)

    async def list_stories(self, user_id: str) -> list[StoryRow]:
        return await self._inner.list_stories(user_id)

    async def delete(self, user_id: str, story_id: str) -> None:
        await self._inner.delete(user_id, story_id)


class _Meet(_Delegating):
    """Hold the first ``parties`` loads until every one of them has read."""

    def __init__(self, inner: SqlStoryStore, parties: int) -> None:
        super().__init__(inner)
        self._parties = parties
        self._loads = 0
        self._arrived = 0
        self._release = asyncio.Event()
        self._lock = asyncio.Lock()
        self.saves = 0

    async def load(self, user_id: str, story_id: str) -> StoredStory:
        loaded = await self._inner.load(user_id, story_id)
        async with self._lock:
            self._loads += 1
            wait = self._loads <= self._parties
            if wait:
                self._arrived += 1
                if self._arrived == self._parties:
                    self._release.set()
        if wait:
            await self._release.wait()
        return loaded

    async def save(
        self,
        user_id: str,
        story_id: str,
        changeset: Sequence[RowOp],
        source: CommitSource,
    ) -> Saved | Conflict:
        self.saves += 1
        return await self._inner.save(user_id, story_id, changeset, source)


class _AfterFirstLoad(_Delegating):
    """After the first read, run a hand commit, and return the pre-commit snapshot."""

    def __init__(
        self,
        inner: SqlStoryStore,
        callback: Callable[[str, str], Awaitable[None]],
    ) -> None:
        super().__init__(inner)
        self._callback = callback
        self._done = False
        self.saves = 0

    async def load(self, user_id: str, story_id: str) -> StoredStory:
        loaded = await self._inner.load(user_id, story_id)
        if not self._done:
            self._done = True
            await self._callback(user_id, story_id)
        return loaded

    async def save(
        self,
        user_id: str,
        story_id: str,
        changeset: Sequence[RowOp],
        source: CommitSource,
    ) -> Saved | Conflict:
        self.saves += 1
        return await self._inner.save(user_id, story_id, changeset, source)


class _BumpEverySave(_Delegating):
    """Move one record's revision before every save the tool attempts."""

    def __init__(self, inner: SqlStoryStore, record_id: str) -> None:
        super().__init__(inner)
        self._record_id = record_id
        self.saves = 0

    async def save(
        self,
        user_id: str,
        story_id: str,
        changeset: Sequence[RowOp],
        source: CommitSource,
    ) -> Saved | Conflict:
        self.saves += 1
        stored = await self._inner.load(user_id, story_id)
        revision = next(
            row.revision for row in stored.records if row.record_id == self._record_id
        )
        bumped = await self._inner.save(
            user_id,
            story_id,
            [GuardRow(record_id=self._record_id, expected_revision=revision)],
            _SOURCE,
        )
        assert isinstance(bumped, Saved)
        return await self._inner.save(user_id, story_id, changeset, source)


class _RevisionThenFields(_Delegating):
    """The first save only moves a revision. The second load changes the fields."""

    def __init__(self, inner: SqlStoryStore, entity_id: str) -> None:
        super().__init__(inner)
        self._entity_id = entity_id
        self.loads = 0
        self.saves = 0

    async def load(self, user_id: str, story_id: str) -> StoredStory:
        self.loads += 1
        if self.loads == 2:
            await _notes(self._inner, user_id, story_id, self._entity_id, "middle")
        return await self._inner.load(user_id, story_id)

    async def save(
        self,
        user_id: str,
        story_id: str,
        changeset: Sequence[RowOp],
        source: CommitSource,
    ) -> Saved | Conflict:
        self.saves += 1
        if self.saves == 1:
            stored = await self._inner.load(user_id, story_id)
            revision = next(
                row.revision
                for row in stored.records
                if row.record_id == self._entity_id
            )
            bumped = await self._inner.save(
                user_id,
                story_id,
                [GuardRow(record_id=self._entity_id, expected_revision=revision)],
                _SOURCE,
            )
            assert isinstance(bumped, Saved)
        return await self._inner.save(user_id, story_id, changeset, source)


class _CountLoads(_Delegating):
    def __init__(self, inner: SqlStoryStore) -> None:
        super().__init__(inner)
        self.loads = 0
        self.saves = 0

    async def load(self, user_id: str, story_id: str) -> StoredStory:
        self.loads += 1
        return await self._inner.load(user_id, story_id)

    async def save(
        self,
        user_id: str,
        story_id: str,
        changeset: Sequence[RowOp],
        source: CommitSource,
    ) -> Saved | Conflict:
        self.saves += 1
        return await self._inner.save(user_id, story_id, changeset, source)


def _runtime(
    user_id: str, story_id: str, call_id: str
) -> ToolRuntime[AgentContext, object]:
    def write(_chunk: object) -> None:
        return None

    return ToolRuntime(
        state=cast(object, {}),
        context=AgentContext(user_id=user_id, story_id=story_id),
        config=cast(RunnableConfig, {}),
        stream_writer=cast(StreamWriter, write),
        tool_call_id=call_id,
        store=None,
    )


async def _call(
    store: StoryStore,
    name: str,
    args: dict[str, object],
    runtime: ToolRuntime[AgentContext, object],
) -> str | ToolMessage:
    tool: BaseTool = next(item for item in story_tools(store) if item.name == name)
    raw = await tool.ainvoke({**args, "runtime": runtime})
    if isinstance(raw, str):
        return raw
    if isinstance(raw, ToolMessage):
        return raw
    msg = f"unexpected tool result {type(raw).__name__}"
    raise AssertionError(msg)


def _error(result: str | ToolMessage) -> dict[str, Any]:
    assert isinstance(result, ToolMessage)
    assert result.status == "error"
    assert isinstance(result.content, str)
    body = json.loads(result.content)
    assert isinstance(body, dict)
    return body


def _success(result: str | ToolMessage) -> dict[str, Any]:
    assert isinstance(result, str)
    body = json.loads(result)
    assert isinstance(body, dict)
    return body


async def _land(
    store: SqlStoryStore, user_id: str, story_id: str, writes: list[Write]
) -> Committed:
    outcome = await commit(store, user_id, story_id, writes, _SOURCE)
    assert isinstance(outcome, Committed)
    return outcome


async def _notes(
    store: SqlStoryStore, user_id: str, story_id: str, entity_id: str, notes: str
) -> None:
    stored = await store.load(user_id, story_id)
    revision = next(
        row.revision for row in stored.records if row.record_id == entity_id
    )
    outcome = await commit(
        store,
        user_id,
        story_id,
        [UpdateEntity(id=entity_id, revision=revision, fields={"notes": notes})],
        _SOURCE,
    )
    assert isinstance(outcome, Committed)


@pytest.mark.asyncio
async def test_two_parallel_updates_of_one_record_land_one(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    created = await _land(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="Mara", notes="kept"), ref="mara")],
    )
    entity_id = created.created[0].id
    barrier = _Meet(story_store, parties=2)

    async def update(name: str, call_id: str) -> str | ToolMessage:
        return await _call(
            barrier,
            "update_entity",
            {"id": entity_id, "name": name},
            _runtime(user_id, story_id, call_id),
        )

    results = await asyncio.wait_for(
        asyncio.gather(update("Ada", "call-ada"), update("Bea", "call-bea")),
        timeout=5,
    )
    successes = [result for result in results if isinstance(result, str)]
    errors = [result for result in results if isinstance(result, ToolMessage)]
    assert len(successes) == 1
    assert len(errors) == 1
    assert barrier.saves == 2
    stored_name = (
        document_from_stored(await story_store.load(user_id, story_id)).entities[0].name
    )
    assert stored_name in {"Ada", "Bea"}
    body = _error(errors[0])
    assert "Read the record before writing again" in body["message"]
    assert "Nothing was written" in body["message"]
    assert body["rows"][0]["id"] == entity_id
    assert body["rows"][0]["reason"] == "revision_mismatch"
    assert body["rows"][0]["fields"]["name"] == stored_name
    assert body["rows"][0]["fields"]["notes"] == "kept"
    assert _success(successes[0])["revisions"][entity_id] == 2
    history = await story_store.history(user_id, story_id, sources=["tool"])
    assert len(history) == 1


@pytest.mark.asyncio
async def test_two_parallel_creates_of_one_slug_both_land(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    barrier = _Meet(story_store, parties=2)

    async def create(call_id: str) -> str | ToolMessage:
        return await _call(
            barrier,
            "create_entity",
            {"name": "Mara"},
            _runtime(user_id, story_id, call_id),
        )

    results = await asyncio.wait_for(
        asyncio.gather(create("call-one"), create("call-two")),
        timeout=5,
    )
    ids = {_success(result)["created"][0]["id"] for result in results}
    assert ids == {"entity_mara", "entity_mara_2"}
    assert barrier.saves == 3
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert {entity.id for entity in document.entities} == ids
    assert {entity.name for entity in document.entities} == {"Mara"}


@pytest.mark.asyncio
async def test_a_hand_edit_of_another_record_does_not_conflict(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateEntity(fields=EntityFields(name="Mara"), ref="mara"),
            CreateEntity(fields=EntityFields(name="Nia"), ref="nia"),
        ],
    )
    ids = {item.ref: item.id for item in created.created if item.ref}

    async def edit_nia(actor: str, story: str) -> None:
        await _notes(story_store, actor, story, ids["nia"], "side edit")

    wrapper = _AfterFirstLoad(story_store, edit_nia)
    result = await _call(
        wrapper,
        "update_entity",
        {"id": ids["mara"], "name": "Mara K."},
        _runtime(user_id, story_id, "call-mara"),
    )
    assert wrapper.saves == 1
    body = _success(result)
    assert body["revisions"][ids["mara"]] == 2
    document = document_from_stored(await story_store.load(user_id, story_id))
    by_id = {entity.id: entity for entity in document.entities}
    assert by_id[ids["mara"]].name == "Mara K."
    assert by_id[ids["nia"]].notes == "side edit"


@pytest.mark.asyncio
async def test_a_hand_edit_of_the_same_record_is_returned_and_stands(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    created = await _land(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="Mara", notes="kept"), ref="mara")],
    )
    entity_id = created.created[0].id

    async def edit(actor: str, story: str) -> None:
        await _notes(story_store, actor, story, entity_id, "from the writer")

    wrapper = _AfterFirstLoad(story_store, edit)
    result = await _call(
        wrapper,
        "update_entity",
        {"id": entity_id, "name": "From the tool"},
        _runtime(user_id, story_id, "call-same"),
    )
    assert wrapper.saves == 1
    body = _error(result)
    assert "Read the record before writing again" in body["message"]
    assert "Nothing was written" in body["message"]
    assert body["rows"][0]["id"] == entity_id
    assert body["rows"][0]["fields"]["name"] == "Mara"
    assert body["rows"][0]["fields"]["notes"] == "from the writer"
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert document.entities[0].name == "Mara"
    assert document.entities[0].notes == "from the writer"


@pytest.mark.asyncio
async def test_a_hand_move_of_only_a_guard_revision_is_reapplied(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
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
            CreateEvent(
                fields=EventFields(
                    title="Departure",
                    when=[AfterSpan(after=EventPoint(event_id="@letter"))],
                ),
                ref="departure",
            ),
        ],
    )
    ids = {item.ref: item.id for item in created.created if item.ref}

    async def guard_letter(actor: str, story: str) -> None:
        stored = await story_store.load(actor, story)
        revision = next(
            row.revision for row in stored.records if row.record_id == ids["letter"]
        )
        outcome = await story_store.save(
            actor,
            story,
            [GuardRow(record_id=ids["letter"], expected_revision=revision)],
            _SOURCE,
        )
        assert isinstance(outcome, Saved)

    wrapper = _AfterFirstLoad(story_store, guard_letter)
    result = await _call(
        wrapper,
        "update_event",
        {
            "id": ids["arrival"],
            "when": [{"kind": "at", "at": {"timestamp": "1847-06-01"}}],
        },
        _runtime(user_id, story_id, "call-when"),
    )
    assert wrapper.saves == 2
    body = _success(result)
    assert ids["arrival"] in body["revisions"]
    assert ids["letter"] not in body["revisions"]
    loaded = await story_store.load(user_id, story_id)
    rows = {row.record_id: row for row in loaded.records}
    assert rows[ids["arrival"]].revision == 2
    assert rows[ids["arrival"]].fields["when"] == [
        {"kind": "at", "at": {"timestamp": "1847-06-01"}}
    ]
    assert rows[ids["letter"]].revision == 3
    assert rows[ids["letter"]].fields["when"][0]["kind"] == "after"
    assert rows[ids["departure"]].revision == 2


@pytest.mark.asyncio
async def test_a_field_change_between_attempts_is_compared_with_the_first_snapshot(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    created = await _land(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="Mara", notes="kept"), ref="mara")],
    )
    entity_id = created.created[0].id
    wrapper = _RevisionThenFields(story_store, entity_id)
    result = await _call(
        wrapper,
        "update_entity",
        {"id": entity_id, "name": "From the tool"},
        _runtime(user_id, story_id, "call-between"),
    )
    assert wrapper.saves == 1
    body = _error(result)
    assert body["rows"][0]["fields"]["notes"] == "middle"
    assert body["rows"][0]["fields"]["name"] == "Mara"
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert document.entities[0].name == "Mara"
    assert document.entities[0].notes == "middle"


@pytest.mark.asyncio
async def test_a_conflict_on_every_attempt_stops_after_three(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    created = await _land(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="Mara"), ref="mara")],
    )
    entity_id = created.created[0].id
    wrapper = _BumpEverySave(story_store, entity_id)
    result = await _call(
        wrapper,
        "update_entity",
        {"id": entity_id, "name": "From the tool"},
        _runtime(user_id, story_id, "call-bump"),
    )
    assert wrapper.saves == WRITE_ATTEMPTS
    body = _error(result)
    assert f"{WRITE_ATTEMPTS} attempts" in body["message"]
    assert "Read the record before writing again" in body["message"]
    assert "Nothing was written" in body["message"]
    assert body["rows"][0]["id"] == entity_id
    assert body["rows"][0]["fields"]["name"] == "Mara"
    assert body["rows"][0]["revision"] == 4
    loaded = await story_store.load(user_id, story_id)
    row = next(item for item in loaded.records if item.record_id == entity_id)
    assert row.fields["name"] == "Mara"
    assert row.revision == 4


@pytest.mark.asyncio
async def test_a_refusal_is_not_retried(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    wrapper = _CountLoads(story_store)
    result = await _call(
        wrapper,
        "update_entity",
        {"id": "entity_missing", "name": "Nope"},
        _runtime(user_id, story.story_id, "call-missing"),
    )
    assert wrapper.loads == 2
    assert wrapper.saves == 0
    body = _error(result)
    assert body["problems"][0]["code"] == "unknown_id"


@pytest.mark.asyncio
async def test_two_parallel_dates_on_one_order_chain_both_land(
    story_store: SqlStoryStore, user_id: str
) -> None:
    """Each call guards the Event the other writes.

    The second to save conflicts on a record it only guards, and that record's
    fields did change. It runs again, the rules pass, and it lands.
    """
    story = await story_store.create(user_id)
    story_id = story.story_id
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
    barrier = _Meet(story_store, parties=2)

    async def date(event: str, when: list[dict[str, object]]) -> str | ToolMessage:
        return await _call(
            barrier,
            "update_event",
            {"id": ids[event], "when": when},
            _runtime(user_id, story_id, f"call-{event}"),
        )

    results = await asyncio.wait_for(
        asyncio.gather(
            date("arrival", [{"kind": "at", "at": {"timestamp": "1847-06-01"}}]),
            date(
                "letter",
                [
                    {"kind": "after", "after": {"event_id": ids["arrival"]}},
                    {"kind": "at", "at": {"timestamp": "1847-06-09"}},
                ],
            ),
        ),
        timeout=5,
    )
    for result in results:
        _success(result)
    assert barrier.saves == 3
    events = {
        event.id: event
        for event in document_from_stored(
            await story_store.load(user_id, story_id)
        ).events
    }
    assert len(events[ids["arrival"]].when) == 1
    assert len(events[ids["letter"]].when) == 2


@pytest.mark.asyncio
async def test_a_date_that_a_sibling_made_wrong_is_refused_on_the_second_attempt(
    story_store: SqlStoryStore, user_id: str
) -> None:
    """Running again checks the rules against the story as it now is."""
    story = await story_store.create(user_id)
    story_id = story.story_id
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

    async def date_arrival_later(actor: str, story: str) -> None:
        stored = await story_store.load(actor, story)
        revision = next(
            row.revision for row in stored.records if row.record_id == ids["arrival"]
        )
        await _land(
            story_store,
            actor,
            story,
            [
                UpdateEvent(
                    id=ids["arrival"],
                    revision=revision,
                    fields={
                        "when": [AtSpan(at=TimestampPoint(timestamp="1847-06-01"))]
                    },
                )
            ],
        )

    wrapper = _AfterFirstLoad(story_store, date_arrival_later)
    result = await _call(
        wrapper,
        "update_event",
        {
            "id": ids["letter"],
            "when": [
                {"kind": "after", "after": {"event_id": ids["arrival"]}},
                {"kind": "at", "at": {"timestamp": "1847-03-01"}},
            ],
        },
        _runtime(user_id, story_id, "call-letter"),
    )
    body = _error(result)
    assert body["problems"][0]["code"] == "order_contradicted"
    assert wrapper.saves == 1
    loaded = await story_store.load(user_id, story_id)
    letter = next(row for row in loaded.records if row.record_id == ids["letter"])
    assert letter.fields["when"] == [
        {"kind": "after", "after": {"event_id": ids["arrival"], "edge": None}}
    ]
