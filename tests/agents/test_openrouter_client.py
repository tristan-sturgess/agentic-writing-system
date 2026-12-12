"""One HTTP attempt per model call, and the body that call sends.

The transport is `httpx.MockTransport`. Nothing here opens a socket.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_openrouter import ChatOpenRouter
from openrouter.errors.serviceunavailableresponse_error import (
    ServiceUnavailableResponseError,
)
from openrouter.types import UNSET

from agentic_writing_system.agents.binding import _openrouter_chat_model
from agentic_writing_system.agents.retry import is_transient
from agentic_writing_system.model_configuration.configs import ModelConfig

_KEY = "sk-or-v1-wire-test-key"
_MODEL_ID = "custom/draft"

_COMPLETION: dict[str, Any] = {
    "id": "gen-1",
    "object": "chat.completion",
    "created": 1,
    "model": _MODEL_ID,
    "system_fingerprint": None,
    "choices": [
        {
            "index": 0,
            "finish_reason": "stop",
            "message": {"role": "assistant", "content": "done"},
        }
    ],
    "usage": {
        "prompt_tokens": 11,
        "completion_tokens": 7,
        "total_tokens": 18,
        "prompt_tokens_details": {"cached_tokens": 4},
        "completion_tokens_details": {"reasoning_tokens": 3},
    },
}


def _config(**updates: object) -> ModelConfig:
    fields: dict[str, object] = {
        "id": "drafting",
        "name": "Drafting",
        "model": _MODEL_ID,
    }
    fields.update(updates)
    return ModelConfig.model_validate(fields)


class _Capture:
    """Counts requests, then answers with the scripted response."""

    def __init__(self, respond: Callable[[httpx.Request], httpx.Response]) -> None:
        self.requests: list[httpx.Request] = []
        self._respond = respond

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._respond(request)


def _unavailable(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        503,
        json={"error": {"code": 503, "message": "unavailable"}},
        request=request,
    )


def _dropped(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection dropped", request=request)


def _completed(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=_COMPLETION, request=request)


@asynccontextmanager
async def _model(
    config: ModelConfig, capture: _Capture
) -> AsyncIterator[ChatOpenRouter]:
    transport = httpx.MockTransport(capture)
    sync = httpx.Client(transport=transport)
    async_client = httpx.AsyncClient(transport=transport)
    try:
        yield _openrouter_chat_model(
            config, _KEY, client=sync, async_client=async_client
        )
    finally:
        sync.close()
        await async_client.aclose()


def _body(request: httpx.Request) -> dict[str, Any]:
    parsed = json.loads(request.content)
    assert isinstance(parsed, dict)
    return parsed


async def test_invoke_of_a_503_makes_one_request() -> None:
    capture = _Capture(_unavailable)
    async with _model(_config(), capture) as model:
        with pytest.raises(ServiceUnavailableResponseError) as caught:
            model.invoke([HumanMessage(content="hello")])
    assert len(capture.requests) == 1
    assert is_transient(caught.value)


async def test_ainvoke_of_a_503_makes_one_request() -> None:
    capture = _Capture(_unavailable)
    async with _model(_config(), capture) as model:
        with pytest.raises(ServiceUnavailableResponseError) as caught:
            await model.ainvoke([HumanMessage(content="hello")])
    assert len(capture.requests) == 1
    assert is_transient(caught.value)


async def test_a_dropped_connection_makes_one_request() -> None:
    sync_capture = _Capture(_dropped)
    async with _model(_config(), sync_capture) as model:
        with pytest.raises(httpx.ConnectError):
            model.invoke([HumanMessage(content="hello")])
    assert len(sync_capture.requests) == 1

    async_capture = _Capture(_dropped)
    async with _model(_config(), async_capture) as model:
        with pytest.raises(httpx.ConnectError):
            await model.ainvoke([HumanMessage(content="hello")])
    assert len(async_capture.requests) == 1


async def test_stream_of_a_503_makes_one_request() -> None:
    capture = _Capture(_unavailable)
    async with _model(_config(), capture) as model:
        with pytest.raises(ServiceUnavailableResponseError):
            list(model.stream([HumanMessage(content="hello")]))
    assert len(capture.requests) == 1


async def test_astream_of_a_503_makes_one_request() -> None:
    capture = _Capture(_unavailable)
    async with _model(_config(), capture) as model:
        with pytest.raises(ServiceUnavailableResponseError):
            async for _chunk in model.astream([HumanMessage(content="hello")]):
                pass
    assert len(capture.requests) == 1


def test_max_retries_zero_leaves_the_sdk_retry_config_unset() -> None:
    """The upstream default this binding avoids.

    `ChatOpenRouter(max_retries=0)` builds a client whose retry config is
    unset. `chat.send` then installs its own hour-long backoff. No request
    is sent here.
    """
    model = ChatOpenRouter(model_name=_MODEL_ID, api_key=_KEY, max_retries=0)
    assert model.max_retries == 0
    assert model.client.sdk_configuration.retry_config is UNSET


async def test_the_wire_shape_follows_the_config() -> None:
    full = _config(temperature=0.3, max_tokens=12, reasoning_effort="high")
    capture = _Capture(_completed)
    async with _model(full, capture) as model:
        message = model.invoke([HumanMessage(content="hello")])
    assert len(capture.requests) == 1
    sent = capture.requests[0]
    assert sent.headers["authorization"] == f"Bearer {_KEY}"
    assert _body(sent) == {
        "messages": [{"role": "user", "content": "hello"}],
        "model": _MODEL_ID,
        "stream": False,
        "temperature": 0.3,
        "max_tokens": 12,
        "reasoning": {"effort": "high"},
    }
    assert isinstance(message, AIMessage)
    assert message.content == "done"
    assert message.usage_metadata == {
        "input_tokens": 11,
        "output_tokens": 7,
        "total_tokens": 18,
        "input_token_details": {"cache_read": 4},
        "output_token_details": {"reasoning": 3},
    }

    bare = _Capture(_completed)
    async with _model(_config(), bare) as model:
        model.invoke([HumanMessage(content="hello")])
    assert len(bare.requests) == 1
    assert bare.requests[0].headers["authorization"] == f"Bearer {_KEY}"
    body = _body(bare.requests[0])
    assert body == {
        "messages": [{"role": "user", "content": "hello"}],
        "model": _MODEL_ID,
        "stream": False,
    }
    assert "reasoning" not in body
    assert "temperature" not in body
    assert "max_tokens" not in body
