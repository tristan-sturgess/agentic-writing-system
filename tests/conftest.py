"""Shared fixtures: each test gets its own data directory and migrated database."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.engine import create_app_engine, create_sqlite_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.users import (
    EVAL_USER_ID,
    LOCAL_USER_ID,
    SqlUserStore,
)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # No frontend is built there. A test that needs a build makes its own.
    return Settings(
        data_dir=tmp_path / "data",
        frontend_dir=tmp_path / "frontend" / "dist",
        install="local",
    )


@pytest.fixture
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    await asyncio.to_thread(run_migrations, settings)
    eng = create_app_engine(settings)
    try:
        yield eng
    finally:
        await eng.dispose()


@pytest.fixture
async def user_id(engine: AsyncEngine) -> str:
    store = SqlUserStore(engine)
    await store.ensure_user(LOCAL_USER_ID)
    await store.ensure_user(EVAL_USER_ID)
    return LOCAL_USER_ID


@pytest.fixture
async def story_store(engine: AsyncEngine) -> SqlStoryStore:
    return SqlStoryStore(engine)


@pytest.fixture
async def config_store(engine: AsyncEngine) -> SqlConfigStore:
    return SqlConfigStore(engine)


@pytest.fixture
async def secrets_engine(
    settings: Settings, engine: AsyncEngine
) -> AsyncIterator[AsyncEngine]:
    """The secrets database. Depends on `engine` so migrations have run."""
    del engine
    eng = create_sqlite_engine(settings.secrets_db_path)
    try:
        yield eng
    finally:
        await eng.dispose()


@pytest.fixture
async def secrets_store(secrets_engine: AsyncEngine) -> SqlSecretsStore:
    return SqlSecretsStore(secrets_engine)


@pytest.fixture
def call_log_store(settings: Settings, engine: AsyncEngine) -> SqlCallLogStore:
    """The call log. Depends on `engine` so migrations have run."""
    del engine
    return SqlCallLogStore(settings.call_log_db_path)
