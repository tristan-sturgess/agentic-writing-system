"""The prefix is on the model request, and not in the conversation."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import httpx
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.agents.prefix import PrefixMiddleware
from agentic_writing_system.stores.config_store import ConfigStore
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from tests.agents.fakes import ScriptedChatModel
from tests.agents.support import scripted_binding, state_messages, streamed_messages

_PREFIX = "STANDING-PREFIX"
_BASE = "You are the arc agent."
_ANSWER = "the reply"


def _answers(count: int) -> list[AIMessage]:
    return [AIMessage(content=_ANSWER) for _ in range(count)]


def _payload() -> dict[str, list[HumanMessage]]:
    return {"messages": [HumanMessage(content="hello")]}


def _assert_conversation_has_no_prompt(
    messages: Sequence[BaseMessage], prefix: str
) -> None:
    for message in messages:
        assert not isinstance(message, SystemMessage)
        assert isinstance(message, AIMessage | HumanMessage)
        assert prefix not in message.text


async def _drive(agent: Any, context: AgentContext, model: ScriptedChatModel) -> None:
    """Sync and async invoke, and both message streams."""
    _assert_conversation_has_no_prompt(
        state_messages(agent.invoke(_payload(), context=context)), _PREFIX
    )
    _assert_conversation_has_no_prompt(
        state_messages(await agent.ainvoke(_payload(), context=context)), _PREFIX
    )
    _assert_conversation_has_no_prompt(
        streamed_messages(
            list(agent.stream(_payload(), context=context, stream_mode="messages"))
        ),
        _PREFIX,
    )
    _assert_conversation_has_no_prompt(
        streamed_messages(
            [
                chunk
                async for chunk in agent.astream(
                    _payload(), context=context, stream_mode="messages"
                )
            ]
        ),
        _PREFIX,
    )
    assert len(model.calls) == 4


async def test_prefix_is_a_block_in_front_of_the_base_prompt(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    model = ScriptedChatModel(_answers(4))
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store, prefix=_PREFIX
    )
    agent = binding.build_agent(base_prompt=_BASE)
    await _drive(agent, binding.context(), model)
    for call in model.calls:
        system = call.messages[0]
        assert isinstance(system, SystemMessage)
        assert system.content == [
            {"type": "text", "text": _PREFIX},
            {"type": "text", "text": _BASE},
        ]


async def test_empty_prefix_leaves_the_base_prompt_unchanged(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    model = ScriptedChatModel(_answers(4))
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store, prefix=""
    )
    agent = binding.build_agent(base_prompt=_BASE)
    await _drive(agent, binding.context(), model)
    for call in model.calls:
        system = call.messages[0]
        assert isinstance(system, SystemMessage)
        assert system.content == _BASE


def test_blocks_keep_cache_control_metadata() -> None:
    block = {
        "type": "text",
        "text": _BASE,
        "cache_control": {"type": "ephemeral"},
    }
    request = _request(SystemMessage(content=[block]))
    seen = _run_sync(PrefixMiddleware(_PREFIX), request)
    system = seen.system_message
    assert system is not None
    assert system.content == [
        {"type": "text", "text": _PREFIX},
        {"type": "text", "text": _BASE, "cache_control": {"type": "ephemeral"}},
    ]
    # The original request is left alone.
    assert request.system_message is not None
    assert request.system_message.content == [block]


async def test_blocks_keep_cache_control_metadata_async() -> None:
    block = {
        "type": "text",
        "text": _BASE,
        "cache_control": {"type": "ephemeral"},
    }
    request = _request(SystemMessage(content=[block]))
    seen = await _run_async(PrefixMiddleware(_PREFIX), request)
    system = seen.system_message
    assert system is not None
    assert system.content == [
        {"type": "text", "text": _PREFIX},
        {"type": "text", "text": _BASE, "cache_control": {"type": "ephemeral"}},
    ]


def test_no_system_message_becomes_the_prefix_alone() -> None:
    request = _request(None)
    seen = _run_sync(PrefixMiddleware(_PREFIX), request)
    system = seen.system_message
    assert system is not None
    assert system.content == [{"type": "text", "text": _PREFIX}]
    assert request.system_message is None


async def test_no_system_message_becomes_the_prefix_alone_async() -> None:
    seen = await _run_async(PrefixMiddleware(_PREFIX), _request(None))
    system = seen.system_message
    assert system is not None
    assert system.content == [{"type": "text", "text": _PREFIX}]


def test_empty_prefix_passes_the_request_through() -> None:
    request = _request(SystemMessage(content=_BASE))
    seen = _run_sync(PrefixMiddleware(""), request)
    assert seen is request
    assert seen.system_message is not None
    assert seen.system_message.content == _BASE


async def test_empty_prefix_passes_the_request_through_async() -> None:
    request = _request(SystemMessage(content=_BASE))
    seen = await _run_async(PrefixMiddleware(""), request)
    assert seen is request


async def test_a_retried_call_carries_the_prefix_once_per_attempt(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    model = ScriptedChatModel(
        [
            httpx.ConnectError("dropped"),
            AIMessage(content=_ANSWER),
            httpx.ConnectError("dropped"),
            AIMessage(content=_ANSWER),
        ]
    )
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store, prefix=_PREFIX
    )
    agent = binding.build_agent(base_prompt=_BASE)
    context = binding.context()
    sync_result = state_messages(agent.invoke(_payload(), context=context))
    assert sync_result[-1].content == _ANSWER
    assert (
        state_messages(await agent.ainvoke(_payload(), context=context))[-1].content
        == _ANSWER
    )
    assert len(model.calls) == 4
    for call in model.calls:
        system = call.messages[0]
        assert isinstance(system, SystemMessage)
        assert system.content == [
            {"type": "text", "text": _PREFIX},
            {"type": "text", "text": _BASE},
        ]


def _request(system_message: SystemMessage | None) -> ModelRequest[Any]:
    return ModelRequest(
        model=ScriptedChatModel([]),
        messages=[HumanMessage(content="hello")],
        system_message=system_message,
    )


def _handler(
    seen: list[ModelRequest[Any]],
) -> Callable[[ModelRequest[Any]], ModelResponse[Any]]:
    def handler(request: ModelRequest[Any]) -> ModelResponse[Any]:
        seen.append(request)
        return ModelResponse(result=[AIMessage(content=_ANSWER)])

    return handler


def _run_sync(
    middleware: PrefixMiddleware, request: ModelRequest[Any]
) -> ModelRequest[Any]:
    seen: list[ModelRequest[Any]] = []
    middleware.wrap_model_call(request, _handler(seen))
    assert len(seen) == 1
    return seen[0]


async def _run_async(
    middleware: PrefixMiddleware, request: ModelRequest[Any]
) -> ModelRequest[Any]:
    seen: list[ModelRequest[Any]] = []

    async def handler(req: ModelRequest[Any]) -> ModelResponse[Any]:
        seen.append(req)
        return ModelResponse(result=[AIMessage(content=_ANSWER)])

    await middleware.awrap_model_call(request, handler)
    assert len(seen) == 1
    return seen[0]
