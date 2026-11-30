"""The scripted model, driven through the shared agent builder."""

from __future__ import annotations

from typing import cast

import pytest
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool, tool

from agentic_writing_system.stores.config_store import ConfigStore
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from tests.agents.fakes import ScriptedChatModel
from tests.agents.support import scripted_binding, state_messages, streamed_messages

_PREFIX = "Standing instruction."
_BASE = "Use the echo tool, then answer."


@tool
def echo(text: str) -> str:
    """Return the text unchanged."""
    return text


def _echo_tool() -> BaseTool:
    # `@tool` is typed as returning the decorated callable. The object is a tool.
    if not isinstance(echo, BaseTool):
        msg = "echo was not wrapped as a tool"
        raise AssertionError(msg)
    return echo


def _tool_call(text: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "echo",
                "args": {"text": text},
                "id": "call_1",
                "type": "tool_call",
            }
        ],
    )


def _final(text: str) -> AIMessage:
    return AIMessage(
        content=text,
        usage_metadata={"input_tokens": 3, "output_tokens": 4, "total_tokens": 7},
    )


async def test_scripted_model_drives_a_tool_call_then_an_answer(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    model = ScriptedChatModel(
        [
            _tool_call("hi"),
            _final("done-invoke"),
            _tool_call("hi"),
            _final("done-stream"),
        ]
    )
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store, prefix=_PREFIX
    )
    agent = binding.build_agent(base_prompt=_BASE, tools=[_echo_tool()])
    context = binding.context(story_id="story-1", workflow="chat")
    payload = {"messages": [HumanMessage(content="hello")]}

    invoked = state_messages(await agent.ainvoke(payload, context=context))
    final = invoked[-1]
    assert isinstance(final, AIMessage)
    assert final.content == "done-invoke"
    assert final.usage_metadata == {
        "input_tokens": 3,
        "output_tokens": 4,
        "total_tokens": 7,
    }
    assert any(isinstance(message, ToolMessage) for message in invoked)
    assert not any(isinstance(message, SystemMessage) for message in invoked)

    stream = agent.astream(payload, context=context, stream_mode="messages")
    streamed = streamed_messages([chunk async for chunk in stream])
    rendered = [(type(message).__name__, message.content) for message in streamed]
    assert "done-stream" in "".join(message.text for message in streamed), rendered
    assert not any(isinstance(message, SystemMessage) for message in streamed)
    visible = [
        message.text
        for message in streamed
        if isinstance(message, AIMessage | ToolMessage)
    ]
    assert _PREFIX not in "".join(visible)

    assert len(model.calls) == 4
    for call in model.calls:
        system = call.messages[0]
        assert isinstance(system, SystemMessage)
        assert system.content == [
            {"type": "text", "text": _PREFIX},
            {"type": "text", "text": _BASE},
        ]
        assert "echo" in _tool_names(call.tools)
    # The second call of each run is the one after the tool result.
    assert any(isinstance(message, ToolMessage) for message in model.calls[1].messages)
    assert any(isinstance(message, ToolMessage) for message in model.calls[3].messages)


def test_streaming_yields_text_and_tool_call_chunks() -> None:
    model = ScriptedChatModel(
        [
            AIMessage(
                content="abcdef",
                tool_calls=[
                    {
                        "name": "echo",
                        "args": {"text": "hi"},
                        "id": "call_1",
                        "type": "tool_call",
                    }
                ],
            )
        ]
    )
    bound = model.bind_tools([_echo_tool()])
    chunks = list(bound.stream([HumanMessage(content="go")]))
    assert len(chunks) > 1
    assert model.calls[0].messages == (HumanMessage(content="go"),)
    assert "echo" in _tool_names(model.calls[0].tools)
    aggregated = cast(AIMessageChunk, chunks[0])
    for chunk in chunks[1:]:
        aggregated = cast(AIMessageChunk, aggregated + chunk)
    assert aggregated.text == "abcdef"
    assert aggregated.tool_calls[0]["name"] == "echo"
    assert aggregated.tool_calls[0]["args"] == {"text": "hi"}
    with pytest.raises(AssertionError, match="ran out of scripted steps"):
        model.invoke([HumanMessage(content="again")])


def _tool_names(tools: tuple[object, ...]) -> set[str]:
    names: set[str] = set()
    for item in tools:
        if isinstance(item, dict):
            function = item.get("function")
            name = item.get("name")
            if isinstance(function, dict) and isinstance(function.get("name"), str):
                names.add(function["name"])
            elif isinstance(name, str):
                names.add(name)
        else:
            name = getattr(item, "name", None)
            if isinstance(name, str):
                names.add(name)
    return names
