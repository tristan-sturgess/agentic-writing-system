"""A busy error past the engine timeout is retried, without a real sleep."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any, cast

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import (
    CommitSource,
    GuardRow,
    Saved,
    StoreBusyError,
    StoryNotFoundError,
)


class _BusyEngine:
    """The real engine, except the next ``remaining`` opens raise busy."""

    def __init__(
        self,
        real: AsyncEngine,
        remaining: list[int],
        message: str,
    ) -> None:
        self._real = real
        self._remaining = remaining
        self._message = message

    def execution_options(self, **kwargs: Any) -> _BusyEngine:
        return _BusyEngine(
            self._real.execution_options(**kwargs),
            self._remaining,
            self._message,
        )

    def begin(self) -> Any:
        return self._enter(self._real.begin)

    def connect(self) -> Any:
        return self._enter(self._real.connect)

    def _enter(self, open_connection: Callable[[], Any]) -> Any:
        if self._remaining[0] > 0:
            self._remaining[0] -= 1
            raise OperationalError(
                "BEGIN",
                {},
                sqlite3.OperationalError(self._message),
            )
        return open_connection()


def _store(
    engine: AsyncEngine,
    remaining: list[int],
    slept: list[float],
    *,
    message: str = "database is locked",
    attempts: int = 3,
) -> SqlStoryStore:
    async def sleep(delay: float) -> None:
        slept.append(delay)

    gate = _BusyEngine(engine, remaining, message)
    return SqlStoryStore(
        cast(AsyncEngine, gate),
        busy_attempts=attempts,
        busy_backoff_s=0.05,
        busy_sleep=sleep,
    )


@pytest.mark.asyncio
async def test_busy_a_few_times_then_succeeds_for_create_load_save_and_history(
    engine: AsyncEngine, user_id: str
) -> None:
    remaining = [2]
    slept: list[float] = []
    store = _store(engine, remaining, slept)
    story = await store.create(user_id)
    assert slept == [0.05, 0.1]
    assert remaining[0] == 0

    remaining[0] = 2
    loaded = await store.load(user_id, story.story_id)
    assert loaded.story.story_id == story.story_id
    assert slept == [0.05, 0.1, 0.05, 0.1]

    remaining[0] = 2
    saved = await store.save(
        user_id,
        story.story_id,
        [GuardRow(record_id=None, expected_revision=loaded.story.revision)],
        CommitSource(source="user"),
    )
    assert isinstance(saved, Saved)
    assert slept[-2:] == [0.05, 0.1]

    remaining[0] = 2
    history = await store.history(user_id, story.story_id)
    assert len(history) == 1
    assert slept[-2:] == [0.05, 0.1]
    assert remaining[0] == 0


@pytest.mark.asyncio
async def test_busy_past_the_attempts_raises_store_busy(
    engine: AsyncEngine, user_id: str
) -> None:
    remaining = [3]
    slept: list[float] = []
    store = _store(engine, remaining, slept)
    with pytest.raises(StoreBusyError, match="busy"):
        await store.load(user_id, "missing")
    assert slept == [0.05, 0.1]
    assert remaining[0] == 0


@pytest.mark.asyncio
async def test_an_error_that_is_not_busy_is_not_retried(
    engine: AsyncEngine, user_id: str
) -> None:
    remaining = [5]
    slept: list[float] = []
    store = _store(engine, remaining, slept, message="disk I/O error")
    with pytest.raises(OperationalError):
        await store.create(user_id)
    assert slept == []
    assert remaining[0] == 4


@pytest.mark.asyncio
async def test_a_missing_story_is_not_retried_as_busy(
    engine: AsyncEngine, user_id: str
) -> None:
    remaining = [0]
    slept: list[float] = []
    store = _store(engine, remaining, slept)
    with pytest.raises(StoryNotFoundError):
        await store.load(user_id, "missing")
    assert slept == []
