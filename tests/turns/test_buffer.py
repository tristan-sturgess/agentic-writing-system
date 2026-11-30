"""Replay from a sequence, and a finished buffer that has nothing new."""

from __future__ import annotations

import asyncio

from agentic_writing_system.turns.buffer import TurnBuffer
from agentic_writing_system.turns.events import (
    AssistantDeltaData,
    DoneData,
    StartedData,
    TurnEvent,
)


async def _collect(buffer: TurnBuffer, after: int) -> list[TurnEvent]:
    return [event async for event in buffer.subscribe(after)]


async def test_subscribe_sends_only_the_events_after_the_cursor() -> None:
    buffer = TurnBuffer()
    await buffer.append("started", StartedData(turn_id="t"))
    await buffer.append("assistant_delta", AssistantDeltaData(text="a"))
    await buffer.append("done", DoneData())

    assert [event.sequence for event in await _collect(buffer, 0)] == [1, 2, 3]
    assert [event.sequence for event in await _collect(buffer, 1)] == [2, 3]
    assert await asyncio.wait_for(_collect(buffer, 3), timeout=1) == []
    assert await asyncio.wait_for(_collect(buffer, 9), timeout=1) == []


async def test_a_closed_buffer_ends_after_the_events_it_has() -> None:
    buffer = TurnBuffer()
    await buffer.append("started", StartedData(turn_id="t"))
    await buffer.append("assistant_delta", AssistantDeltaData(text="a"))
    await buffer.close()

    assert [event.sequence for event in await _collect(buffer, 1)] == [2]
    assert await asyncio.wait_for(_collect(buffer, 2), timeout=1) == []


async def test_subscribe_waits_for_the_events_after_its_cursor() -> None:
    buffer = TurnBuffer()
    await buffer.append("started", StartedData(turn_id="t"))

    async def collect() -> list[int]:
        found: list[int] = []
        async for event in buffer.subscribe(1):
            found.append(event.sequence)
            if event.event == "done":
                return found
        return found

    task = asyncio.create_task(collect())
    await asyncio.sleep(0)
    await buffer.append("assistant_delta", AssistantDeltaData(text="b"))
    await buffer.append("done", DoneData())
    assert await asyncio.wait_for(task, timeout=1) == [2, 3]
