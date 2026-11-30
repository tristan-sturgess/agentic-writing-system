"""Turn rows, and a conversation's list and delete, on a real SQLite file."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.stores.conversation_store import (
    ConversationBusyError,
    ConversationNotFoundError,
)
from agentic_writing_system.stores.sql_conversation_store import SqlConversationStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.sql_turn_store import SqlTurnStore
from agentic_writing_system.stores.tables import conversations
from agentic_writing_system.stores.turn_store import (
    Turn,
    TurnAlreadyRunningError,
)
from agentic_writing_system.stores.users import SqlUserStore


async def _conversation(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> tuple[SqlConversationStore, SqlTurnStore, str]:
    story = await story_store.create(user_id)
    conversations_store = SqlConversationStore(engine)
    created = await conversations_store.create(user_id, story.story_id)
    return conversations_store, SqlTurnStore(engine), created.conversation_id


@pytest.mark.asyncio
async def test_start_turn_uses_the_conversations_story(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    """The story id on the row is the conversation's, not the caller's guess.

    `start_turn` refuses a story id that does not match the conversation.
    """
    store, turns, conversation_id = await _conversation(engine, user_id, story_store)
    conversation = await store.get(user_id, conversation_id)
    assert conversation is not None
    started = await turns.start_turn(
        user_id=user_id,
        conversation_id=conversation_id,
        story_id=conversation.story_id,
        run_id="run-1",
        workflow_run_id="",
        instance_id="instance",
    )
    assert started.status == "running"
    assert started.story_id == conversation.story_id
    assert started.stop_requested_at is None
    assert started.ended_by is None
    assert started.finished_at is None
    assert await turns.get_turn(user_id, started.turn_id) == started
    assert turns.get_turn_sync(user_id, started.turn_id) == started
    with pytest.raises(ConversationNotFoundError):
        await turns.start_turn(
            user_id=user_id,
            conversation_id=conversation_id,
            story_id="not-this-story",
            run_id="run-2",
            workflow_run_id="",
            instance_id="instance",
        )


@pytest.mark.asyncio
async def test_a_second_start_loses_and_names_the_running_turn(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    _store, turns, conversation_id = await _conversation(engine, user_id, story_store)
    conversation = await _store.get(user_id, conversation_id)
    assert conversation is not None
    first = await turns.start_turn(
        user_id=user_id,
        conversation_id=conversation_id,
        story_id=conversation.story_id,
        run_id="run-1",
        workflow_run_id="",
        instance_id="instance",
    )
    with pytest.raises(TurnAlreadyRunningError) as caught:
        await turns.start_turn(
            user_id=user_id,
            conversation_id=conversation_id,
            story_id=conversation.story_id,
            run_id="run-2",
            workflow_run_id="",
            instance_id="instance",
        )
    assert caught.value.turn_id == first.turn_id
    assert len(await turns.list_turns(user_id, conversation_id)) == 1


@pytest.mark.asyncio
async def test_two_starts_at_once_cannot_both_win(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    _store, turns, conversation_id = await _conversation(engine, user_id, story_store)
    conversation = await _store.get(user_id, conversation_id)
    assert conversation is not None

    async def start(run_id: str) -> Turn:
        return await turns.start_turn(
            user_id=user_id,
            conversation_id=conversation_id,
            story_id=conversation.story_id,
            run_id=run_id,
            workflow_run_id="",
            instance_id="instance",
        )

    outcomes = await asyncio.gather(
        start("run-a"), start("run-b"), return_exceptions=True
    )
    wins = [item for item in outcomes if isinstance(item, Turn)]
    losses = [item for item in outcomes if isinstance(item, TurnAlreadyRunningError)]
    assert len(wins) == 1
    assert len(losses) == 1
    assert losses[0].turn_id == wins[0].turn_id


@pytest.mark.asyncio
async def test_request_stop_is_idempotent_and_a_no_op_after_the_turn_ends(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    _store, turns, conversation_id = await _conversation(engine, user_id, story_store)
    conversation = await _store.get(user_id, conversation_id)
    assert conversation is not None
    started = await turns.start_turn(
        user_id=user_id,
        conversation_id=conversation_id,
        story_id=conversation.story_id,
        run_id="run-1",
        workflow_run_id="",
        instance_id="instance",
    )
    stopped = await turns.request_stop(user_id, started.turn_id)
    again = await turns.request_stop(user_id, started.turn_id)
    assert stopped is not None
    assert again is not None
    assert again.stop_requested_at == stopped.stop_requested_at
    assert again.status == "running"
    finished = await turns.finish_turn(
        user_id, started.turn_id, status="cancelled", ended_by="stop"
    )
    assert finished is not None
    assert finished.status == "cancelled"
    assert finished.ended_by == "stop"
    assert finished.finished_at is not None
    assert finished.stop_requested_at == stopped.stop_requested_at
    left = await turns.request_stop(user_id, started.turn_id)
    assert left is not None
    assert left.status == "cancelled"
    assert left.stop_requested_at == stopped.stop_requested_at


@pytest.mark.asyncio
async def test_finish_sets_the_error_and_a_second_finish_does_not(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    _store, turns, conversation_id = await _conversation(engine, user_id, story_store)
    conversation = await _store.get(user_id, conversation_id)
    assert conversation is not None
    started = await turns.start_turn(
        user_id=user_id,
        conversation_id=conversation_id,
        story_id=conversation.story_id,
        run_id="run-1",
        workflow_run_id="",
        instance_id="instance",
    )
    finished = await turns.finish_turn(
        user_id, started.turn_id, status="error", error="RuntimeError: broke"
    )
    assert finished is not None
    assert finished.error == "RuntimeError: broke"
    assert finished.ended_by is None
    again = await turns.finish_turn(user_id, started.turn_id, status="success")
    assert again is not None
    assert again.status == "error"
    assert again.error == "RuntimeError: broke"


@pytest.mark.asyncio
async def test_another_user_cannot_see_a_turn(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    _store, turns, conversation_id = await _conversation(engine, user_id, story_store)
    conversation = await _store.get(user_id, conversation_id)
    assert conversation is not None
    started = await turns.start_turn(
        user_id=user_id,
        conversation_id=conversation_id,
        story_id=conversation.story_id,
        run_id="run-1",
        workflow_run_id="",
        instance_id="instance",
    )
    await SqlUserStore(engine).ensure_user("other")
    assert await turns.get_turn("other", started.turn_id) is None
    assert turns.get_turn_sync("other", started.turn_id) is None
    assert await turns.request_stop("other", started.turn_id) is None
    assert await turns.list_turns("other", conversation_id) == []


@pytest.mark.asyncio
async def test_deleting_the_conversation_removes_its_turns(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    store, turns, conversation_id = await _conversation(engine, user_id, story_store)
    conversation = await store.get(user_id, conversation_id)
    assert conversation is not None
    started = await turns.start_turn(
        user_id=user_id,
        conversation_id=conversation_id,
        story_id=conversation.story_id,
        run_id="run-1",
        workflow_run_id="",
        instance_id="instance",
    )
    await turns.finish_turn(user_id, started.turn_id, status="success")
    assert await store.delete(user_id, conversation_id) is True
    assert await turns.get_turn(user_id, started.turn_id) is None
    assert await store.delete(user_id, conversation_id) is False


@pytest.mark.asyncio
async def test_a_running_turn_refuses_the_delete(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    store, turns, conversation_id = await _conversation(engine, user_id, story_store)
    conversation = await store.get(user_id, conversation_id)
    assert conversation is not None
    started = await turns.start_turn(
        user_id=user_id,
        conversation_id=conversation_id,
        story_id=conversation.story_id,
        run_id="run-1",
        workflow_run_id="",
        instance_id="instance",
    )
    with pytest.raises(ConversationBusyError) as caught:
        await store.delete(user_id, conversation_id)
    assert caught.value.turn_id == started.turn_id
    assert await store.get(user_id, conversation_id) is not None


@pytest.mark.asyncio
async def test_a_running_turn_blocks_only_while_its_instance_is_alive(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    store, turns, conversation_id = await _conversation(engine, user_id, story_store)
    conversation = await store.get(user_id, conversation_id)
    assert conversation is not None
    dead = await turns.start_turn(
        user_id=user_id,
        conversation_id=conversation_id,
        story_id=conversation.story_id,
        run_id="run-dead",
        workflow_run_id="",
        instance_id="dead",
    )
    live = await turns.start_turn(
        user_id=user_id,
        conversation_id=conversation_id,
        story_id=conversation.story_id,
        run_id="run-live",
        workflow_run_id="",
        instance_id="live",
        live_instance_ids=set(),
    )
    with pytest.raises(TurnAlreadyRunningError) as caught:
        await turns.start_turn(
            user_id=user_id,
            conversation_id=conversation_id,
            story_id=conversation.story_id,
            run_id="run-next",
            workflow_run_id="",
            instance_id="other",
            live_instance_ids={"live"},
        )
    assert caught.value.turn_id == live.turn_id
    assert caught.value.turn_id != dead.turn_id
    with pytest.raises(ConversationBusyError) as busy:
        await store.delete(user_id, conversation_id, live_instance_ids={"live"})
    assert busy.value.turn_id == live.turn_id
    assert await store.delete(user_id, conversation_id, live_instance_ids=set()) is True
    assert await store.get(user_id, conversation_id) is None


@pytest.mark.asyncio
async def test_list_is_newest_first_and_names_the_latest_turn(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    story = await story_store.create(user_id)
    store = SqlConversationStore(engine)
    turns = SqlTurnStore(engine)
    older = await store.create(user_id, story.story_id)
    newer = await store.create(user_id, story.story_id)
    empty = await store.list_for_story(user_id, story.story_id)
    assert [row.conversation_id for row in empty] == [
        newer.conversation_id,
        older.conversation_id,
    ]
    assert empty[0].turn_id is None
    started = await turns.start_turn(
        user_id=user_id,
        conversation_id=newer.conversation_id,
        story_id=story.story_id,
        run_id="run-1",
        workflow_run_id="",
        instance_id="instance",
    )
    await turns.finish_turn(user_id, started.turn_id, status="success")
    second = await turns.start_turn(
        user_id=user_id,
        conversation_id=newer.conversation_id,
        story_id=story.story_id,
        run_id="run-2",
        workflow_run_id="",
        instance_id="instance",
    )
    listed = await store.list_for_story(user_id, story.story_id)
    assert listed[0].turn_id == second.turn_id
    assert listed[0].turn_status == "running"
    assert listed[1].turn_id is None
    ordered = await turns.list_turns(user_id, newer.conversation_id)
    assert [turn.turn_id for turn in ordered] == [started.turn_id, second.turn_id]


@pytest.mark.asyncio
async def test_latest_breaks_equal_timestamps_by_conversation_id(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    story = await story_store.create(user_id)
    store = SqlConversationStore(engine)
    first = await store.create(user_id, story.story_id)
    second = await store.create(user_id, story.story_id)
    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    async with engine.begin() as conn:
        await conn.execute(
            update(conversations)
            .where(conversations.c.story_id == story.story_id)
            .values(created_at=stamp)
        )
    latest = await store.latest(user_id, story.story_id)
    assert latest is not None
    assert latest.conversation_id == max(first.conversation_id, second.conversation_id)
    listed = await store.list_for_story(user_id, story.story_id)
    assert [row.conversation_id for row in listed] == sorted(
        [first.conversation_id, second.conversation_id], reverse=True
    )
