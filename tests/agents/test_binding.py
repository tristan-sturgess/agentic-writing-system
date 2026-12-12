"""Resolution, the chat model built from a config, and what a binding reveals."""

from __future__ import annotations

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openrouter import ChatOpenRouter
from openrouter.components.chatrequest import ChatRequestReasoning

from agentic_writing_system.agents.binding import (
    MissingApiKeyError,
    ModelBindings,
    openrouter_chat_model,
)
from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.model_configuration.configs import (
    ModelConfig,
    ReasoningEffort,
)
from agentic_writing_system.stores.config_store import ConfigStore
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from tests.agents.fakes import ScriptedChatModel

_SECRET = "sk-or-v1-do-not-leak-this-key"
_EFFORTS: tuple[ReasoningEffort, ...] = (
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
)


def _config(**updates: object) -> ModelConfig:
    fields: dict[str, object] = {
        "id": "drafting",
        "name": "Drafting",
        "model": "custom/draft",
    }
    fields.update(updates)
    return ModelConfig.model_validate(fields)


def test_openrouter_chat_model_sets_only_the_fields_the_config_has() -> None:
    bare = openrouter_chat_model(_config(), _SECRET)
    assert isinstance(bare, ChatOpenRouter)
    assert bare.model_name == "custom/draft"
    assert bare.model == "custom/draft"
    assert bare.max_retries == 0
    assert bare.openrouter_api_key is not None
    assert bare.openrouter_api_key.get_secret_value() == _SECRET
    assert bare.temperature is None
    assert bare.max_tokens is None
    assert bare.reasoning is None
    assert bare.client.sdk_configuration.retry_config is None

    full = openrouter_chat_model(
        _config(temperature=0.3, max_tokens=12, reasoning_effort="high"),
        _SECRET,
    )
    assert isinstance(full, ChatOpenRouter)
    assert full.temperature == 0.3
    assert full.max_tokens == 12
    assert full.reasoning == {"effort": "high"}
    assert full.max_retries == 0


def test_every_reasoning_effort_is_accepted() -> None:
    for effort in _EFFORTS:
        parsed = ChatRequestReasoning(effort=effort)
        assert parsed.effort == effort
        chat = openrouter_chat_model(_config(reasoning_effort=effort), _SECRET)
        assert isinstance(chat, ChatOpenRouter)
        assert chat.reasoning == {"effort": effort}


async def test_resolve_uses_the_nodes_selected_config(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    custom = _config(
        temperature=0.2,
        reasoning_effort="low",
        system_prompt_prefix="Be brief.",
    )
    await config_store.save(user_id, custom)
    await config_store.select(user_id, "chat", custom.id)
    await secrets_store.set(user_id, _SECRET)
    seen: list[ModelConfig] = []

    def factory(config: ModelConfig, api_key: str) -> BaseChatModel:
        seen.append(config)
        assert api_key == _SECRET
        return ScriptedChatModel([])

    binding = await ModelBindings(
        config_store,
        secrets_store,
        call_log_store,
        "test-instance",
        chat_model_factory=factory,
    ).resolve(user_id, "chat")
    assert seen == [custom]
    assert binding.config == custom
    assert binding.user_id == user_id
    assert binding.node_id == "chat"
    assert _SECRET not in repr(binding)


async def test_missing_key_does_not_build_a_model(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    calls: list[str] = []

    def factory(config: ModelConfig, api_key: str) -> BaseChatModel:
        del config
        calls.append(api_key)
        return ScriptedChatModel([])

    with pytest.raises(MissingApiKeyError, match="No OpenRouter API key") as caught:
        await ModelBindings(
            config_store,
            secrets_store,
            call_log_store,
            "test-instance",
            chat_model_factory=factory,
        ).resolve(user_id, "chat")
    assert calls == []
    assert _SECRET not in str(caught.value)


def test_agent_context_requires_a_user() -> None:
    with pytest.raises(ValueError, match="user_id"):
        AgentContext(user_id="")


async def test_context_carries_the_resolved_ids(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    custom = _config()
    await config_store.save(user_id, custom)
    await config_store.select(user_id, "chat", custom.id)
    await secrets_store.set(user_id, _SECRET)

    def factory(config: ModelConfig, api_key: str) -> BaseChatModel:
        del config, api_key
        return ScriptedChatModel([])

    binding = await ModelBindings(
        config_store,
        secrets_store,
        call_log_store,
        "test-instance",
        chat_model_factory=factory,
    ).resolve(user_id, "chat")
    context = binding.context(
        story_id="story-1", workflow="chat", workflow_run_id="run-9"
    )
    assert context == AgentContext(
        user_id=user_id,
        story_id="story-1",
        workflow="chat",
        workflow_run_id="run-9",
        node_id="chat",
        config_id=custom.id,
    )
    assert binding.context() == AgentContext(
        user_id=user_id, node_id="chat", config_id=custom.id
    )
