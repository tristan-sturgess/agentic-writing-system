"""Build a binding around a scripted model, on the real config and secrets stores."""

from __future__ import annotations

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage

from agentic_writing_system.agents.binding import ModelBinding, ModelBindings
from agentic_writing_system.model_configuration.configs import (
    ModelConfig,
    ReasoningEffort,
)
from agentic_writing_system.stores.config_store import ConfigStore
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from tests.agents.fakes import ScriptedChatModel

_ORCHESTRATION = ModelConfig(
    id="orchestration",
    name="Orchestration",
    model="anthropic/claude-sonnet-5",
    reasoning_effort="medium",
)


async def scripted_binding(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    model: ScriptedChatModel,
    call_log: SqlCallLogStore,
    *,
    prefix: str = "",
    api_key: str = "sk-test-not-a-real-key",
    instance_id: str = "test-instance",
    temperature: float | None = None,
    max_tokens: int | None = None,
    reasoning_effort: ReasoningEffort | None = None,
) -> ModelBinding:
    """Resolve `chat` to a binding whose model is `model`.

    The prefix is saved on the orchestration role, which `chat` uses until a
    test selects something else. The retry wait is zero. Sampling fields are
    the seed's unless a test passes them.
    """
    updates: dict[str, object] = {"system_prompt_prefix": prefix}
    if temperature is not None:
        updates["temperature"] = temperature
    if max_tokens is not None:
        updates["max_tokens"] = max_tokens
    if reasoning_effort is not None:
        updates["reasoning_effort"] = reasoning_effort
    await config_store.save(user_id, _ORCHESTRATION.model_copy(update=updates))
    await secrets_store.set(user_id, api_key)

    def factory(config: ModelConfig, key: str) -> BaseChatModel:
        del config, key
        return model

    bindings = ModelBindings(
        config_store,
        secrets_store,
        call_log,
        instance_id,
        chat_model_factory=factory,
        retry_initial_delay=0.0,
    )
    return await bindings.resolve(user_id, "chat")


def state_messages(result: object) -> list[BaseMessage]:
    """The messages an agent invoke returned."""
    if not isinstance(result, dict):
        msg = "agent result is not a state dict"
        raise AssertionError(msg)
    messages = result.get("messages")
    if not isinstance(messages, list):
        msg = "agent result has no messages"
        raise AssertionError(msg)
    out: list[BaseMessage] = []
    for message in messages:
        if not isinstance(message, BaseMessage):
            msg = "agent result message is not a message"
            raise AssertionError(msg)
        out.append(message)
    return out


def streamed_messages(chunks: object) -> list[BaseMessage]:
    """Messages from `stream_mode="messages"`.

    Each chunk is a `(message, metadata)` pair. A bare message is accepted so
    a change in that shape fails here instead of in every caller.
    """
    if not isinstance(chunks, list):
        msg = "stream did not produce a list of chunks"
        raise AssertionError(msg)
    out: list[BaseMessage] = []
    for chunk in chunks:
        message = chunk[0] if isinstance(chunk, tuple) else chunk
        if not isinstance(message, BaseMessage):
            msg = "stream chunk is not a message"
            raise AssertionError(msg)
        out.append(message)
    return out
