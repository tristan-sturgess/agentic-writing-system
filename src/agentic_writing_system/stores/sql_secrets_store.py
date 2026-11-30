"""SQLite adapter for the secrets store.

The key is a row in `data/secrets.sqlite`, in plain text. The file is separate
from the application database so a copied `app.sqlite` does not contain it.
Database errors are re-raised without the statement, so the key cannot ride
out in a traceback.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import NoReturn

from sqlalchemy import (
    Column,
    DateTime,
    MetaData,
    Table,
    Text,
    delete,
    insert,
    select,
    update,
)
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.stores.engine import read_only
from agentic_writing_system.stores.secrets_store import SecretsStoreError
from agentic_writing_system.stores.story_store import StoreBusyError

# Its own metadata: this table lives in secrets.sqlite, not app.sqlite.
metadata = MetaData()

api_keys = Table(
    "api_keys",
    metadata,
    Column("user_id", Text, primary_key=True),
    Column("key", Text, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _busy(exc: OperationalError) -> bool:
    return "database is locked" in str(exc.orig).lower()


def _raise_clean(exc: SQLAlchemyError) -> NoReturn:
    # `from None` drops the driver's message. It can include bound parameters,
    # and the bound parameter of a write is the key.
    if isinstance(exc, OperationalError) and _busy(exc):
        raise StoreBusyError from None
    raise SecretsStoreError("The secrets store failed.") from None


class SqlSecretsStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._reads = read_only(engine)

    async def set(self, user_id: str, key: str) -> None:
        now = _utc_now()
        try:
            async with self._engine.begin() as conn:
                existing = await conn.execute(
                    select(api_keys.c.user_id).where(api_keys.c.user_id == user_id)
                )
                values = {"user_id": user_id, "key": key, "updated_at": now}
                if existing.first() is None:
                    await conn.execute(insert(api_keys).values(values))
                    return
                await conn.execute(
                    update(api_keys)
                    .where(api_keys.c.user_id == user_id)
                    .values({"key": key, "updated_at": now})
                )
        except SQLAlchemyError as exc:
            _raise_clean(exc)

    async def get(self, user_id: str) -> str | None:
        try:
            async with self._reads.connect() as conn:
                result = await conn.execute(
                    select(api_keys.c["key"]).where(api_keys.c.user_id == user_id)
                )
                row = result.mappings().one_or_none()
        except SQLAlchemyError as exc:
            _raise_clean(exc)
        if row is None:
            return None
        stored = row["key"]
        if not isinstance(stored, str):
            raise SecretsStoreError("The secrets store failed.")
        return stored

    async def delete(self, user_id: str) -> None:
        try:
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(api_keys).where(api_keys.c.user_id == user_id)
                )
        except SQLAlchemyError as exc:
            _raise_clean(exc)
