"""A conversation row is scoped to its owner and removed with its story."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.stores.sql_conversation_store import SqlConversationStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import StoryNotFoundError
from agentic_writing_system.stores.users import SqlUserStore


@pytest.mark.asyncio
async def test_create_then_get_returns_the_conversation(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    story = await story_store.create(user_id)
    store = SqlConversationStore(engine)
    created = await store.create(user_id, story.story_id)
    fetched = await store.get(user_id, created.conversation_id)
    assert fetched == created
    assert fetched is not None
    assert fetched.story_id == story.story_id
    assert fetched.user_id == user_id


@pytest.mark.asyncio
async def test_latest_returns_the_newest_of_two(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    story = await story_store.create(user_id)
    store = SqlConversationStore(engine)
    first = await store.create(user_id, story.story_id)
    second = await store.create(user_id, story.story_id)
    latest = await store.latest(user_id, story.story_id)
    assert latest == second
    assert latest != first
    assert await store.get(user_id, first.conversation_id) == first


@pytest.mark.asyncio
async def test_another_user_cannot_get_or_see_a_conversation(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    story = await story_store.create(user_id)
    store = SqlConversationStore(engine)
    created = await store.create(user_id, story.story_id)
    await SqlUserStore(engine).ensure_user("other")
    assert await store.get("other", created.conversation_id) is None
    assert await store.latest("other", story.story_id) is None


@pytest.mark.asyncio
async def test_create_on_a_story_the_user_does_not_own_is_refused(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    await SqlUserStore(engine).ensure_user("other")
    theirs = await story_store.create("other")
    store = SqlConversationStore(engine)
    with pytest.raises(StoryNotFoundError):
        await store.create(user_id, theirs.story_id)
    with pytest.raises(StoryNotFoundError):
        await store.create(user_id, "missing-story")


@pytest.mark.asyncio
async def test_deleting_the_story_removes_its_conversations(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    story = await story_store.create(user_id)
    other = await story_store.create(user_id)
    store = SqlConversationStore(engine)
    created = await store.create(user_id, story.story_id)
    kept = await store.create(user_id, other.story_id)
    await story_store.delete(user_id, story.story_id)
    assert await store.get(user_id, created.conversation_id) is None
    assert await store.latest(user_id, story.story_id) is None
    assert await store.get(user_id, kept.conversation_id) == kept


@pytest.mark.asyncio
async def test_latest_of_one_workflow_does_not_return_the_other(
    engine: AsyncEngine, user_id: str, story_store: SqlStoryStore
) -> None:
    story = await story_store.create(user_id)
    store = SqlConversationStore(engine)
    arc = await store.create(user_id, story.story_id)
    narrative = await store.create(user_id, story.story_id, workflow="narrative")
    assert arc.workflow == "chat"
    assert narrative.workflow == "narrative"
    assert await store.latest(user_id, story.story_id, workflow="chat") == arc
    assert (
        await store.latest(user_id, story.story_id, workflow="narrative") == narrative
    )
    listed = await store.list_for_story(user_id, story.story_id, workflow="narrative")
    assert [row.conversation_id for row in listed] == [narrative.conversation_id]
