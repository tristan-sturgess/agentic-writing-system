"""The config document persists per user, and concurrent saves both land."""

from __future__ import annotations

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.model_configuration.configs import ROLE_IDS, ModelConfig
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.engine import create_sqlite_engine
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.tables import config_documents
from agentic_writing_system.stores.users import SqlUserStore


async def test_a_user_with_no_row_reads_the_seeds_and_a_save_persists(
    settings: Settings, engine: AsyncEngine, user_id: str
) -> None:
    store = SqlConfigStore(engine)
    assert [config.id for config in await store.list(user_id)] == list(ROLE_IDS)
    async with engine.connect() as conn:
        found = await conn.execute(select(config_documents.c.user_id))
        assert found.first() is None

    saved = ModelConfig(id="drafting", name="Drafting", model="m/d", temperature=0.5)
    await store.save(user_id, saved)

    other = create_sqlite_engine(settings.app_db_path)
    try:
        again = await SqlConfigStore(other).get(user_id, "drafting")
    finally:
        await other.dispose()
    assert again == saved


async def test_one_users_document_is_not_anothers(
    engine: AsyncEngine, config_store: SqlConfigStore, user_id: str
) -> None:
    await SqlUserStore(engine).ensure_user("other")
    mine = ModelConfig(id="mine", name="Mine", model="m/mine")
    theirs = ModelConfig(id="theirs", name="Theirs", model="m/theirs")
    await config_store.save(user_id, mine)
    await config_store.save("other", theirs)

    mine_ids = {config.id for config in await config_store.list(user_id)}
    their_ids = {config.id for config in await config_store.list("other")}
    assert "mine" in mine_ids and "theirs" not in mine_ids
    assert "theirs" in their_ids and "mine" not in their_ids


async def test_concurrent_saves_of_two_configs_both_land(
    config_store: SqlConfigStore, user_id: str
) -> None:
    one = ModelConfig(id="one", name="One", model="m/1", system_prompt_prefix="one")
    two = ModelConfig(id="two", name="Two", model="m/2", system_prompt_prefix="two")
    await asyncio.gather(
        config_store.save(user_id, one),
        config_store.save(user_id, two),
    )
    by_id = {config.id: config for config in await config_store.list(user_id)}
    assert by_id["one"] == one
    assert by_id["two"] == two
