"""Whether an instance is alive, and the loop that publishes this process.

A running turn, call, or run is interrupted when its instance is not alive.
The row stays `running`. Callers derive the flag from these heartbeats.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

logger = logging.getLogger(__name__)

# A beat about every 30 seconds, and dead after three missed beats.
HEARTBEAT_INTERVAL = timedelta(seconds=30)
HEARTBEAT_TTL = timedelta(seconds=90)


class HeartbeatWriter(Protocol):
    """The one write the loop needs. A failure is the loop's to log."""

    async def abeat(
        self, instance_id: str, *, started_at: datetime, beat_at: datetime
    ) -> None:
        """Insert this instance's row, or move its beat time forward."""
        ...


class HeartbeatReader(Protocol):
    """The rows the interrupted rule reads."""

    async def aheartbeats(self) -> list[HeartbeatRow]:
        """Every instance's heartbeat. An unreadable row is absent."""
        ...


@dataclass(frozen=True)
class HeartbeatRow:
    """One instance's heartbeat. `started_at` is when the process began."""

    instance_id: str
    started_at: datetime
    beat_at: datetime


@dataclass(frozen=True)
class Liveness:
    """Heartbeats read at one instant, and the instances alive then."""

    now: datetime
    beats: dict[str, datetime]
    live: frozenset[str]

    def interrupted(self, status: str, instance_id: str) -> bool:
        """Whether a record with this status and instance is interrupted."""
        return is_interrupted(status, self.beats.get(instance_id), now=self.now)


def instance_alive(
    beat_at: datetime | None,
    *,
    now: datetime,
    ttl: timedelta = HEARTBEAT_TTL,
) -> bool:
    """Whether a heartbeat at `beat_at` counts as alive at `now`.

    None, a missing row, is dead. A beat 90 seconds old is still alive; a
    beat older than that is dead. `ttl` is the window, 90 seconds unless a
    caller is exercising the same rule on a shorter clock.
    """
    if beat_at is None:
        return False
    return _aware(now) - _aware(beat_at) <= ttl


def is_interrupted(
    status: str,
    beat_at: datetime | None,
    *,
    now: datetime,
    ttl: timedelta = HEARTBEAT_TTL,
) -> bool:
    """A `running` record is interrupted when its instance is not alive.

    Any other status is not interrupted. The caller passes that instance's
    beat, or None when the instance has no row.
    """
    if status != "running":
        return False
    return not instance_alive(beat_at, now=now, ttl=ttl)


async def read_liveness(
    store: HeartbeatReader,
    *,
    now: datetime | None = None,
    ttl: timedelta = HEARTBEAT_TTL,
) -> Liveness:
    """The live instances at `now`, from one read of the heartbeat rows."""
    current = _aware(now) if now is not None else datetime.now(UTC)
    rows = await store.aheartbeats()
    beats = {row.instance_id: row.beat_at for row in rows}
    live = frozenset(
        instance_id
        for instance_id, beat_at in beats.items()
        if instance_alive(beat_at, now=current, ttl=ttl)
    )
    return Liveness(now=current, beats=beats, live=live)


class Heartbeat:
    """Writes this process's heartbeat until the task is cancelled.

    The first beat runs before `started` is set, so the lifespan can wait
    for it before serving. A failed write is logged and the loop continues:
    the call log is disposable, and a missed beat is what interrupted means.
    """

    def __init__(
        self,
        store: HeartbeatWriter,
        instance_id: str,
        *,
        interval: float = HEARTBEAT_INTERVAL.total_seconds(),
        clock: Callable[[], datetime] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self._store = store
        self._instance_id = instance_id
        self._interval = interval
        self._clock = clock if clock is not None else _utc_now
        self._sleep = sleep if sleep is not None else asyncio.sleep
        self._started_at: datetime | None = None
        self.started = asyncio.Event()

    async def run(self) -> None:
        """Beat once, then again each interval, until cancelled."""
        self._started_at = self._clock()
        try:
            await self._beat()
        finally:
            self.started.set()
        while True:
            await self._sleep(self._interval)
            await self._beat()

    async def _beat(self) -> None:
        started = self._started_at if self._started_at is not None else self._clock()
        self._started_at = started
        try:
            await self._store.abeat(
                self._instance_id, started_at=started, beat_at=self._clock()
            )
        except Exception:
            logger.exception("heartbeat for instance %s failed", self._instance_id)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
