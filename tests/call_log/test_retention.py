"""The local retention pass deletes old heartbeats and keeps going after a failure."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import pytest

from agentic_writing_system.call_log.retention import (
    HEARTBEAT_MAX_AGE,
    Retention,
    cited_call_ids,
    delete_old_heartbeats,
)


def test_nothing_is_cited_until_the_evaluation_store_exists() -> None:
    assert cited_call_ids() == frozenset()


async def test_heartbeat_retention_cuts_at_one_day() -> None:
    seen: list[datetime] = []

    class Store:
        async def adelete_heartbeats(self, *, older_than: datetime) -> int:
            seen.append(older_than)
            return 3

        async def adelete(self, *_args: object, **_kwargs: object) -> int:
            raise AssertionError("the local pass must not delete call records")

    now = datetime(2026, 6, 2, 15, 30, tzinfo=UTC)
    removed = await delete_old_heartbeats(Store(), now=now)
    assert removed == 3
    assert seen == [now - HEARTBEAT_MAX_AGE]
    assert HEARTBEAT_MAX_AGE == timedelta(days=1)


async def test_a_failed_pass_is_logged_and_the_loop_continues(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Store:
        def __init__(self) -> None:
            self.calls = 0

        async def adelete_heartbeats(self, *, older_than: datetime) -> int:
            del older_than
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("disk")
            return 0

    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 2:
            raise asyncio.CancelledError

    store = Store()
    retention = Retention(store, interval=5.0, sleep=sleep)
    with caplog.at_level(logging.ERROR), pytest.raises(asyncio.CancelledError):
        await retention.run()

    assert store.calls == 2
    assert slept == [5.0, 5.0]
    assert retention.started.is_set()
    assert any("retention" in record.message for record in caplog.records)
