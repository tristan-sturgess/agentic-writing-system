"""The narrative planner's unit tools, on the real store.

A create places the unit in the same commit. A delete of a unit that has prose
or still has units inside it is refused before the commit. Creates under one
parent in one batch run in call order. A unit the writer inserts during a
create stays, and the create is placed into the list as it is then.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import Any, cast

import pytest
from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.prebuilt.tool_node import ToolRuntime
from langgraph.types import StreamWriter

from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.agents.story_tools import narrative_tools, story_tools
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import (
    CommitSource,
    Conflict,
    RowOp,
    Saved,
    StoredStory,
    StoryStore,
)
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.story_bible.records import (
    EntityFields,
    EventFields,
    NarrativeUnitFields,
    NarrativeUnitPatch,
    StoryPatch,
)
from agentic_writing_system.story_bible.writes import (
    CreateEntity,
    CreateEvent,
    CreateUnit,
    DeleteWrite,
    SetStoryWrite,
    UpdateUnit,
    Write,
)

_SOURCE = CommitSource(source="user")


class _AppendChildOnFirstLoad:
    """The first read returns the story from before a child was added."""

    def __init__(self, inner: SqlStoryStore, parent_id: str) -> None:
        self._inner = inner
        self._parent_id = parent_id
        self._done = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def load(self, user_id: str, story_id: str) -> StoredStory:
        loaded = await self._inner.load(user_id, story_id)
        if not self._done:
            self._done = True
            outcome = await commit(
                self._inner,
                user_id,
                story_id,
                [
                    CreateUnit(
                        ref="extra",
                        fields=NarrativeUnitFields(title="Already there"),
                    ),
                    UpdateUnit(
                        id=self._parent_id,
                        fields=NarrativeUnitPatch(child_ids=["@extra"]),
                    ),
                ],
                _SOURCE,
            )
            assert isinstance(outcome, Committed)
        return loaded

    async def save(
        self,
        user_id: str,
        story_id: str,
        changeset: Sequence[RowOp],
        source: CommitSource,
    ) -> Saved | Conflict:
        return await self._inner.save(user_id, story_id, changeset, source)


class _RetitleOnFirstLoad:
    """The first read returns the story from before a title change."""

    def __init__(self, inner: SqlStoryStore, unit_id: str) -> None:
        self._inner = inner
        self._unit_id = unit_id
        self._done = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def load(self, user_id: str, story_id: str) -> StoredStory:
        loaded = await self._inner.load(user_id, story_id)
        if not self._done:
            self._done = True
            outcome = await commit(
                self._inner,
                user_id,
                story_id,
                [
                    UpdateUnit(
                        id=self._unit_id,
                        fields=NarrativeUnitPatch(title="Renamed"),
                    )
                ],
                _SOURCE,
            )
            assert isinstance(outcome, Committed)
        return loaded

    async def save(
        self,
        user_id: str,
        story_id: str,
        changeset: Sequence[RowOp],
        source: CommitSource,
    ) -> Saved | Conflict:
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
    tool: BaseTool = next(item for item in narrative_tools(store) if item.name == name)
    raw = await tool.ainvoke({**args, "runtime": runtime})
    if isinstance(raw, str):
        return raw
    if isinstance(raw, ToolMessage):
        return raw
    msg = f"unexpected tool result {type(raw).__name__}"
    raise AssertionError(msg)


def _body(result: object) -> dict[str, Any]:
    if isinstance(result, str):
        parsed = json.loads(result)
    else:
        content = getattr(result, "content", None)
        assert isinstance(content, str)
        parsed = json.loads(content)
    assert isinstance(parsed, dict)
    return parsed


def _created_id(result: object) -> str:
    body = _body(result)
    created = body["created"]
    assert isinstance(created, list) and created
    first = created[0]
    assert isinstance(first, dict)
    assert first["id"]
    assert isinstance(first["id"], str)
    return first["id"]


async def _land(
    store: SqlStoryStore, user_id: str, story_id: str, writes: list[Write]
) -> Committed:
    outcome = await commit(store, user_id, story_id, writes, _SOURCE)
    assert isinstance(outcome, Committed)
    return outcome


@pytest.mark.asyncio
async def test_create_builds_a_tree_and_assigns_a_stored_record(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    seeded = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateEntity(fields=EntityFields(name="Mara")),
            CreateEvent(fields=EventFields(title="The leaving")),
        ],
    )
    event_id = seeded.created[1].id
    runtime = _runtime(user_id, story_id, "call-act")
    act_id = _created_id(
        await _call(story_store, "create_unit", {"title": "Act One"}, runtime)
    )
    scene_id = _created_id(
        await _call(
            story_store,
            "create_unit",
            {
                "title": "The Gate",
                "parent_id": act_id,
                "index": 0,
                "brief": "Mara leaves. She does not stay.",
                "subject_ids": [event_id],
            },
            _runtime(user_id, story_id, "call-scene"),
        )
    )
    later_id = _created_id(
        await _call(
            story_store,
            "create_unit",
            {"title": "Act Two"},
            _runtime(user_id, story_id, "call-two"),
        )
    )
    document = document_from_stored(await story_store.load(user_id, story_id))
    by_id = {unit.id: unit for unit in document.units}
    assert document.unit_ids == [act_id, later_id]
    assert by_id[act_id].child_ids == [scene_id]
    assert by_id[scene_id].brief == "Mara leaves. She does not stay."
    assert by_id[scene_id].subject_ids == [event_id]
    assert by_id[scene_id].prose == ""
    assert by_id[scene_id].child_ids == []

    moved = await _call(
        story_store,
        "move_unit",
        {"id": later_id, "index": 0},
        _runtime(user_id, story_id, "call-move"),
    )
    assert isinstance(moved, str)
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert document.unit_ids == [later_id, act_id]


@pytest.mark.asyncio
async def test_update_changes_the_brief_and_leaves_prose(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    unit_id = _created_id(
        await _call(
            story_store,
            "create_unit",
            {"title": "The Gate", "brief": "Mara leaves."},
            _runtime(user_id, story_id, "call-create"),
        )
    )
    written = await commit(
        story_store,
        user_id,
        story_id,
        [UpdateUnit(id=unit_id, fields=NarrativeUnitPatch(prose="She left the city."))],
        _SOURCE,
    )
    assert isinstance(written, Committed)
    updated = await _call(
        story_store,
        "update_unit",
        {"id": unit_id, "brief": "Mara leaves, and does not look back."},
        _runtime(user_id, story_id, "call-brief"),
    )
    assert isinstance(updated, str)
    document = document_from_stored(await story_store.load(user_id, story_id))
    unit = document.units[0]
    assert unit.brief == "Mara leaves, and does not look back."
    assert unit.prose == "She left the city."


@pytest.mark.asyncio
async def test_delete_refuses_prose_and_children_and_the_writer_may_still_delete(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    act_id = _created_id(
        await _call(
            story_store,
            "create_unit",
            {"title": "Act One"},
            _runtime(user_id, story_id, "call-act"),
        )
    )
    scene_id = _created_id(
        await _call(
            story_store,
            "create_unit",
            {"title": "The Gate", "parent_id": act_id},
            _runtime(user_id, story_id, "call-scene"),
        )
    )
    children = await _call(
        story_store,
        "delete_unit",
        {"id": act_id},
        _runtime(user_id, story_id, "call-children"),
    )
    body = _body(children)
    assert body["problems"][0]["code"] == "unit_has_children"
    assert body["problems"][0]["record_id"] == act_id
    assert body["problems"][0]["referring"] == [scene_id]
    assert "do not retry" not in body["message"]
    assert scene_id in body["message"]

    removed = await _call(
        story_store,
        "delete_unit",
        {"id": scene_id},
        _runtime(user_id, story_id, "call-leaf"),
    )
    assert isinstance(removed, str)
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert [unit.id for unit in document.units] == [act_id]
    assert document.units[0].child_ids == []

    prose = await commit(
        story_store,
        user_id,
        story_id,
        [UpdateUnit(id=act_id, fields=NarrativeUnitPatch(prose="The act, in prose."))],
        _SOURCE,
    )
    assert isinstance(prose, Committed)
    refused = await _call(
        story_store,
        "delete_unit",
        {"id": act_id},
        _runtime(user_id, story_id, "call-prose"),
    )
    body = _body(refused)
    assert body["problems"][0]["code"] == "unit_has_prose"
    assert body["problems"][0]["record_id"] == act_id
    assert body["problems"][0]["field"] == "prose"
    assert "The writer deletes a unit that has prose" in body["message"]
    assert "do not retry" in body["message"]
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert document.units[0].prose == "The act, in prose."

    # The refusal is the tool's. The writer's commit still deletes the unit.
    deleted = await commit(
        story_store,
        user_id,
        story_id,
        [
            SetStoryWrite(fields=StoryPatch(unit_ids=[])),
            DeleteWrite(id=act_id),
        ],
        _SOURCE,
    )
    assert isinstance(deleted, Committed)
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert document.units == []
    assert document.unit_ids == []


@pytest.mark.asyncio
async def test_an_unknown_parent_and_a_bad_index_name_what_is_legal(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    act_id = _created_id(
        await _call(
            story_store,
            "create_unit",
            {"title": "Act One"},
            _runtime(user_id, story_id, "call-act"),
        )
    )
    missing = await _call(
        story_store,
        "create_unit",
        {"title": "Lost", "parent_id": "unit_missing"},
        _runtime(user_id, story_id, "call-missing"),
    )
    body = _body(missing)
    assert body["problems"][0]["code"] == "unknown_id"
    assert body["problems"][0]["field"] == "parent_id"
    assert body["problems"][0]["ids"] == ["unit_missing"]
    assert body["problems"][0]["legal_ids"] == [act_id]

    out_of_range = await _call(
        story_store,
        "create_unit",
        {"title": "Too far", "index": 4},
        _runtime(user_id, story_id, "call-index"),
    )
    body = _body(out_of_range)
    assert body["problems"][0]["code"] == "index_out_of_range"
    assert body["problems"][0]["field"] == "index"
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert [unit.id for unit in document.units] == [act_id]


@pytest.mark.asyncio
async def test_leaked_markup_in_a_brief_is_not_stored(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    refused = await _call(
        story_store,
        "create_unit",
        {"title": "The Gate", "brief": "She <tool_call>left"},
        _runtime(user_id, story_id, "call-markup"),
    )
    body = _body(refused)
    assert body["problems"][0]["code"] == "leaked_markup"
    assert body["problems"][0]["field"] == "brief"
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert document.units == []


@pytest.mark.asyncio
async def test_a_batch_of_children_lands_in_call_order(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    act_id = _created_id(
        await _call(
            story_store,
            "create_unit",
            {"title": "Act One"},
            _runtime(user_id, story_id, "call-act"),
        )
    )

    async def create(title: str, call_id: str, index: int | None = None) -> object:
        args: dict[str, object] = {"title": title, "parent_id": act_id}
        if index is not None:
            args["index"] = index
        return await _call(
            story_store,
            "create_unit",
            args,
            _runtime(user_id, story_id, call_id),
        )

    omitted = await asyncio.wait_for(
        asyncio.gather(
            create("The Gate", "call-gate"),
            create("The Road", "call-road"),
            create("The Shore", "call-shore"),
        ),
        timeout=5,
    )
    assert all(isinstance(result, str) for result in omitted)
    document = document_from_stored(await story_store.load(user_id, story_id))
    act = next(unit for unit in document.units if unit.id == act_id)
    assert act.child_ids == [_created_id(result) for result in omitted]

    indexed = await asyncio.wait_for(
        asyncio.gather(
            create("After the gate", "call-after", 1),
            create("Before the shore", "call-before", 3),
            create("At the end", "call-end", 5),
        ),
        timeout=5,
    )
    assert all(isinstance(result, str) for result in indexed)
    document = document_from_stored(await story_store.load(user_id, story_id))
    act = next(unit for unit in document.units if unit.id == act_id)
    by_title = {unit.id: unit.title for unit in document.units}
    assert [by_title[unit_id] for unit_id in act.child_ids] == [
        "The Gate",
        "After the gate",
        "The Road",
        "Before the shore",
        "The Shore",
        "At the end",
    ]


@pytest.mark.asyncio
async def test_a_change_to_another_field_is_not_reapplied(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    act_id = _created_id(
        await _call(
            story_store,
            "create_unit",
            {"title": "Act One"},
            _runtime(user_id, story_id, "call-act"),
        )
    )
    wrapper = _RetitleOnFirstLoad(story_store, act_id)
    result = await _call(
        cast(StoryStore, wrapper),
        "create_unit",
        {"title": "The Gate", "parent_id": act_id},
        _runtime(user_id, story_id, "call-child"),
    )
    body = _body(result)
    assert "was not applied" in body["message"]
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert [unit.title for unit in document.units] == ["Renamed"]
    assert document.units[0].child_ids == []


@pytest.mark.asyncio
async def test_a_child_inserted_during_the_create_stays_ahead_of_the_append(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    act_id = _created_id(
        await _call(
            story_store,
            "create_unit",
            {"title": "Act One"},
            _runtime(user_id, story_id, "call-act"),
        )
    )
    wrapper = _AppendChildOnFirstLoad(story_store, act_id)
    result = await _call(
        cast(StoryStore, wrapper),
        "create_unit",
        {"title": "The Gate", "parent_id": act_id},
        _runtime(user_id, story_id, "call-child"),
    )
    assert isinstance(result, str)
    document = document_from_stored(await story_store.load(user_id, story_id))
    by_id = {unit.id: unit for unit in document.units}
    act = by_id[act_id]
    assert [by_id[unit_id].title for unit_id in act.child_ids] == [
        "Already there",
        "The Gate",
    ]


def test_narrative_tools_are_the_reads_the_unit_writes_and_revert(
    story_store: SqlStoryStore,
) -> None:
    assert [tool.name for tool in narrative_tools(story_store)] == [
        "read_framing",
        "read_records",
        "read_record",
        "read_named_by",
        "read_event_times",
        "read_statement_times",
        "read_in_force",
        "read_history",
        "read_commit",
        "create_unit",
        "update_unit",
        "move_unit",
        "delete_unit",
        "revert_commits",
    ]
    assert "create_unit" not in [tool.name for tool in story_tools(story_store)]
    create = next(
        tool for tool in narrative_tools(story_store) if tool.name == "create_unit"
    )
    bound = convert_to_openai_tool(create)
    assert isinstance(bound, dict)
    function = bound["function"]
    assert isinstance(function, dict)
    parameters = function["parameters"]
    assert isinstance(parameters, dict)
    properties = parameters["properties"]
    assert isinstance(properties, dict)
    assert "prose" not in properties
    assert "child_ids" not in properties
    assert "id" not in properties
    assert "runtime" not in properties
