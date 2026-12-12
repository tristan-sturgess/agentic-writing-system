"""The one deletion routine, and the local retention pass.

Call records are removed only through `delete_uncited`. It keeps the cited
ids, a tool record whose parent is cited, and a running record of a live
instance. The clear-log endpoint calls it for the acting user. The hosted
90-day rule will call it with no user and an age; that rule is not built.

The local install's retention pass deletes heartbeat rows only, those older
than a day: the local log has no age cap, so the pass removes no call record.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Collection
from datetime import UTC, datetime, timedelta
from typing import Protocol

logger = logging.getLogger(__name__)

# A heartbeat older than this is disposable. The process rewrites its own
# row about every 30 seconds, so a fresh beat is never in this window.
HEARTBEAT_MAX_AGE = timedelta(days=1)
_DAY_SECONDS = HEARTBEAT_MAX_AGE.total_seconds()


def cited_call_ids() -> frozenset[str]:
    """Model-call ids an evaluation run cites.

    The evaluation store will supply this set. Until that store exists,
    nothing is cited, and every caller still passes the set in.
    """
    return frozenset()


class _CallDeleter(Protocol):
    async def adelete(
        self,
        user_id: str | None,
        excluding: Collection[str],
        live_instance_ids: Collection[str],
        older_than: datetime | None = None,
    ) -> int:
        """Remove call records. Returns how many were removed."""
        ...


class _HeartbeatDeleter(Protocol):
    async def adelete_heartbeats(self, *, older_than: datetime) -> int:
        """Remove heartbeat rows whose beat is strictly older than `older_than`."""
        ...


async def delete_uncited(
    store: _CallDeleter,
    *,
    cited: Collection[str],
    user_id: str | None,
    live_instance_ids: Collection[str],
    older_than: datetime | None = None,
) -> int:
    """Remove call records the persistence doc's routine removes.

    `cited` is required. The routine has no way to run without the set of
    model-call ids an evaluation run cites. `user_id` none means every user.
    `older_than` limits the delete to records that started before that time.
    """
    return await store.adelete(
        user_id,
        excluding=cited,
        live_instance_ids=live_instance_ids,
        older_than=older_than,
    )


async def delete_old_heartbeats(
    store: _HeartbeatDeleter,
    *,
    now: datetime | None = None,
) -> int:
    """Delete heartbeat rows older than a day, measured from `now`."""
    current = _aware(now) if now is not None else datetime.now(UTC)
    return await store.adelete_heartbeats(older_than=current - HEARTBEAT_MAX_AGE)


class Retention:
    """Runs the local retention pass at start, then once each interval.

    A failed pass is logged and the loop continues. Cancelling the task
    stops it. The pass deletes heartbeat rows by age, so this process's
    fresh heartbeat, rewritten every beat, is kept.
    """

    def __init__(
        self,
        store: _HeartbeatDeleter,
        *,
        interval: float = _DAY_SECONDS,
        clock: Callable[[], datetime] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self._store = store
        self._interval = interval
        self._clock = clock if clock is not None else _utc_now
        self._sleep = sleep if sleep is not None else asyncio.sleep
        self.started = asyncio.Event()

    async def run(self) -> None:
        """Pass once, then again each interval, until cancelled."""
        try:
            await self._pass()
        finally:
            self.started.set()
        while True:
            await self._sleep(self._interval)
            await self._pass()

    async def _pass(self) -> None:
        try:
            await delete_old_heartbeats(self._store, now=self._clock())
        except Exception:
            logger.exception("retention pass failed")


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
