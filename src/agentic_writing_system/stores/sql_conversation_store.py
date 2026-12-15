"""SQLite adapter for the conversation store.

Rows live in ``conversations`` on the application database. The story is a
foreign key, so deleting the story deletes its conversations. The checkpointer's
thread is a different file and is not touched here.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import and_, delete, desc, false, func, insert, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.stores.conversation_store import (
    Conversation,
    ConversationBusyError,
    ConversationSummary,
    ConversationTurnStatus,
)
from agentic_writing_system.stores.engine import read_only
from agentic_writing_system.stores.story_store import StoreBusyError, StoryNotFoundError
from agentic_writing_system.stores.tables import conversations, stories, turns


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _busy(exc: OperationalError) -> bool:
    return "database is locked" in str(exc.orig).lower()


def _workflow_name(workflow: str) -> str:
    if workflow not in {"chat", "narrative"}:
        msg = "workflow must be chat or narrative"
        raise ValueError(msg)
    return workflow


def _blocks(live_instance_ids: Collection[str] | None) -> Any:
    """Which running turns refuse a delete. None means every running turn."""
    if live_instance_ids is None:
        return turns.c.status == "running"
    if not live_instance_ids:
        return false()
    return and_(
        turns.c.status == "running",
        turns.c.instance_id.in_(list(live_instance_ids)),
    )


def _summary(row: Any) -> ConversationSummary:
    status = row["latest_turn_status"]
    turn_status: ConversationTurnStatus | None = None
    if status in ("running", "success", "error", "cancelled"):
        turn_status = cast(ConversationTurnStatus, status)
    turn_id = row["latest_turn_id"]
    instance_id = row["latest_turn_instance_id"]
    return ConversationSummary(
        conversation_id=row["conversation_id"],
        user_id=row["user_id"],
        story_id=row["story_id"],
        created_at=_as_utc(row["created_at"]),
        workflow=row["workflow"],
        turn_id=turn_id if isinstance(turn_id, str) else None,
        turn_status=turn_status,
        turn_instance_id=instance_id if isinstance(instance_id, str) else None,
    )


def _conversation(row: Any) -> Conversation:
    return Conversation(
        conversation_id=row["conversation_id"],
        user_id=row["user_id"],
        story_id=row["story_id"],
        created_at=_as_utc(row["created_at"]),
        workflow=row["workflow"],
    )


class SqlConversationStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._reads = read_only(engine)

    async def create(
        self, user_id: str, story_id: str, *, workflow: str = "chat"
    ) -> Conversation:
        workflow = _workflow_name(workflow)
        conversation_id = uuid.uuid4().hex
        now = _utc_now()
        try:
            async with self._engine.begin() as conn:
                owned = await conn.execute(
                    select(stories.c.story_id).where(
                        stories.c.story_id == story_id,
                        stories.c.owner_id == user_id,
                    )
                )
                if owned.first() is None:
                    raise StoryNotFoundError(story_id)
                await conn.execute(
                    insert(conversations).values(
                        conversation_id=conversation_id,
                        user_id=user_id,
                        story_id=story_id,
                        created_at=now,
                        workflow=workflow,
                    )
                )
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise
        except IntegrityError as exc:
            # The story row disappeared between the check and the insert.
            raise StoryNotFoundError(story_id) from exc
        return Conversation(
            conversation_id=conversation_id,
            user_id=user_id,
            story_id=story_id,
            created_at=now,
            workflow=workflow,
        )

    async def get(self, user_id: str, conversation_id: str) -> Conversation | None:
        return await self._one(
            select(conversations).where(
                conversations.c.conversation_id == conversation_id,
                conversations.c.user_id == user_id,
            )
        )

    async def latest(
        self, user_id: str, story_id: str, *, workflow: str | None = None
    ) -> Conversation | None:
        statement = select(conversations).where(
            conversations.c.user_id == user_id,
            conversations.c.story_id == story_id,
        )
        if workflow is not None:
            statement = statement.where(
                conversations.c.workflow == _workflow_name(workflow)
            )
        return await self._one(
            statement.order_by(
                desc(conversations.c.created_at),
                desc(conversations.c.conversation_id),
            ).limit(1)
        )

    async def list_for_story(
        self, user_id: str, story_id: str, *, workflow: str | None = None
    ) -> list[ConversationSummary]:
        ranked = (
            select(
                turns.c.conversation_id.label("turn_conversation_id"),
                turns.c.turn_id.label("latest_turn_id"),
                turns.c.status.label("latest_turn_status"),
                turns.c.instance_id.label("latest_turn_instance_id"),
                func.row_number()
                .over(
                    partition_by=turns.c.conversation_id,
                    order_by=[desc(turns.c.started_at), desc(turns.c.turn_id)],
                )
                .label("rn"),
            )
            .where(turns.c.user_id == user_id)
            .subquery()
        )
        statement = (
            select(
                conversations,
                ranked.c.latest_turn_id,
                ranked.c.latest_turn_status,
                ranked.c.latest_turn_instance_id,
            )
            .outerjoin(
                ranked,
                and_(
                    ranked.c.turn_conversation_id == conversations.c.conversation_id,
                    ranked.c.rn == 1,
                ),
            )
            .where(
                conversations.c.user_id == user_id,
                conversations.c.story_id == story_id,
            )
        )
        if workflow is not None:
            statement = statement.where(
                conversations.c.workflow == _workflow_name(workflow)
            )
        statement = statement.order_by(
            desc(conversations.c.created_at),
            desc(conversations.c.conversation_id),
        )
        try:
            async with self._reads.connect() as conn:
                result = await conn.execute(statement)
                rows = result.mappings().all()
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise
        return [_summary(row) for row in rows]

    async def delete(
        self,
        user_id: str,
        conversation_id: str,
        *,
        live_instance_ids: Collection[str] | None = None,
    ) -> bool:
        try:
            async with self._engine.begin() as conn:
                owned = await conn.execute(
                    select(conversations.c.conversation_id)
                    .where(
                        conversations.c.conversation_id == conversation_id,
                        conversations.c.user_id == user_id,
                    )
                    .with_for_update()
                )
                if owned.first() is None:
                    return False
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
                turn_id = running.scalar_one_or_none()
                if turn_id is not None:
                    raise ConversationBusyError(str(turn_id))
                await conn.execute(
                    delete(conversations).where(
                        conversations.c.conversation_id == conversation_id,
                        conversations.c.user_id == user_id,
                    )
                )
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise
        return True

    async def _one(self, statement: Any) -> Conversation | None:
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
        return _conversation(row)
