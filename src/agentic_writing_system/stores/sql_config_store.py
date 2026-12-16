"""SQLite adapter for the config store.

One row per user in `config_documents` on the application database. A user
with no row reads as the seeded document. An operation that changes the
document reads it, changes it, and writes it in one transaction.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import insert, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from agentic_writing_system.model_configuration.configs import (
    ConfigDocument,
    ModelConfig,
    UnknownConfigError,
    delete_config,
    import_document,
    normalize,
    save_config,
    seeded_document,
    select_config,
)
from agentic_writing_system.model_configuration.resolution import (
    resolve,
    resolve_default,
)
from agentic_writing_system.stores.engine import read_only
from agentic_writing_system.stores.story_store import StoreBusyError
from agentic_writing_system.stores.tables import config_documents


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _busy(exc: OperationalError) -> bool:
    return "database is locked" in str(exc.orig).lower()


def _document_from_stored(raw: object) -> ConfigDocument:
    if not isinstance(raw, dict):
        msg = "config document is not a JSON object"
        raise TypeError(msg)
    return ConfigDocument.model_validate(raw)


@dataclass(frozen=True)
class _Loaded:
    document: ConfigDocument
    stored: bool


class SqlConfigStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._reads = read_only(engine)

    async def list(self, user_id: str) -> list[ModelConfig]:
        document = await self._read(user_id)
        return list(document.configs)

    async def get(self, user_id: str, config_id: str) -> ModelConfig:
        document = await self._read(user_id)
        for config in document.configs:
            if config.id == config_id:
                return config
        raise UnknownConfigError(config_id)

    async def save(self, user_id: str, config: ModelConfig) -> ModelConfig:
        updated = await self._mutate(
            user_id, lambda document: save_config(document, config)
        )
        for item in updated.configs:
            if item.id == config.id:
                return item
        msg = "saved config missing from the document"
        raise RuntimeError(msg)

    async def delete(self, user_id: str, config_id: str) -> None:
        await self._mutate(user_id, lambda document: delete_config(document, config_id))

    async def select(
        self, user_id: str, node_id: str, config_id: str
    ) -> ConfigDocument:
        return await self._mutate(
            user_id,
            lambda document: select_config(document, node_id, config_id),
        )

    async def resolve(self, user_id: str, node_id: str) -> ModelConfig:
        document = await self._read(user_id)
        return resolve(document, node_id)

    async def resolve_default(self, user_id: str, node_id: str) -> ModelConfig:
        """The registry role. A read does not write the document."""
        document = await self._read(user_id)
        return resolve_default(document, node_id)

    async def export(self, user_id: str) -> ConfigDocument:
        return await self._read(user_id)

    async def import_(self, user_id: str, document: ConfigDocument) -> ConfigDocument:
        # The previous document is read so this transaction holds the write
        # lock and knows whether the row exists. The imported document replaces
        # it; the two are not merged.
        return await self._mutate(user_id, lambda _current: import_document(document))

    async def _read(self, user_id: str) -> ConfigDocument:
        try:
            async with self._reads.connect() as conn:
                loaded = await self._load(conn, user_id)
                return loaded.document
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise

    async def _mutate(
        self,
        user_id: str,
        change: Callable[[ConfigDocument], ConfigDocument],
    ) -> ConfigDocument:
        try:
            async with self._engine.begin() as conn:
                loaded = await self._load(conn, user_id)
                updated = change(loaded.document)
                await self._write(conn, user_id, updated, stored=loaded.stored)
                return updated
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise

    async def _load(self, conn: AsyncConnection, user_id: str) -> _Loaded:
        result = await conn.execute(
            select(config_documents.c.document).where(
                config_documents.c.user_id == user_id
            )
        )
        row = result.mappings().one_or_none()
        if row is None:
            return _Loaded(document=seeded_document(), stored=False)
        # Normalize on the way out, so a row written before a role existed
        # still reads with the four roles. A read does not write that back.
        return _Loaded(
            document=normalize(_document_from_stored(row["document"])),
            stored=True,
        )

    async def _write(
        self,
        conn: AsyncConnection,
        user_id: str,
        document: ConfigDocument,
        *,
        stored: bool,
    ) -> None:
        payload = document.model_dump(mode="json")
        now = _utc_now()
        if stored:
            await conn.execute(
                update(config_documents)
                .where(config_documents.c.user_id == user_id)
                .values(document=payload, updated_at=now)
            )
            return
        await conn.execute(
            insert(config_documents).values(
                user_id=user_id,
                document=payload,
                updated_at=now,
            )
        )
