"""SQLite adapter for the turn store.

Rows live in ``turns`` on the application database. Deleting the conversation
deletes its turns. The checkpointer's thread is a different file and is not
touched here.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import and_, desc, false, insert, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.stores.conversation_store import ConversationNotFoundError
from agentic_writing_system.stores.engine import create_sync_sqlite_engine, read_only
from agentic_writing_system.stores.story_store import StoreBusyError
from agentic_writing_system.stores.tables import conversations, turns
from agentic_writing_system.stores.turn_store import (
    EndedBy,
    FinishedStatus,
    Turn,
    TurnAlreadyRunningError,
    TurnStatus,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _busy(exc: OperationalError) -> bool:
    return "database is locked" in str(exc.orig).lower()


def _status(value: object) -> TurnStatus:
    if value == "running":
        return "running"
    if value == "success":
        return "success"
    if value == "error":
        return "error"
    if value == "cancelled":
        return "cancelled"
    msg = f"turn status {value!r} is not one this store writes"
    raise RuntimeError(msg)


def _ended_by(value: object) -> EndedBy | None:
    if value is None:
        return None
    if value == "stop":
        return "stop"
    if value == "recursion_limit":
        return "recursion_limit"
    msg = f"ended_by {value!r} is not one this store writes"
    raise RuntimeError(msg)


def _started(value: object) -> datetime:
    if not isinstance(value, datetime):
        msg = "a turn row has no started_at"
        raise RuntimeError(msg)
    started = _as_utc(value)
    if started is None:
        msg = "a turn row has no started_at"
        raise RuntimeError(msg)
    return started


def _blocks(live_instance_ids: Collection[str] | None) -> Any:
    """The predicate for a running turn that still blocks its conversation.

    None does not filter by instance: every running turn blocks. An empty
    collection matches nothing, so a running turn of a dead instance does not.
    """
    if live_instance_ids is None:
        return turns.c.status == "running"
    if not live_instance_ids:
        return false()
    return and_(
        turns.c.status == "running",
        turns.c.instance_id.in_(list(live_instance_ids)),
    )


def _turn(row: Any) -> Turn:
    conversation_id = row["conversation_id"]
    workflow = row["workflow"]
    unit_id = row["unit_id"]
    return Turn(
        turn_id=row["turn_id"],
        conversation_id=conversation_id if isinstance(conversation_id, str) else "",
        story_id=row["story_id"],
        user_id=row["user_id"],
        run_id=row["run_id"],
        workflow_run_id=row["workflow_run_id"],
        instance_id=row["instance_id"],
        status=_status(row["status"]),
        stop_requested_at=_as_utc(row["stop_requested_at"]),
        ended_by=_ended_by(row["ended_by"]),
        started_at=_started(row["started_at"]),
        finished_at=_as_utc(row["finished_at"]),
        error=row["error"] if isinstance(row["error"], str) else None,
        workflow=workflow if isinstance(workflow, str) and workflow else "chat",
        unit_id=unit_id if isinstance(unit_id, str) else "",
    )


class SqlTurnStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._reads = read_only(engine)
        # The async engine's sync facade still speaks aiosqlite, so a hook
        # running off the event loop cannot use it. This is a real sqlite3
        # engine on the same file.
        database = engine.url.database
        if not isinstance(database, str):
            msg = "the turn store's engine has no database path"
            raise RuntimeError(msg)
        self._sync_engine = create_sync_sqlite_engine(Path(database), pooled=False)
        self._sync_reads = read_only(self._sync_engine)

    def close(self) -> None:
        """Dispose the sync engine. The async engine belongs to the caller."""
        self._sync_engine.dispose()

    async def start_turn(
        self,
        *,
        user_id: str,
        conversation_id: str,
        story_id: str,
        run_id: str,
        workflow_run_id: str,
        instance_id: str,
        live_instance_ids: Collection[str] | None = None,
        workflow: str = "chat",
    ) -> Turn:
        turn_id = uuid.uuid4().hex
        now = _utc_now()
        try:
            async with self._engine.begin() as conn:
                owned = await conn.execute(
                    select(conversations.c.story_id)
                    .where(
                        conversations.c.conversation_id == conversation_id,
                        conversations.c.user_id == user_id,
                    )
                    .with_for_update()
                )
                row = owned.first()
                if row is None or row.story_id != story_id:
                    raise ConversationNotFoundError(conversation_id)
                running = await conn.execute(
                    select(turns.c.turn_id)
                    .where(
                        turns.c.conversation_id == conversation_id,
                        turns.c.user_id == user_id,
                        _blocks(live_instance_ids),
                    )
                    .order_by(desc(turns.c.started_at), desc(turns.c.turn_id))
                    .limit(1)
                )
                running_id = running.scalar_one_or_none()
                if running_id is not None:
                    raise TurnAlreadyRunningError(str(running_id))
                await conn.execute(
                    insert(turns).values(
                        turn_id=turn_id,
                        conversation_id=conversation_id,
                        story_id=story_id,
                        user_id=user_id,
                        run_id=run_id,
                        workflow_run_id=workflow_run_id,
                        instance_id=instance_id,
                        workflow=workflow,
                        unit_id="",
                        status="running",
                        stop_requested_at=None,
                        ended_by=None,
                        started_at=now,
                        finished_at=None,
                        error=None,
                    )
                )
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise
        except IntegrityError as exc:
            raise ConversationNotFoundError(conversation_id) from exc
        return Turn(
            turn_id=turn_id,
            conversation_id=conversation_id,
            story_id=story_id,
            user_id=user_id,
            run_id=run_id,
            workflow_run_id=workflow_run_id,
            instance_id=instance_id,
            status="running",
            stop_requested_at=None,
            ended_by=None,
            started_at=now,
            finished_at=None,
            error=None,
            workflow=workflow,
            unit_id="",
        )

    async def start_scene_turn(
        self,
        *,
        user_id: str,
        story_id: str,
        unit_id: str,
        run_id: str,
        workflow_run_id: str,
        instance_id: str,
        live_instance_ids: Collection[str] | None = None,
    ) -> Turn:
        turn_id = uuid.uuid4().hex
        now = _utc_now()
        try:
            async with self._engine.begin() as conn:
                running = await conn.execute(
                    select(turns.c.turn_id)
                    .where(
                        turns.c.user_id == user_id,
                        turns.c.story_id == story_id,
                        turns.c.workflow == "scene",
                        _blocks(live_instance_ids),
                    )
                    .order_by(desc(turns.c.started_at), desc(turns.c.turn_id))
                    .limit(1)
                )
                running_id = running.scalar_one_or_none()
                if running_id is not None:
                    raise TurnAlreadyRunningError(str(running_id))
                await conn.execute(
                    insert(turns).values(
                        turn_id=turn_id,
                        conversation_id=None,
                        story_id=story_id,
                        user_id=user_id,
                        run_id=run_id,
                        workflow_run_id=workflow_run_id,
                        instance_id=instance_id,
                        workflow="scene",
                        unit_id=unit_id,
                        status="running",
                        stop_requested_at=None,
                        ended_by=None,
                        started_at=now,
                        finished_at=None,
                        error=None,
                    )
                )
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise
        return Turn(
            turn_id=turn_id,
            conversation_id="",
            story_id=story_id,
            user_id=user_id,
            run_id=run_id,
            workflow_run_id=workflow_run_id,
            instance_id=instance_id,
            status="running",
            stop_requested_at=None,
            ended_by=None,
            started_at=now,
            finished_at=None,
            error=None,
            workflow="scene",
            unit_id=unit_id,
        )

    async def request_stop_for_instance(self, instance_id: str) -> int:
        now = _utc_now()
        try:
            async with self._engine.begin() as conn:
                result = await conn.execute(
                    update(turns)
                    .where(
                        turns.c.instance_id == instance_id,
                        turns.c.status == "running",
                        turns.c.stop_requested_at.is_(None),
                    )
                    .values(stop_requested_at=now)
                )
                return int(result.rowcount or 0)
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise

    async def request_stop(self, user_id: str, turn_id: str) -> Turn | None:
        try:
            async with self._engine.begin() as conn:
                current = await self._locked(conn, user_id, turn_id)
                if current is None:
                    return None
                if current.status != "running" or current.stop_requested_at is not None:
                    return current
                now = _utc_now()
                await conn.execute(
                    update(turns)
                    .where(turns.c.turn_id == turn_id, turns.c.user_id == user_id)
                    .values(stop_requested_at=now)
                )
                return replace(current, stop_requested_at=now)
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise

    async def finish_turn(
        self,
        user_id: str,
        turn_id: str,
        *,
        status: FinishedStatus,
        ended_by: EndedBy | None = None,
        error: str | None = None,
    ) -> Turn | None:
        if status == "cancelled" and ended_by is None:
            msg = "a cancelled turn names how it ended"
            raise ValueError(msg)
        if status != "cancelled":
            ended_by = None
        if status != "error":
            error = None
        try:
            async with self._engine.begin() as conn:
                current = await self._locked(conn, user_id, turn_id)
                if current is None:
                    return None
                if current.status != "running":
                    return current
                finished_at = _utc_now()
                await conn.execute(
                    update(turns)
                    .where(turns.c.turn_id == turn_id, turns.c.user_id == user_id)
                    .values(
                        status=status,
                        ended_by=ended_by,
                        finished_at=finished_at,
                        error=error,
                    )
                )
                return replace(
                    current,
                    status=status,
                    ended_by=ended_by,
                    finished_at=finished_at,
                    error=error,
                )
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise

    async def get_turn(self, user_id: str, turn_id: str) -> Turn | None:
        return await self._one(self._by_id(user_id, turn_id))

    def get_turn_sync(self, user_id: str, turn_id: str) -> Turn | None:
        try:
            with self._sync_reads.connect() as conn:
                result = conn.execute(self._by_id(user_id, turn_id))
                row = result.mappings().one_or_none()
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise
        if row is None:
            return None
        return _turn(row)

    async def list_turns(self, user_id: str, conversation_id: str) -> list[Turn]:
        statement = (
            select(turns)
            .where(
                turns.c.user_id == user_id,
                turns.c.conversation_id == conversation_id,
            )
            .order_by(turns.c.started_at, turns.c.turn_id)
        )
        try:
            async with self._reads.connect() as conn:
                result = await conn.execute(statement)
                rows = result.mappings().all()
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise
        return [_turn(row) for row in rows]

    async def list_story_turns(
        self, user_id: str, story_id: str, *, workflow: str | None = None
    ) -> list[Turn]:
        statement = select(turns).where(
            turns.c.user_id == user_id,
            turns.c.story_id == story_id,
        )
        if workflow is not None:
            statement = statement.where(turns.c.workflow == workflow)
        statement = statement.order_by(desc(turns.c.started_at), desc(turns.c.turn_id))
        try:
            async with self._reads.connect() as conn:
                result = await conn.execute(statement)
                rows = result.mappings().all()
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise
        return [_turn(row) for row in rows]

    def _by_id(self, user_id: str, turn_id: str) -> Any:
        return select(turns).where(
            turns.c.turn_id == turn_id,
            turns.c.user_id == user_id,
        )

    async def _locked(self, conn: Any, user_id: str, turn_id: str) -> Turn | None:
        result = await conn.execute(self._by_id(user_id, turn_id).with_for_update())
        row = result.mappings().one_or_none()
        if row is None:
            return None
        return _turn(row)

    async def _one(self, statement: Any) -> Turn | None:
        try:
            async with self._reads.connect() as conn:
                result = await conn.execute(statement)
                row = result.mappings().one_or_none()
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise
        if row is None:
            return None
        return _turn(row)
