"""A chat model that returns a script, for tests that must not call a provider.

Each call takes the next step. An assistant message is returned; an exception
is raised. The record of a call is the messages the model received, including
the leading system message, and the tools bound for that call. Streaming
yields the message text in more than one chunk, and tool calls as tool-call
chunks, so a later test can see deltas.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.language_models.base import LanguageModelInput
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    ToolCallChunk,
)
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import PrivateAttr

_EXHAUSTED = "ScriptedChatModel ran out of scripted steps."


@dataclass(frozen=True)
class RecordedModelCall:
    """One call the scripted model received."""

    messages: tuple[BaseMessage, ...]
    tools: tuple[Any, ...]


class ScriptedChatModel(BaseChatModel):
    """Returns scripted steps, in order, on every generation path."""

    _steps: list[AIMessage | Exception] = PrivateAttr(default_factory=list)
    _calls: list[RecordedModelCall] = PrivateAttr(default_factory=list)

    def __init__(self, steps: Sequence[AIMessage | Exception]) -> None:
        super().__init__()
        self._steps = list(steps)

    @property
    def calls(self) -> tuple[RecordedModelCall, ...]:
        """The calls so far, in order."""
        return tuple(self._calls)

    @property
    def model_name(self) -> str:
        """The id a call record stores as `model`."""
        return "scripted-model"

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type[Any] | Callable[..., Any] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, AIMessage]:
        """Bind tools without leaving this instance or its script."""
        bound: dict[str, Any] = {"tools": list(tools), **kwargs}
        if tool_choice is not None:
            bound["tool_choice"] = tool_choice
        return self.bind(**bound)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        del stop, run_manager
        message = self._consume(messages, kwargs)
        return ChatResult(generations=[ChatGeneration(message=message)])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        del stop, run_manager
        message = self._consume(messages, kwargs)
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        del stop, run_manager
        message = self._consume(messages, kwargs)
        yield from _chunks(message)

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        del stop, run_manager
        message = self._consume(messages, kwargs)
        for chunk in _chunks(message):
            yield chunk

    def _consume(
        self, messages: list[BaseMessage], kwargs: dict[str, Any]
    ) -> AIMessage:
        self._calls.append(
            RecordedModelCall(messages=tuple(messages), tools=_bound_tools(kwargs))
        )
        if not self._steps:
            raise AssertionError(_EXHAUSTED)
        step = self._steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def _bound_tools(kwargs: dict[str, Any]) -> tuple[Any, ...]:
    tools = kwargs.get("tools")
    if tools is None:
        return ()
    if isinstance(tools, str | bytes):
        return (tools,)
    if isinstance(tools, Sequence):
        return tuple(tools)
    return (tools,)


def _chunks(message: AIMessage) -> list[ChatGenerationChunk]:
    pieces: list[AIMessageChunk] = [
        AIMessageChunk(content=part) for part in _text_parts(message.text)
    ]
    for index, tool_call in enumerate(message.tool_calls):
        args = json.dumps(tool_call["args"])
        split_at = max(1, len(args) // 2)
        pieces.append(
            AIMessageChunk(
                content="",
                tool_call_chunks=[
                    ToolCallChunk(
                        name=tool_call["name"],
                        args=args[:split_at],
                        id=tool_call["id"],
                        index=index,
                        type="tool_call_chunk",
                    )
                ],
            )
        )
        pieces.append(
            AIMessageChunk(
                content="",
                tool_call_chunks=[
                    ToolCallChunk(
                        name=None,
                        args=args[split_at:],
                        id=None,
                        index=index,
                        type="tool_call_chunk",
                    )
                ],
            )
        )
    if not pieces:
        pieces = [AIMessageChunk(content=""), AIMessageChunk(content="")]
    update: dict[str, Any] = {}
    if message.usage_metadata is not None:
        update["usage_metadata"] = message.usage_metadata
    if message.response_metadata:
        update["response_metadata"] = dict(message.response_metadata)
    if message.additional_kwargs:
        update["additional_kwargs"] = dict(message.additional_kwargs)
    if update:
        pieces[-1] = pieces[-1].model_copy(update=update)
    return [ChatGenerationChunk(message=piece) for piece in pieces]


def _text_parts(text: str) -> list[str]:
    """Split text into more than one piece. Empty text yields no pieces."""
    if text == "":
        return []
    if len(text) == 1:
        return [text, ""]
    midpoint = len(text) // 2
    return [text[:midpoint], text[midpoint:]]
