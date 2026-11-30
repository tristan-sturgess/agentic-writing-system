"""A turn's events, kept in the process for the run and a short grace after.

A subscriber sends the last sequence it saw and receives the events after
it, then the live ones. With no cursor it reads from sequence 1. When the
grace ends the buffer is dropped, and a later subscriber is answered from
the turn row instead.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator

from agentic_writing_system.turns.events import (
    TERMINAL,
    EventData,
    EventName,
    TurnEvent,
)


class TurnBuffer:
    """The events of one turn, in order."""

    def __init__(self) -> None:
        self._events: list[TurnEvent] = []
        self._condition = asyncio.Condition()
        self._closed = False

    async def append(self, event: EventName, data: EventData) -> TurnEvent:
        """Add the next event. The sequence number is one past the last."""
        async with self._condition:
            item = TurnEvent(len(self._events) + 1, event, data)
            self._events.append(item)
            self._condition.notify_all()
            return item

    async def close(self) -> None:
        """Wake subscribers without a terminal event.

        The task does this when it is cancelled. The row is not finished here.
        """
        async with self._condition:
            self._closed = True
            self._condition.notify_all()

    def snapshot(self) -> tuple[TurnEvent, ...]:
        """The events recorded so far, in order."""
        return tuple(self._events)

    async def subscribe(self, after: int = 0) -> AsyncGenerator[TurnEvent]:
        """Events with a sequence greater than `after`, then each new one.

        `after` 0 starts at sequence 1. A finished buffer whose terminal
        event is already at or before `after` ends without sending it again.
        A buffer closed without a terminal event ends once its events are sent.
        """
        index = after
        while True:
            async with self._condition:
                while (
                    index >= len(self._events)
                    and not self._closed
                    and not _finished(self._events)
                ):
                    await self._condition.wait()
                if index >= len(self._events):
                    return
                item = self._events[index]
                index += 1
            yield item
            if item.event in TERMINAL:
                return


class TurnBuffers:
    """The buffers still held, and the tasks that drop them after the grace."""

    def __init__(self, grace_seconds: float) -> None:
        self._grace = grace_seconds
        self._buffers: dict[str, TurnBuffer] = {}
        self._drops: set[asyncio.Task[None]] = set()

    def add(self, turn_id: str, buffer: TurnBuffer) -> None:
        self._buffers[turn_id] = buffer

    def get(self, turn_id: str) -> TurnBuffer | None:
        return self._buffers.get(turn_id)

    def drop(self, turn_id: str) -> None:
        """Forget the buffer now. The grace wait calls this when it ends."""
        self._buffers.pop(turn_id, None)

    def schedule_drop(self, turn_id: str) -> None:
        """Drop the buffer after the grace. The terminal event is already in it."""
        task = asyncio.create_task(self._drop_later(turn_id))
        self._drops.add(task)
        task.add_done_callback(self._drops.discard)

    async def aclose(self) -> None:
        """Cancel the grace waits and drop every buffer. Used at shutdown."""
        pending = list(self._drops)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._buffers.clear()

    async def _drop_later(self, turn_id: str) -> None:
        await asyncio.sleep(self._grace)
        self.drop(turn_id)


def _finished(events: list[TurnEvent]) -> bool:
    return bool(events) and events[-1].event in TERMINAL
