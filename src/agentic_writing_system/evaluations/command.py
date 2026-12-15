"""Load the suite, or run a fixture and print the comparison.

A repeated writer config is another run of the same fixture version. The
saved selection is not changed.
"""

from __future__ import annotations

import asyncio

from agentic_writing_system.agents.binding import (
    ChatModelFactory,
    ModelBindings,
    openrouter_chat_model,
)
from agentic_writing_system.agents.narrative.agent import build_narrative_agent
from agentic_writing_system.call_log.instance import new_instance_id
from agentic_writing_system.evaluations.chat_workflow import ChatWorkflow
from agentic_writing_system.evaluations.models import RunFilters
from agentic_writing_system.evaluations.report import (
    attach_side_usage,
    format_comparison,
)
from agentic_writing_system.evaluations.runner import Runner
from agentic_writing_system.evaluations.suite import load_suite
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.checkpointer import open_checkpointer
from agentic_writing_system.stores.engine import create_app_engine, create_sqlite_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.sql_conversation_store import SqlConversationStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.sql_turn_store import SqlTurnStore
from agentic_writing_system.stores.users import (
    EVAL_USER_ID,
    LOCAL_USER_ID,
    SqlUserStore,
)
from agentic_writing_system.turns.buffer import TurnBuffers


async def load_fixtures(settings: Settings) -> str:
    """Put the suite files and return the versions that were stored."""
    await asyncio.to_thread(run_migrations, settings)
    engine = create_app_engine(settings)
    try:
        await SqlUserStore(engine).ensure_user(LOCAL_USER_ID)
        stored = await load_suite(SqlEvalStore(engine), LOCAL_USER_ID)
    finally:
        await engine.dispose()
    lines = [
        f"{fixture.fixture_id} version {fixture.version}  {fixture.title}"
        for fixture in stored
    ]
    return "\n".join(lines)


async def run_fixture(
    settings: Settings,
    *,
    fixture_id: str,
    version: int | None,
    config_ids: list[str],
    judge_config_ids: list[str],
    probe_config_ids: list[str],
    chat_model_factory: ChatModelFactory = openrouter_chat_model,
) -> str:
    """Run the fixture once per writer config and print those runs."""
    await asyncio.to_thread(run_migrations, settings)
    engine = create_app_engine(settings)
    secrets_engine = create_sqlite_engine(settings.secrets_db_path)
    call_log = SqlCallLogStore(settings.call_log_db_path)
    buffers = TurnBuffers(30.0)
    turns: SqlTurnStore | None = None
    try:
        await SqlUserStore(engine).ensure_user(LOCAL_USER_ID)
        await SqlUserStore(engine).ensure_user(EVAL_USER_ID)
        store = SqlEvalStore(engine)
        fixture = await store.get_fixture(LOCAL_USER_ID, fixture_id, version)
        if fixture is None:
            return f"No fixture {fixture_id}."
        instance_id = new_instance_id()
        bindings = ModelBindings(
            SqlConfigStore(engine),
            SqlSecretsStore(secrets_engine),
            call_log,
            instance_id,
            chat_model_factory=chat_model_factory,
        )
        stories = SqlStoryStore(engine)
        turns = SqlTurnStore(engine)
        chosen: list[str | None] = list(config_ids) if config_ids else [None]
        made: list[str] = []
        async with open_checkpointer(settings.checkpoints_db_path) as checkpointer:
            workflow = ChatWorkflow(
                story_store=stories,
                turns=turns,
                bindings=bindings,
                checkpointer=checkpointer,
                secrets=SqlSecretsStore(secrets_engine),
                buffers=buffers,
                instance_id=instance_id,
                user_id=LOCAL_USER_ID,
            )
            narrative = ChatWorkflow(
                story_store=stories,
                turns=turns,
                bindings=bindings,
                checkpointer=checkpointer,
                secrets=SqlSecretsStore(secrets_engine),
                buffers=buffers,
                instance_id=instance_id,
                user_id=LOCAL_USER_ID,
                node_id="narrative",
                workflow="narrative",
                build_agent=build_narrative_agent,
            )

            async def drop_thread(thread_id: str) -> None:
                await checkpointer.adelete_thread(thread_id)

            runner = Runner(
                store=store,
                stories=stories,
                conversations=SqlConversationStore(engine),
                call_log=call_log,
                bindings=bindings,
                send=workflow.send,
                send_narrative=narrative.send,
                turns=turns,
                secrets=SqlSecretsStore(secrets_engine),
                instance_id=instance_id,
                user_id=LOCAL_USER_ID,
                discard_thread=drop_thread,
            )
            for config_id in chosen:
                run = await runner.run(
                    fixture,
                    config_id=config_id,
                    judge_config_ids=judge_config_ids or None,
                    probe_config_ids=probe_config_ids or None,
                )
                made.append(run.eval_id)
        runs = await store.list_runs(
            LOCAL_USER_ID,
            RunFilters(
                fixture_id=fixture.fixture_id,
                fixture_version=fixture.version,
            ),
        )
        ran = [run for run in runs if run.eval_id in set(made)]
        comparison = await attach_side_usage(call_log, LOCAL_USER_ID, ran)
        return format_comparison(comparison)
    finally:
        await buffers.aclose()
        if turns is not None:
            turns.close()
        await call_log.aclose()
        await engine.dispose()
        await secrets_engine.dispose()
