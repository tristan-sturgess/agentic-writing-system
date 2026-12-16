"""An unnamed evaluation uses the registry role, not the saved selection."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.evaluations.models import FixtureDraft, ProbeQuestion
from agentic_writing_system.evaluations.runner import Runner
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.engine import create_readonly_sqlite_engine
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.sql_conversation_store import SqlConversationStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore


class _Recording:
    def __init__(self, store: SqlConfigStore) -> None:
        self.store = store
        self.calls: list[tuple[str, ...]] = []

    async def resolve(self, user_id: str, node_id: str) -> SimpleNamespace:
        self.calls.append(("resolve", node_id))
        config = await self.store.resolve(user_id, node_id)
        return SimpleNamespace(config=config)

    async def resolve_default(self, user_id: str, node_id: str) -> SimpleNamespace:
        config = await self.store.resolve_default(user_id, node_id)
        self.calls.append(("default", node_id, config.id))
        return SimpleNamespace(config=config)

    async def resolve_config(
        self, user_id: str, node_id: str, config_id: str
    ) -> SimpleNamespace:
        config = await self.store.get(user_id, config_id)
        self.calls.append(("named", node_id, config_id))
        return SimpleNamespace(config=config)


def _runner(
    engine: AsyncEngine,
    settings: Settings,
    user_id: str,
    bindings: _Recording,
    call_log: SqlCallLogStore,
) -> Runner:
    async def send(**kwargs: object) -> object:
        del kwargs
        msg = "the launch resolves before any message is sent"
        raise AssertionError(msg)

    return Runner(
        store=SqlEvalStore(engine),
        stories=SqlStoryStore(engine),
        conversations=SqlConversationStore(engine),
        call_log=call_log,
        bindings=bindings,  # type: ignore[arg-type]
        send=send,  # type: ignore[arg-type]
        instance_id="instance",
        user_id=user_id,
    )


@pytest.mark.asyncio
async def test_an_unnamed_launch_uses_the_registry_role_and_leaves_the_selection(
    engine: AsyncEngine,
    user_id: str,
    settings: Settings,
    config_store: SqlConfigStore,
) -> None:
    await config_store.save(
        user_id,
        ModelConfig(id="drafting", name="Drafting", model="custom/draft"),
    )
    writing = await config_store.get(user_id, "writing")
    await config_store.save(
        user_id, writing.model_copy(update={"model": "custom/edited-writing"})
    )
    await config_store.select(user_id, "chat", "drafting")
    await config_store.select(user_id, "judge", "writing")
    await config_store.select(user_id, "probe", "writing")
    await config_store.select(user_id, "scene_draft", "orchestration")
    await config_store.select(user_id, "scene_outline", "drafting")
    await config_store.select(user_id, "scene_critique", "writing")
    await config_store.select(user_id, "scene_rewrite", "orchestration")

    evals = SqlEvalStore(engine)
    chat = await evals.put_fixture(
        user_id,
        "named-cast",
        FixtureDraft(
            title="Named cast",
            workflow="chat",
            judge_targets=["bible"],
            messages=["Create Mara."],
            probes=[ProbeQuestion(name="place", question="Is there a place?")],
        ),
    )
    scene = await evals.put_fixture(
        user_id,
        "one-scene",
        FixtureDraft(title="One scene", workflow="scene", messages=[]),
    )
    bindings = _Recording(config_store)
    call_log = SqlCallLogStore(settings.call_log_db_path)
    try:
        runner = _runner(engine, settings, user_id, bindings, call_log)
        unnamed = await runner.begin(chat)
        assert unnamed.config_id == "orchestration"
        assert ("resolve", "chat") not in bindings.calls
        assert ("default", "chat", "orchestration") in bindings.calls
        assert ("default", "judge", "judgment") in bindings.calls
        assert ("default", "probe", "structure") in bindings.calls

        named = await runner.begin(chat, config_id="drafting")
        assert named.config_id == "drafting"
        assert named.model == "custom/draft"
        assert ("named", "chat", "drafting") in bindings.calls

        bindings.calls.clear()
        scene_run = await runner.begin(scene)
        assert scene_run.config_id == "writing"
        assert scene_run.model == "custom/edited-writing"
        assert ("default", "scene_draft", "writing") in bindings.calls
        assert ("default", "scene_outline", "structure") in bindings.calls
        assert ("default", "scene_critique", "judgment") in bindings.calls
        assert ("default", "scene_rewrite", "judgment") in bindings.calls
        assert not any(call[0] == "resolve" for call in bindings.calls)

        bindings.calls.clear()
        chosen = await runner.begin(
            scene,
            outline_config_id="drafting",
            critique_config_id="writing",
            rewrite_config_id="orchestration",
        )
        assert chosen.config_id == "writing"
        assert ("named", "scene_outline", "drafting") in bindings.calls
        assert ("named", "scene_critique", "writing") in bindings.calls
        assert ("named", "scene_rewrite", "orchestration") in bindings.calls
        assert ("default", "scene_draft", "writing") in bindings.calls
    finally:
        await call_log.aclose()

    document = await config_store.export(user_id)
    assert document.selections["chat"] == "drafting"
    assert document.selections["judge"] == "writing"
    assert document.selections["probe"] == "writing"
    assert document.selections["scene_draft"] == "orchestration"
    assert document.selections["scene_outline"] == "drafting"
    assert document.selections["scene_critique"] == "writing"
    assert document.selections["scene_rewrite"] == "orchestration"

    readonly = create_readonly_sqlite_engine(settings.app_db_path)
    try:
        reader = SqlConfigStore(readonly)
        role = await reader.resolve_default(user_id, "scene_draft")
        assert role.id == "writing"
        assert role.model == "custom/edited-writing"
        assert (await reader.resolve(user_id, "chat")).id == "drafting"
    finally:
        await readonly.dispose()
