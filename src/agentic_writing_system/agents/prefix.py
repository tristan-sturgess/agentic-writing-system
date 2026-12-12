"""Puts a model config's prefix on the request, in front of the base prompt.

The prefix is part of the model request only. It is not written into the
conversation. An empty prefix leaves the request untouched. There is no
idempotency check: `override` returns a new request, and a retry listed after
this middleware calls the model again with that already-prefixed request.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware.types import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
)
from langchain_core.messages import SystemMessage

_ContentBlock = str | dict[str, Any]


class PrefixMiddleware(AgentMiddleware):
    """Prepend the config prefix to the request's system message, as blocks."""

    def __init__(self, prefix: str) -> None:
        super().__init__()
        self._prefix = prefix

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any]:
        return handler(self._with_prefix(request))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        return await handler(self._with_prefix(request))

    def _with_prefix(self, request: ModelRequest[Any]) -> ModelRequest[Any]:
        if self._prefix == "":
            return request
        return request.override(
            system_message=SystemMessage(
                content=_prefixed_blocks(self._prefix, request.system_message)
            )
        )


def _prefixed_blocks(
    prefix: str, system_message: SystemMessage | None
) -> list[_ContentBlock]:
    prefix_block: _ContentBlock = {"type": "text", "text": prefix}
    if system_message is None:
        return [prefix_block]
    content = system_message.content
    if isinstance(content, str):
        return [prefix_block, {"type": "text", "text": content}]
    return [prefix_block, *content]
