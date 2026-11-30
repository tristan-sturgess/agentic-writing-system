"""The alive rule, and the loop that writes a heartbeat."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import pytest

from agentic_writing_system.call_log.heartbeat import (
    HEARTBEAT_TTL,
    Heartbeat,
    instance_alive,
    is_interrupted,
)


def test_a_fresh_beat_is_alive_a_91_second_beat_is_dead_and_no_row_is_dead() -> None:
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    assert instance_alive(now, now=now) is True
    # A beat exactly 90 seconds old is still inside the window.
    assert instance_alive(now - HEARTBEAT_TTL, now=now) is True
    assert instance_alive(now - timedelta(seconds=91), now=now) is False
    assert instance_alive(None, now=now) is False
    assert is_interrupted("running", None, now=now) is True
    assert is_interrupted("running", now - timedelta(seconds=91), now=now) is True
    assert is_interrupted("running", now, now=now) is False
    assert is_interrupted("success", None, now=now) is False
    assert is_interrupted("cancelled", None, now=now) is False
    assert is_interrupted("error", None, now=now) is False


async def test_the_heartbeat_writes_at_start_and_on_its_interval(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Store:
        def __init__(self) -> None:
            self.calls: list[tuple[str, datetime, datetime]] = []
            self.failures = 0

        async def abeat(
            self, instance_id: str, *, started_at: datetime, beat_at: datetime
        ) -> None:
            if self.failures == 0:
                self.failures += 1
                raise RuntimeError("disk")
            self.calls.append((instance_id, started_at, beat_at))

    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 3:
            raise asyncio.CancelledError

    started = datetime(2026, 1, 1, tzinfo=UTC)
    first = datetime(2026, 1, 1, 0, 0, 30, tzinfo=UTC)
    second = datetime(2026, 1, 1, 0, 1, tzinfo=UTC)
    times = iter((started, started, first, second))

    def clock() -> datetime:
        return next(times)

    store = Store()
    heartbeat = Heartbeat(store, "inst", interval=30.0, clock=clock, sleep=sleep)
    with caplog.at_level(logging.ERROR), pytest.raises(asyncio.CancelledError):
        await heartbeat.run()

    assert store.failures == 1
    assert [(call[1], call[2]) for call in store.calls] == [
        (started, first),
        (started, second),
    ]
    assert slept == [30.0, 30.0, 30.0]
    assert any("heartbeat" in record.message for record in caplog.records)
    assert heartbeat.started.is_set()
