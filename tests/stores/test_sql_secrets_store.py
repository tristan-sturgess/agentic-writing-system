"""The API key is stored in secrets.sqlite and nowhere in app.sqlite."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore


def _bytes_of(path: Path) -> bytes:
    """The database file and its WAL siblings. A commit may still sit in the WAL."""
    data = b""
    for candidate in sorted(path.parent.glob(path.name + "*")):
        data += candidate.read_bytes()
    return data


async def test_set_get_and_delete(secrets_store: SqlSecretsStore, user_id: str) -> None:
    assert await secrets_store.get(user_id) is None
    await secrets_store.set(user_id, "first")
    assert await secrets_store.get(user_id) == "first"
    await secrets_store.set(user_id, "second")
    assert await secrets_store.get(user_id) == "second"
    await secrets_store.delete(user_id)
    assert await secrets_store.get(user_id) is None
    await secrets_store.delete(user_id)
    assert await secrets_store.get(user_id) is None


async def test_the_key_is_in_secrets_sqlite_and_not_in_app_sqlite(
    settings: Settings,
    secrets_engine: AsyncEngine,
    user_id: str,
) -> None:
    secret = "sk-or-not-in-app-db-7c1e"
    await SqlSecretsStore(secrets_engine).set(user_id, secret)
    assert secret.encode() not in _bytes_of(settings.app_db_path)
    assert secret.encode() in _bytes_of(settings.secrets_db_path)
