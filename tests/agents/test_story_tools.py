"""The story tools, driven by a scripted model on the real store."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any, cast, get_args

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, TypeAdapter

from agentic_writing_system.agents.binding import ModelBinding
from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.agents.story_tools import story_tools
from agentic_writing_system.agents.story_tools.arguments import (
    CLAIM_WHEN_SCHEMA,
    EVENT_WHEN_SCHEMA,
    CreateAssertionArgs,
    CreateEventArgs,
    CreatePropertyArgs,
    UpdateAssertionArgs,
    UpdateEventArgs,
    UpdatePropertyArgs,
)
from agentic_writing_system.api.app import create_app
from agentic_writing_system.call_log.records import (
    CallLogFilters,
    CallRecords,
    ToolCallRecord,
)
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import (
    CommitRecord,
    CommitSource,
    Conflict,
    RowOp,
    Saved,
    StoredStory,
    StoryNotFoundError,
    StoryRow,
)
from agentic_writing_system.stores.users import EVAL_USER_ID
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.story_bible.records import (
    EntityFields,
    EntityPatch,
    EventFields,
    EventPoint,
    NarrativeUnitFields,
    Span,
    StoryPatch,
    TimestampPoint,
)
from agentic_writing_system.story_bible.writes import (
    CreateEntity,
    CreateEvent,
    CreateUnit,
    SetStoryWrite,
    UpdateEntity,
)
from tests.agents.fakes import ScriptedChatModel
from tests.agents.support import scripted_binding, state_messages

_BASE = "You keep the story bible."
_FORBIDDEN = ("story_id", "user_id", "runtime", "revision")
_CREATES = (
    "create_entity",
    "create_property",
    "create_assertion",
    "create_event",
    "create_arc",
)


def _config(run_id: str, thread_id: str) -> RunnableConfig:
    raw: dict[str, Any] = {
        "run_id": run_id,
        "configurable": {"thread_id": thread_id},
    }
    return cast(RunnableConfig, raw)


def _call(name: str, args: dict[str, object], call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def _calls(pairs: Sequence[tuple[str, dict[str, object], str]]) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": args, "id": call_id, "type": "tool_call"}
            for name, args, call_id in pairs
        ],
    )


def _done() -> AIMessage:
    return AIMessage(content="done")


def _tool_messages(result: object) -> list[ToolMessage]:
    return [
        message
        for message in state_messages(result)
        if isinstance(message, ToolMessage)
    ]


def _json(message: ToolMessage) -> dict[str, Any]:
    assert isinstance(message.content, str)
    assert "\n" not in message.content
    loaded = json.loads(message.content)
    assert isinstance(loaded, dict)
    return loaded


async def _binding(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
    steps: list[AIMessage | Exception],
) -> tuple[ModelBinding, ScriptedChatModel]:
    model = ScriptedChatModel(steps)
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    return binding, model


def _agent(
    binding: ModelBinding, store: SqlStoryStore
) -> CompiledStateGraph[Any, AgentContext, Any, Any]:
    return binding.build_agent(
        base_prompt=_BASE,
        tools=story_tools(store),
        checkpointer=InMemorySaver(),
    )


async def _invoke(
    agent: CompiledStateGraph[Any, AgentContext, Any, Any],
    binding: ModelBinding,
    story_id: str,
    run_id: str,
    thread_id: str = "thread-1",
) -> object:
    return await agent.ainvoke(
        {"messages": [HumanMessage(content="go")]},
        context=binding.context(story_id=story_id, workflow="planning"),
        config=_config(run_id, thread_id),
    )


async def _owned(store: SqlCallLogStore, user_id: str, run_id: str) -> CallRecords:
    found = await store.alist(user_id, CallLogFilters(run_id=run_id))
    found.reverse()
    return found


async def _new_story(store: SqlStoryStore, user_id: str) -> str:
    created = await store.create(user_id)
    return created.story_id


async def _set_notes(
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
        [
            UpdateEntity(
                id=entity_id,
                revision=revision,
                fields=EntityPatch.model_validate({"notes": notes}),
            )
        ],
        CommitSource(source="user"),
    )
    assert isinstance(outcome, Committed)
    assert outcome.commit_id is not None


class _MoveOnSecondLoad:
    """The real store, except the tool's first read is followed by an edit.

    The snapshot returned is the one just read. The edit lands through the
    inner store before that snapshot is returned, so the tool plans against
    what it read and the save finds the edit.
    """

    def __init__(self, inner: SqlStoryStore, entity_id: str, notes: str) -> None:
        self._inner = inner
        self._entity_id = entity_id
        self._notes = notes
        self._loads = 0

    async def create(self, user_id: str) -> StoryRow:
        return await self._inner.create(user_id)

    async def load(self, user_id: str, story_id: str) -> StoredStory:
        loaded = await self._inner.load(user_id, story_id)
        self._loads += 1
        if self._loads == 1:
            await _set_notes(
                self._inner, user_id, story_id, self._entity_id, self._notes
            )
        return loaded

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


class _MoveBeforeRevertSave:
    """Before a revert is saved, another edit moves the entity."""

    def __init__(self, inner: SqlStoryStore, entity_id: str, notes: str) -> None:
        self._inner = inner
        self._entity_id = entity_id
        self._notes = notes
        self._moved = False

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
        if source.source == "revert" and not self._moved:
            self._moved = True
            await _set_notes(
                self._inner, user_id, story_id, self._entity_id, self._notes
            )
        return await self._inner.save(user_id, story_id, changeset, source)

    async def history(
        self, user_id: str, story_id: str, **kwargs: Any
    ) -> list[CommitRecord]:
        return await self._inner.history(user_id, story_id, **kwargs)

    async def list_stories(self, user_id: str) -> list[StoryRow]:
        return await self._inner.list_stories(user_id)

    async def delete(self, user_id: str, story_id: str) -> None:
        await self._inner.delete(user_id, story_id)


def _property_names(schema: object, found: set[str]) -> None:
    if isinstance(schema, dict):
        properties = schema.get("properties")
        if isinstance(properties, dict):
            found.update(str(key) for key in properties)
            for value in properties.values():
                _property_names(value, found)
        for key in ("items", "additionalProperties"):
            if key in schema:
                _property_names(schema[key], found)
        for key in ("anyOf", "oneOf", "allOf"):
            options = schema.get(key)
            if isinstance(options, list):
                for option in options:
                    _property_names(option, found)
        defs = schema.get("$defs")
        if isinstance(defs, dict):
            for value in defs.values():
                _property_names(value, found)


async def test_a_tool_writes_the_evaluation_story_and_the_call_stays_with_the_writer(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
) -> None:
    story_id = (await story_store.create(EVAL_USER_ID)).story_id
    binding, _model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call(
                "create_entity",
                {"name": "Mara", "notes": "a cartographer"},
                "call-mara",
            ),
            _done(),
        ],
    )
    await _agent(binding, story_store).ainvoke(
        {"messages": [HumanMessage(content="go")]},
        context=binding.context(
            story_id=story_id, workflow="planning", owner_id=EVAL_USER_ID
        ),
        config=_config("run-owner", "thread-owner"),
    )
    document = document_from_stored(await story_store.load(EVAL_USER_ID, story_id))
    assert [entity.name for entity in document.entities] == ["Mara"]
    with pytest.raises(StoryNotFoundError):
        await story_store.load(user_id, story_id)
    assert all(
        row.story_id != story_id for row in await story_store.list_stories(user_id)
    )
    assert await call_log_store.alist(user_id, CallLogFilters(run_id="run-owner"))


async def test_a_scripted_turn_stores_what_it_writes_and_records_the_three_ids(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
) -> None:
    story_id = await _new_story(story_store, user_id)
    binding, model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call(
                "create_entity", {"name": "José", "notes": "keeps a key"}, "call-entity"
            ),
            _call(
                "create_property",
                {
                    "entity_id": "entity_josé",
                    "statement": "José keeps a key",
                },
                "call-property",
            ),
            _call(
                "create_event",
                {
                    "title": "The arrival",
                    "description": "The ship docks.",
                    "entity_ids": ["entity_josé"],
                    "when": [{"kind": "at", "at": {"timestamp": "1888-03-01"}}],
                },
                "call-event",
            ),
            _call(
                "create_arc",
                {
                    "title": "The leaving",
                    "event_ids": ["event_the_arrival"],
                },
                "call-arc",
            ),
            _done(),
        ],
    )
    result = await _invoke(
        _agent(binding, story_store), binding, story_id, "run-write", "thread-write"
    )

    messages = _tool_messages(result)
    assert [message.status for message in messages] == ["success"] * 4
    bodies = [_json(message) for message in messages]
    assert all(
        "\\u" not in message.content
        for message in messages
        if isinstance(message.content, str)
    )
    created = [body["created"] for body in bodies]
    assert created[0] == [{"kind": "entity", "id": "entity_josé", "ref": None}]
    assert created[1] == [
        {"kind": "property", "id": "prop_josé_keeps_a_key", "ref": None}
    ]
    assert created[2] == [{"kind": "event", "id": "event_the_arrival", "ref": None}]
    assert created[3] == [{"kind": "arc", "id": "arc_the_leaving", "ref": None}]
    assert all(body["commit_id"] is not None for body in bodies)

    document = document_from_stored(await story_store.load(user_id, story_id))
    assert document.entities[0].name == "José"
    assert document.entities[0].notes == "keeps a key"
    assert document.properties[0].entity_id == "entity_josé"
    assert document.properties[0].statement == "José keeps a key"
    event = document.events[0]
    assert event.title == "The arrival"
    assert event.model_dump()["when"] == [
        {"kind": "at", "at": {"timestamp": "1888-03-01"}}
    ]
    assert document.arcs[0].event_ids == ["event_the_arrival"]

    history = await story_store.history(user_id, story_id)
    by_call = {record.tool_call_id: record for record in history}
    for call_id in ("call-entity", "call-property", "call-event", "call-arc"):
        record = by_call[call_id]
        assert record.source == "tool"
        assert record.run_id == "run-write"
        assert record.thread_id == "thread-write"
        assert record.tool_call_id == call_id

    logged = [
        record
        for record in await _owned(call_log_store, user_id, "run-write")
        if isinstance(record, ToolCallRecord)
    ]
    assert [record.tool_call_id for record in logged] == [
        "call-entity",
        "call-property",
        "call-event",
        "call-arc",
    ]
    assert len(model.calls) == 5


async def test_every_read_matches_the_endpoint_and_history_is_the_summary(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
    settings: Settings,
) -> None:
    story_id = await _new_story(story_store, user_id)
    first = await commit(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="José", notes="kept"), ref="jose")],
        CommitSource(source="user"),
    )
    assert isinstance(first, Committed)
    assert first.commit_id is not None
    second = await commit(
        story_store,
        user_id,
        story_id,
        [
            CreateEvent(
                fields=EventFields(
                    title="Arrival",
                    description="The ship docks.",
                    entity_ids=["entity_josé"],
                ),
                ref="arrival",
            ),
            CreateEvent(
                fields=EventFields(
                    title="Departure",
                    when=[
                        {
                            "kind": "after",
                            "after": {"event_id": "@arrival"},
                        }
                    ],
                )
            ),
        ],
        CommitSource(source="user"),
    )
    assert isinstance(second, Committed)

    binding, _model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call("read_framing", {}, "call-framing"),
            _call("read_records", {"kind": "entity"}, "call-records"),
            _call("read_record", {"id": "entity_josé"}, "call-entity"),
            _call("read_record", {"id": "event_arrival"}, "call-event"),
            _call("read_named_by", {"id": "entity_josé"}, "call-named"),
            _call("read_event_times", {}, "call-event-times"),
            _call("read_statement_times", {}, "call-statement-times"),
            _call("read_in_force", {"timestamp": "1888-03-01"}, "call-in-force"),
            _call(
                "read_in_force",
                {"event_id": "event_missing", "edge": "start"},
                "call-in-force-missing",
            ),
            _call("read_history", {"limit": 1}, "call-history-limit"),
            _call(
                "read_history",
                {"limit": 10, "record_id": "entity_josé"},
                "call-history-record",
            ),
            _call(
                "read_history",
                {"limit": 10, "record_id": "entity_missing"},
                "call-history-missing",
            ),
            _call("read_commit", {"commit_id": first.commit_id}, "call-commit"),
            _call(
                "read_commit", {"commit_id": "commit_missing"}, "call-commit-missing"
            ),
            _call("read_record", {"id": "entity_missing"}, "call-missing"),
            _done(),
        ],
    )
    result = await _invoke(
        _agent(binding, story_store), binding, story_id, "run-read", "thread-read"
    )
    messages = {message.tool_call_id: message for message in _tool_messages(result)}
    assert all(
        message.status == "success"
        for key, message in messages.items()
        if key not in {"call-commit-missing", "call-missing", "call-in-force-missing"}
    )

    app = create_app(settings)
    with TestClient(app) as client:
        pairs = [
            ("call-framing", f"/api/stories/{story_id}/framing"),
            ("call-records", f"/api/stories/{story_id}/records?kind=entity"),
            ("call-entity", f"/api/stories/{story_id}/records/entity_josé"),
            ("call-event", f"/api/stories/{story_id}/records/event_arrival"),
            ("call-named", f"/api/stories/{story_id}/records/entity_josé/named-by"),
            ("call-event-times", f"/api/stories/{story_id}/event-times"),
            ("call-statement-times", f"/api/stories/{story_id}/statement-times"),
            ("call-in-force", f"/api/stories/{story_id}/in-force?timestamp=1888-03-01"),
            (
                "call-in-force-missing",
                f"/api/stories/{story_id}/in-force?event_id=event_missing&edge=start",
            ),
        ]
        for call_id, path in pairs:
            response = client.get(path)
            expected = 400 if call_id == "call-in-force-missing" else 200
            assert response.status_code == expected
            assert _json(messages[call_id]) == response.json()
        history = client.get(f"/api/stories/{story_id}/history")
        assert history.status_code == 200
        entries = history.json()
        assert isinstance(entries, list)
        match = next(item for item in entries if item["commit_id"] == first.commit_id)
        assert _json(messages["call-commit"]) == match

    event = _json(messages["call-event"])
    assert event["orders_from_others"]
    assert event["orders_from_others"][0]["holder_id"] == "event_departure"
    assert event["orders_from_others"][0]["relation"] == "before"

    limited = _json(messages["call-history-limit"])
    assert len(limited["commits"]) == 1
    newest = limited["commits"][0]
    assert newest["commit_id"] == second.commit_id
    assert newest["source"] == "user"
    assert newest["by_this_conversation"] is False
    assert newest["reverts"] == []
    assert newest["reverted"] is False
    assert "before" not in newest and "after" not in newest
    change = next(item for item in newest["changes"] if item["id"] == "event_arrival")
    assert change == {
        "operation": "create",
        "kind": "event",
        "id": "event_arrival",
        "text": "Arrival",
        "fields": ["title", "description", "entity_ids", "when"],
    }

    filtered = _json(messages["call-history-record"])
    assert [item["commit_id"] for item in filtered["commits"]] == [first.commit_id]
    entity_change = filtered["commits"][0]["changes"][0]
    assert entity_change["text"] == "José"
    assert entity_change["fields"] == ["name", "notes"]
    assert _json(messages["call-history-missing"]) == {"commits": []}

    missing_commit = messages["call-commit-missing"]
    assert missing_commit.status == "error"
    refused = _json(missing_commit)
    assert refused["problems"][0]["code"] == "unknown_commit"
    assert refused["problems"][0]["ids"] == ["commit_missing"]

    missing_record = messages["call-missing"]
    assert missing_record.status == "error"
    assert _json(missing_record) == {"detail": "Record not found"}


async def test_a_refusal_is_an_error_result_and_the_run_continues(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
) -> None:
    story_id = await _new_story(story_store, user_id)
    seeded = await commit(
        story_store,
        user_id,
        story_id,
        [
            CreateEntity(fields=EntityFields(name="José"), ref="jose"),
            CreateEntity(fields=EntityFields(name="Witness"), ref="witness"),
            CreateEvent(
                fields=EventFields(title="Arrival", entity_ids=["@jose"]),
                ref="arrival",
            ),
            CreateEvent(
                fields=EventFields(
                    title="Departure",
                    when=[{"kind": "after", "after": {"event_id": "@arrival"}}],
                )
            ),
            CreateUnit(
                fields=NarrativeUnitFields(title="The dock", subject_ids=["@witness"]),
                ref="dock",
            ),
            SetStoryWrite(fields=StoryPatch.model_validate({"unit_ids": ["@dock"]})),
        ],
        CommitSource(source="user"),
    )
    assert isinstance(seeded, Committed)
    before = await story_store.history(user_id, story_id)

    binding, model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call(
                "update_entity",
                {"id": "entity_nobody", "name": "Nobody"},
                "call-unknown",
            ),
            _call("delete_record", {"id": "entity_josé"}, "call-named"),
            _call("delete_record", {"id": "entity_witness"}, "call-unit"),
            _call(
                "create_entity",
                {"name": 'Mara <parameter name="x">'},
                "call-markup",
            ),
            _call(
                "create_property",
                {"entity_id": "entity_nobody", "statement": "Orphan claim."},
                "call-create",
            ),
            _call(
                "update_event",
                {
                    "id": "event_arrival",
                    "when": [
                        {"kind": "before", "before": {"event_id": "event_departure"}}
                    ],
                },
                "call-order",
            ),
            _call("create_entity", {"name": "Clerk"}, "call-clerk"),
            _done(),
        ],
    )
    result = await _invoke(
        _agent(binding, story_store), binding, story_id, "run-refuse", "thread-refuse"
    )
    messages = {message.tool_call_id: message for message in _tool_messages(result)}

    unknown = messages["call-unknown"]
    assert unknown.status == "error"
    unknown_body = _json(unknown)
    unknown_problem = unknown_body["problems"][0]
    assert unknown_problem["code"] == "unknown_id"
    assert unknown_problem["field"] == "id"
    assert unknown_problem["ids"] == ["entity_nobody"]
    assert "entity_josé" in unknown_problem["legal_ids"]
    assert "entity_witness" in unknown_problem["legal_ids"]
    assert unknown_problem["write_index"] == 0

    named = _json(messages["call-named"])
    assert messages["call-named"].status == "error"
    named_problem = next(
        problem
        for problem in named["problems"]
        if problem["code"] == "delete_still_named"
    )
    assert named_problem["record_id"] == "entity_josé"
    assert "event_arrival" in named_problem["referring"]
    assert "Narrative Unit" not in named["message"]

    blocked = _json(messages["call-unit"])
    assert messages["call-unit"].status == "error"
    blocked_problem = next(
        problem
        for problem in blocked["problems"]
        if problem["code"] == "delete_still_named"
    )
    assert "unit_the_dock" in blocked_problem["referring"]
    assert "unit_the_dock (The dock)" in blocked["message"]
    assert "No tool changes a Narrative Unit" in blocked["message"]
    assert "do not retry the delete" in blocked["message"]
    assert "unit_the_dock (The dock)" in blocked_problem["message"]

    markup = _json(messages["call-markup"])
    assert messages["call-markup"].status == "error"
    assert markup["problems"][0]["code"] == "leaked_markup"
    assert markup["problems"][0]["field"] == "name"
    assert markup["problems"][0]["write_index"] == 0

    created = _json(messages["call-create"])
    assert messages["call-create"].status == "error"
    create_problem = next(
        problem for problem in created["problems"] if problem["code"] == "unknown_id"
    )
    assert create_problem["write_index"] == 0
    assert create_problem["record_id"] is None
    assert create_problem["field"] == "entity_id"
    assert "entity_josé" in create_problem["legal_ids"]
    assert "write 0" in create_problem["message"]

    order = _json(messages["call-order"])
    assert messages["call-order"].status == "error"
    order_problem = next(
        problem for problem in order["problems"] if problem["code"] == "span_cycle"
    )
    assert "already recorded" in order_problem["message"]
    assert "event_departure" in order_problem["message"]

    clerk = _json(messages["call-clerk"])
    assert messages["call-clerk"].status == "success"
    assert clerk["created"][0]["id"] == "entity_clerk"

    document = document_from_stored(await story_store.load(user_id, story_id))
    assert [entity.name for entity in document.entities] == ["José", "Witness", "Clerk"]
    assert document.events[0].when == []
    assert all("<parameter" not in entity.name for entity in document.entities)
    assert document.properties == []
    history = await story_store.history(user_id, story_id)
    assert [record.commit_id for record in history if record.source != "tool"] == [
        record.commit_id for record in before
    ]
    assert len(model.calls) == 8


async def test_a_conflict_is_the_409_body_and_nothing_else_is_written(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
) -> None:
    story_id = await _new_story(story_store, user_id)
    created = await commit(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="José", notes="kept"))],
        CommitSource(source="user"),
    )
    assert isinstance(created, Committed)
    wrapper = _MoveOnSecondLoad(story_store, "entity_josé", "moved")
    binding, model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call(
                "update_entity",
                {"id": "entity_josé", "name": "José K."},
                "call-conflict",
            ),
            _done(),
        ],
    )
    result = await _invoke(
        binding.build_agent(
            base_prompt=_BASE,
            tools=story_tools(wrapper),
            checkpointer=InMemorySaver(),
        ),
        binding,
        story_id,
        "run-conflict",
        "thread-conflict",
    )
    message = _tool_messages(result)[0]
    assert message.status == "error"
    body = _json(message)
    assert body["rows"][0]["id"] == "entity_josé"
    assert body["rows"][0]["reason"] == "revision_mismatch"
    assert body["rows"][0]["fields"]["notes"] == "moved"
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert document.entities[0].name == "José"
    assert document.entities[0].notes == "moved"
    assert len(model.calls) == 2


async def test_a_bad_argument_is_an_error_before_the_tool_runs_and_the_run_continues(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
) -> None:
    story_id = await _new_story(story_store, user_id)
    binding, model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call("create_entity", {"notes": "no name"}, "call-bad"),
            _call("create_entity", {"name": "Clerk"}, "call-good"),
            _done(),
        ],
    )
    result = await _invoke(
        _agent(binding, story_store), binding, story_id, "run-schema", "thread-schema"
    )
    messages = _tool_messages(result)
    assert messages[0].status == "error"
    assert isinstance(messages[0].content, str)
    assert "name" in messages[0].content
    assert messages[1].status == "success"
    assert _json(messages[1])["created"][0]["id"] == "entity_clerk"
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert [entity.name for entity in document.entities] == ["Clerk"]
    assert len(model.calls) == 3


async def test_an_unexpected_exception_stops_the_run(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
) -> None:
    binding, model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [_call("read_framing", {}, "call-missing"), _done()],
    )
    with pytest.raises(StoryNotFoundError):
        await _invoke(
            _agent(binding, story_store),
            binding,
            "story-missing",
            "run-boom",
            "thread-boom",
        )
    assert len(model.calls) == 1


async def test_a_missing_story_id_is_a_programming_error(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
) -> None:
    binding, _model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [_call("read_framing", {}, "call-empty")],
    )
    with pytest.raises(RuntimeError, match="story_id is required"):
        await _invoke(
            _agent(binding, story_store), binding, "", "run-empty", "thread-empty"
        )


async def test_revert_undoes_a_commit_and_a_moved_record_is_a_conflict(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
) -> None:
    story_id = await _new_story(story_store, user_id)
    binding, _model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call("create_entity", {"name": "José"}, "call-create"),
            _done(),
        ],
    )
    created_result = await _invoke(
        _agent(binding, story_store),
        binding,
        story_id,
        "run-revert",
        "thread-revert",
    )
    created = _json(_tool_messages(created_result)[0])
    commit_id = created["commit_id"]
    assert isinstance(commit_id, str)

    # A second binding, because the first script already consumed its create.
    revert_binding, _revert_model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call("revert_commits", {"commit_ids": [commit_id]}, "call-revert"),
            _done(),
        ],
    )
    reverted = await _invoke(
        _agent(revert_binding, story_store),
        revert_binding,
        story_id,
        "run-revert-do",
        "thread-revert",
    )
    body = _json(_tool_messages(reverted)[0])
    assert _tool_messages(reverted)[0].status == "success"
    assert "entity_josé" in body["deleted"]
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert document.entities == []
    history = await story_store.history(user_id, story_id)
    undo = next(record for record in history if record.source == "revert")
    assert undo.run_id == "run-revert-do"
    assert undo.thread_id == "thread-revert"
    assert undo.tool_call_id == "call-revert"
    assert undo.reverts == [commit_id]
    assert any(record.commit_id == commit_id for record in history)

    other = await _new_story(story_store, user_id)
    made = await commit(
        story_store,
        user_id,
        other,
        [CreateEntity(fields=EntityFields(name="José", notes="kept"))],
        CommitSource(source="user"),
    )
    assert isinstance(made, Committed)
    assert made.commit_id is not None
    wrapper = _MoveBeforeRevertSave(story_store, "entity_josé", "moved")
    conflict_binding, conflict_model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call(
                "revert_commits",
                {"commit_ids": [made.commit_id]},
                "call-revert-conflict",
            ),
            _done(),
        ],
    )
    conflict = await _invoke(
        conflict_binding.build_agent(
            base_prompt=_BASE,
            tools=story_tools(wrapper),
            checkpointer=InMemorySaver(),
        ),
        conflict_binding,
        other,
        "run-revert-conflict",
        "thread-revert-conflict",
    )
    message = _tool_messages(conflict)[0]
    assert message.status == "error"
    rows = _json(message)["rows"]
    assert rows[0]["id"] == "entity_josé"
    assert rows[0]["reason"] == "revision_mismatch"
    kept = document_from_stored(await story_store.load(user_id, other))
    assert kept.entities[0].name == "José"
    assert kept.entities[0].notes == "moved"
    assert all(
        record.source != "revert"
        for record in await story_store.history(user_id, other)
    )
    assert len(conflict_model.calls) == 2


async def test_a_write_that_changes_nothing_is_not_an_error(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
) -> None:
    story_id = await _new_story(story_store, user_id)
    binding, _model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call("create_entity", {"name": "José", "notes": "kept"}, "call-create"),
            _call("update_entity", {"id": "entity_josé"}, "call-noop"),
            _done(),
        ],
    )
    result = await _invoke(
        _agent(binding, story_store), binding, story_id, "run-noop", "thread-noop"
    )
    messages = _tool_messages(result)
    assert messages[1].status == "success"
    assert _json(messages[1])["commit_id"] is None
    history = await story_store.history(user_id, story_id)
    assert len(history) == 1


async def test_two_writes_in_one_message_both_land(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
) -> None:
    story_id = await _new_story(story_store, user_id)
    binding, model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _calls(
                [
                    ("create_entity", {"name": "José"}, "call-one"),
                    ("create_entity", {"name": "Witness"}, "call-two"),
                ]
            ),
            _done(),
        ],
    )
    result = await _invoke(
        _agent(binding, story_store), binding, story_id, "run-pair", "thread-pair"
    )
    messages = _tool_messages(result)
    assert [message.status for message in messages] == ["success", "success"]
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert {entity.name for entity in document.entities} == {"José", "Witness"}
    assert len(model.calls) == 2


async def test_an_omitted_field_keeps_its_value_and_an_explicit_empty_clears_it(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
) -> None:
    story_id = await _new_story(story_store, user_id)
    binding, _model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call("create_entity", {"name": "José", "notes": "kept"}, "call-create"),
            _call(
                "update_entity",
                {"id": "entity_josé", "name": "José K."},
                "call-name",
            ),
            _call(
                "update_entity",
                {"id": "entity_josé", "notes": ""},
                "call-clear",
            ),
            _call(
                "create_event",
                {"title": "Arrival"},
                "call-event",
            ),
            _call(
                "create_property",
                {
                    "entity_id": "entity_josé",
                    "statement": "José is wary",
                    "caused_by": "event_arrival",
                },
                "call-property",
            ),
            _call(
                "update_property",
                {"id": "prop_josé_is_wary", "caused_by": None},
                "call-null",
            ),
            _done(),
        ],
    )
    result = await _invoke(
        _agent(binding, story_store), binding, story_id, "run-patch", "thread-patch"
    )
    assert all(message.status == "success" for message in _tool_messages(result))
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert document.entities[0].name == "José K."
    assert document.entities[0].notes == ""
    assert document.properties[0].statement == "José is wary"
    assert document.properties[0].caused_by is None


def test_no_model_facing_schema_names_the_story_the_user_or_a_revision(
    story_store: SqlStoryStore,
) -> None:
    for tool in story_tools(story_store):
        bound = convert_to_openai_tool(tool)
        assert isinstance(bound, dict)
        function = bound["function"]
        assert isinstance(function, dict)
        parameters = function["parameters"]
        names: set[str] = set()
        _property_names(parameters, names)
        for forbidden in _FORBIDDEN:
            assert forbidden not in names
        if function["name"] in _CREATES:
            assert "id" not in names


def test_a_writers_edit_is_not_checked_for_leaked_markup(
    settings: Settings, story_store: SqlStoryStore, user_id: str
) -> None:
    # The check lives on the tool. The commit endpoint stores the characters.
    del story_store, user_id
    app = create_app(settings)
    with TestClient(app) as client:
        created = client.post("/api/stories")
        assert created.status_code == 201
        story_id = created.json()["id"]
        response = client.post(
            f"/api/stories/{story_id}/commits",
            json={
                "writes": [
                    {
                        "op": "create",
                        "kind": "entity",
                        "fields": {"name": 'Mara <parameter name="x">'},
                    }
                ]
            },
        )
        assert response.status_code == 200
        assert response.json()["created"][0]["id"].startswith("entity_mara")


def test_story_tools_returns_every_tool(story_store: SqlStoryStore) -> None:
    names = [tool.name for tool in story_tools(story_store)]
    assert names == [
        "read_framing",
        "read_records",
        "read_record",
        "read_named_by",
        "read_event_times",
        "read_statement_times",
        "read_in_force",
        "read_history",
        "read_commit",
        "set_framing",
        "create_entity",
        "create_property",
        "create_assertion",
        "create_event",
        "create_arc",
        "update_entity",
        "update_property",
        "update_assertion",
        "update_event",
        "update_arc",
        "delete_record",
        "revert_commits",
    ]


_WHEN_MODELS = (
    CreatePropertyArgs,
    CreateAssertionArgs,
    CreateEventArgs,
    UpdatePropertyArgs,
    UpdateAssertionArgs,
    UpdateEventArgs,
)
_SCHEMA_KEYS = (
    "oneOf",
    "anyOf",
    "discriminator",
    "const",
    "$defs",
    "$ref",
    "title",
    "default",
)
# The definitions are sent on every model call, so a schema that grows back
# toward the inlined span unions fails here before it ships. 22_000 sits a
# little above the lean definitions.
_SCHEMA_CHARS = 22_000


def _json_objects(text: str) -> list[object]:
    found: list[object] = []
    start = 0
    while True:
        opening = text.find("{", start)
        if opening < 0:
            return found
        depth = 0
        for index in range(opening, len(text)):
            character = text[index]
            if character == "{":
                depth += 1
            elif character == "}":
                depth -= 1
                if depth == 0:
                    found.append(json.loads(text[opening : index + 1]))
                    start = index + 1
                    break
        else:
            return found


def _span_models() -> tuple[type[BaseModel], ...]:
    union = get_args(Span)[0]
    return tuple(model for model in get_args(union) if isinstance(model, type))


def _kind_value(model: type[BaseModel]) -> str:
    annotation = model.model_fields["kind"].annotation
    values = [value for value in get_args(annotation) if isinstance(value, str)]
    assert len(values) == 1
    return values[0]


def _edge_values() -> list[str]:
    annotation = EventPoint.model_fields["edge"].annotation
    values: list[str] = []
    for option in get_args(annotation):
        values.extend(value for value in get_args(option) if isinstance(value, str))
    assert values
    return values


def _point_names() -> list[str]:
    names = list(TimestampPoint.model_fields)
    names.extend(
        name
        for name in EventPoint.model_fields
        if name not in TimestampPoint.model_fields
    )
    return names


def _schema_keys(node: object, found: list[str], *, field: str | None = None) -> None:
    if isinstance(node, list):
        for item in node:
            _schema_keys(item, found, field=field)
        return
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        if key == "properties" and isinstance(value, dict):
            for name, schema in value.items():
                _schema_keys(schema, found, field=name)
            continue
        if key == "anyOf" and field == "caused_by":
            _schema_keys(value, found, field=field)
            continue
        if key in _SCHEMA_KEYS:
            found.append(key)
        _schema_keys(value, found, field=field)


def _compact(bound: dict[str, Any]) -> int:
    return len(json.dumps(bound, separators=(",", ":"), ensure_ascii=False))


def test_every_when_example_validates_against_the_argument_model() -> None:
    event_examples = 0
    property_examples = 0
    for model in _WHEN_MODELS:
        description = model.model_fields["when"].description
        assert description
        examples = _json_objects(description)
        if model is CreateEventArgs:
            event_examples = len(examples)
        elif model is CreatePropertyArgs:
            property_examples = len(examples)
        annotation = cast(Any, model.model_fields["when"].annotation)
        adapter = TypeAdapter(annotation)
        for example in examples:
            adapter.validate_python([example])
    assert event_examples == 4
    assert property_examples == 2


def test_the_when_schema_matches_the_span_types() -> None:
    members = _span_models()
    kinds = [_kind_value(model) for model in members]
    slots: list[str] = []
    for model in members:
        for name in model.model_fields:
            if name != "kind" and name not in slots:
                slots.append(name)
    event_items = EVENT_WHEN_SCHEMA["items"]
    claim_items = CLAIM_WHEN_SCHEMA["items"]
    assert isinstance(event_items, dict)
    assert isinstance(claim_items, dict)
    event_properties = event_items["properties"]
    claim_properties = claim_items["properties"]
    assert isinstance(event_properties, dict)
    assert isinstance(claim_properties, dict)
    event_kind = event_properties["kind"]
    claim_kind = claim_properties["kind"]
    assert isinstance(event_kind, dict)
    assert isinstance(claim_kind, dict)
    assert event_kind["enum"] == kinds
    assert list(event_properties) == ["kind", *slots]
    claim_members = [
        model for model in members if _kind_value(model) not in {"after", "before"}
    ]
    claim_kinds = [_kind_value(model) for model in claim_members]
    claim_slots: list[str] = []
    for model in claim_members:
        for name in model.model_fields:
            if name != "kind" and name not in claim_slots:
                claim_slots.append(name)
    assert claim_kind["enum"] == claim_kinds
    assert list(claim_properties) == ["kind", *claim_slots]
    point = event_properties["at"]
    assert isinstance(point, dict)
    point_properties = point["properties"]
    assert isinstance(point_properties, dict)
    assert list(point_properties) == _point_names()
    edge = point_properties["edge"]
    assert isinstance(edge, dict)
    assert edge["enum"] == _edge_values()
    for items in (event_items, claim_items):
        assert "required" not in items
        assert "description" not in items
        assert "additionalProperties" not in items
    for schema in point_properties.values():
        assert isinstance(schema, dict)
        assert "description" not in schema
        assert "additionalProperties" not in schema


def test_the_bound_schemas_stay_portable_and_small_enough_for_every_call(
    story_store: SqlStoryStore,
) -> None:
    total = 0
    saw_caused_by = False
    for tool in story_tools(story_store):
        bound = convert_to_openai_tool(tool)
        assert isinstance(bound, dict)
        total += _compact(bound)
        function = bound["function"]
        assert isinstance(function, dict)
        parameters = function["parameters"]
        found: list[str] = []
        _schema_keys(parameters, found)
        assert found == []
        if tool.name in {"create_property", "update_property"}:
            assert isinstance(parameters, dict)
            properties = parameters["properties"]
            assert isinstance(properties, dict)
            caused_by = properties["caused_by"]
            assert isinstance(caused_by, dict)
            options = caused_by["anyOf"]
            assert isinstance(options, list)
            assert {"type": "null"} in options
            saw_caused_by = True
    assert saw_caused_by
    assert total < _SCHEMA_CHARS


async def test_a_span_the_schema_allows_and_the_record_rejects_is_readable(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    story_store: SqlStoryStore,
    call_log_store: SqlCallLogStore,
    user_id: str,
) -> None:
    story_id = await _new_story(story_store, user_id)
    binding, _model = await _binding(
        config_store,
        secrets_store,
        user_id,
        call_log_store,
        [
            _call(
                "create_event",
                {
                    "title": "Both",
                    "when": [
                        {
                            "kind": "at",
                            "at": {
                                "timestamp": "1888-03-01",
                                "event_id": "event_other",
                            },
                        }
                    ],
                },
                "call-both",
            ),
            _call(
                "create_event",
                {
                    "title": "Extra",
                    "when": [
                        {
                            "kind": "range",
                            "start": {"timestamp": "1888-03-01"},
                            "at": {"timestamp": "1888-03-01"},
                        }
                    ],
                },
                "call-extra",
            ),
            _call("create_entity", {"name": "Mara"}, "call-entity"),
            _done(),
        ],
    )
    result = await _invoke(
        _agent(binding, story_store),
        binding,
        story_id,
        "run-span-shape",
        "thread-span-shape",
    )
    messages = _tool_messages(result)
    assert [message.status for message in messages] == ["error", "error", "success"]
    both = messages[0].content
    extra = messages[1].content
    assert isinstance(both, str)
    assert isinstance(extra, str)
    assert "when.0.at.at" in both
    assert "exactly one of timestamp or event_id" in both
    assert "when.0.range.at" in extra
    assert "Extra inputs are not permitted" in extra
    document = document_from_stored(await story_store.load(user_id, story_id))
    assert document.events == []
    assert document.entities[0].name == "Mara"
