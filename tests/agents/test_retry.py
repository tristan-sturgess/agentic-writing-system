"""Transient failures are retried; anything else leaves the agent."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from openrouter.components.badgatewayresponseerrordata import (
    BadGatewayResponseErrorData as BadGatewayBody,
)
from openrouter.components.badrequestresponseerrordata import (
    BadRequestResponseErrorData as BadRequestBody,
)
from openrouter.components.edgenetworktimeoutresponseerrordata import (
    EdgeNetworkTimeoutResponseErrorData as EdgeTimeoutBody,
)
from openrouter.components.forbiddenresponseerrordata import (
    ForbiddenResponseErrorData as ForbiddenBody,
)
from openrouter.components.gatewaytimeoutresponseerrordata import (
    GatewayTimeoutResponseErrorData as GatewayTimeoutBody,
)
from openrouter.components.internalserverresponseerrordata import (
    InternalServerResponseErrorData as InternalServerBody,
)
from openrouter.components.notfoundresponseerrordata import (
    NotFoundResponseErrorData as NotFoundBody,
)
from openrouter.components.paymentrequiredresponseerrordata import (
    PaymentRequiredResponseErrorData as PaymentRequiredBody,
)
from openrouter.components.provideroverloadedresponseerrordata import (
    ProviderOverloadedResponseErrorData as OverloadedBody,
)
from openrouter.components.requesttimeoutresponseerrordata import (
    RequestTimeoutResponseErrorData as RequestTimeoutBody,
)
from openrouter.components.serviceunavailableresponseerrordata import (
    ServiceUnavailableResponseErrorData as UnavailableBody,
)
from openrouter.components.toomanyrequestsresponseerrordata import (
    TooManyRequestsResponseErrorData as TooManyRequestsBody,
)
from openrouter.components.unauthorizedresponseerrordata import (
    UnauthorizedResponseErrorData as UnauthorizedBody,
)
from openrouter.components.unprocessableentityresponseerrordata import (
    UnprocessableEntityResponseErrorData as UnprocessableBody,
)
from openrouter.errors.badgatewayresponse_error import (
    BadGatewayResponseError,
    BadGatewayResponseErrorData,
)
from openrouter.errors.badrequestresponse_error import (
    BadRequestResponseError,
    BadRequestResponseErrorData,
)
from openrouter.errors.edgenetworktimeoutresponse_error import (
    EdgeNetworkTimeoutResponseError,
    EdgeNetworkTimeoutResponseErrorData,
)
from openrouter.errors.forbiddenresponse_error import (
    ForbiddenResponseError,
    ForbiddenResponseErrorData,
)
from openrouter.errors.gatewaytimeoutresponse_error import (
    GatewayTimeoutResponseError,
    GatewayTimeoutResponseErrorData,
)
from openrouter.errors.internalserverresponse_error import (
    InternalServerResponseError,
    InternalServerResponseErrorData,
)
from openrouter.errors.no_response_error import NoResponseError
from openrouter.errors.notfoundresponse_error import (
    NotFoundResponseError,
    NotFoundResponseErrorData,
)
from openrouter.errors.openrouterdefaulterror import OpenRouterDefaultError
from openrouter.errors.paymentrequiredresponse_error import (
    PaymentRequiredResponseError,
    PaymentRequiredResponseErrorData,
)
from openrouter.errors.provideroverloadedresponse_error import (
    ProviderOverloadedResponseError,
    ProviderOverloadedResponseErrorData,
)
from openrouter.errors.requesttimeoutresponse_error import (
    RequestTimeoutResponseError,
    RequestTimeoutResponseErrorData,
)
from openrouter.errors.responsevalidationerror import ResponseValidationError
from openrouter.errors.serviceunavailableresponse_error import (
    ServiceUnavailableResponseError,
    ServiceUnavailableResponseErrorData,
)
from openrouter.errors.toomanyrequestsresponse_error import (
    TooManyRequestsResponseError,
    TooManyRequestsResponseErrorData,
)
from openrouter.errors.unauthorizedresponse_error import (
    UnauthorizedResponseError,
    UnauthorizedResponseErrorData,
)
from openrouter.errors.unprocessableentityresponse_error import (
    UnprocessableEntityResponseError,
    UnprocessableEntityResponseErrorData,
)

from agentic_writing_system.agents.retry import is_transient
from agentic_writing_system.stores.config_store import ConfigStore
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from tests.agents.fakes import ScriptedChatModel
from tests.agents.support import scripted_binding, state_messages

_SERVER = "server exploded"


def _response(status: int) -> httpx.Response:
    request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    return httpx.Response(status, request=request)


def _http_error(
    error_type: Callable[..., Exception],
    data_type: Callable[..., Any],
    body_type: Callable[..., Any],
    status: int,
    message: str,
) -> Exception:
    data = data_type(error=body_type(code=status, message=message))
    return error_type(data, _response(status))


def _cases() -> list[tuple[Exception, bool]]:
    return [
        (httpx.ConnectError("connection dropped"), True),
        (httpx.ReadTimeout("timed out"), True),
        (httpx.RemoteProtocolError("server disconnected"), True),
        (TimeoutError("timed out"), True),
        (ConnectionError("connection reset"), True),
        (NoResponseError("No response received"), True),
        (
            _http_error(
                RequestTimeoutResponseError,
                RequestTimeoutResponseErrorData,
                RequestTimeoutBody,
                408,
                "timed out",
            ),
            True,
        ),
        (
            _http_error(
                TooManyRequestsResponseError,
                TooManyRequestsResponseErrorData,
                TooManyRequestsBody,
                429,
                "slow down",
            ),
            True,
        ),
        (
            _http_error(
                InternalServerResponseError,
                InternalServerResponseErrorData,
                InternalServerBody,
                500,
                _SERVER,
            ),
            True,
        ),
        (
            _http_error(
                BadGatewayResponseError,
                BadGatewayResponseErrorData,
                BadGatewayBody,
                502,
                "bad gateway",
            ),
            True,
        ),
        (
            _http_error(
                ServiceUnavailableResponseError,
                ServiceUnavailableResponseErrorData,
                UnavailableBody,
                503,
                "unavailable",
            ),
            True,
        ),
        (
            _http_error(
                GatewayTimeoutResponseError,
                GatewayTimeoutResponseErrorData,
                GatewayTimeoutBody,
                504,
                "gateway timeout",
            ),
            True,
        ),
        (
            _http_error(
                EdgeNetworkTimeoutResponseError,
                EdgeNetworkTimeoutResponseErrorData,
                EdgeTimeoutBody,
                524,
                "edge timeout",
            ),
            True,
        ),
        (
            _http_error(
                ProviderOverloadedResponseError,
                ProviderOverloadedResponseErrorData,
                OverloadedBody,
                529,
                "overloaded",
            ),
            True,
        ),
        (OpenRouterDefaultError("API error occurred", _response(500)), True),
        (
            _http_error(
                BadRequestResponseError,
                BadRequestResponseErrorData,
                BadRequestBody,
                400,
                "bad request",
            ),
            False,
        ),
        (
            _http_error(
                UnauthorizedResponseError,
                UnauthorizedResponseErrorData,
                UnauthorizedBody,
                401,
                "bad key",
            ),
            False,
        ),
        (
            _http_error(
                PaymentRequiredResponseError,
                PaymentRequiredResponseErrorData,
                PaymentRequiredBody,
                402,
                "no credits",
            ),
            False,
        ),
        (
            _http_error(
                ForbiddenResponseError,
                ForbiddenResponseErrorData,
                ForbiddenBody,
                403,
                "forbidden",
            ),
            False,
        ),
        (
            _http_error(
                NotFoundResponseError,
                NotFoundResponseErrorData,
                NotFoundBody,
                404,
                "no such model",
            ),
            False,
        ),
        (
            _http_error(
                UnprocessableEntityResponseError,
                UnprocessableEntityResponseErrorData,
                UnprocessableBody,
                422,
                "rejected",
            ),
            False,
        ),
        (OpenRouterDefaultError("API error occurred", _response(418)), False),
        (
            ResponseValidationError("mismatch", _response(200), ValueError("schema")),
            False,
        ),
        (ValueError("unclassified"), False),
    ]


@pytest.mark.parametrize(("exc", "transient"), _cases())
def test_is_transient_matches_the_failure(exc: Exception, transient: bool) -> None:
    assert is_transient(exc) is transient


def _server_error() -> Exception:
    return _http_error(
        InternalServerResponseError,
        InternalServerResponseErrorData,
        InternalServerBody,
        500,
        _SERVER,
    )


def _unauthorized() -> Exception:
    return _http_error(
        UnauthorizedResponseError,
        UnauthorizedResponseErrorData,
        UnauthorizedBody,
        401,
        "bad key",
    )


_SYNTHETIC = (
    "Model call failed after 3 attempts with InternalServerResponseError: " + _SERVER
)


def _assert_synthetic(result: list[BaseMessage]) -> None:
    final = result[-1]
    assert isinstance(final, AIMessage)
    assert final.tool_calls == []
    assert final.content == _SYNTHETIC


async def test_a_transient_failure_ends_as_the_synthetic_reply(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    # Sync and async are separate hooks. LangChain does not fall back from one
    # to the other, so both have to return the synthetic reply.
    model = ScriptedChatModel([_server_error() for _ in range(6)])
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = binding.build_agent(base_prompt="Be brief.")
    context = binding.context()
    payload = {"messages": [HumanMessage(content="hello")]}
    _assert_synthetic(state_messages(agent.invoke(payload, context=context)))
    _assert_synthetic(state_messages(await agent.ainvoke(payload, context=context)))
    assert len(model.calls) == 6


async def test_a_transient_failure_then_success_returns_the_success(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    model = ScriptedChatModel(
        [httpx.ConnectTimeout("timed out"), AIMessage(content="recovered")]
    )
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = binding.build_agent(base_prompt="Be brief.")
    result = state_messages(
        await agent.ainvoke(
            {"messages": [HumanMessage(content="hello")]},
            context=binding.context(),
        )
    )
    assert len(model.calls) == 2
    assert result[-1].content == "recovered"


async def test_a_rejected_key_propagates_after_one_attempt(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    model = ScriptedChatModel(
        [_unauthorized(), _unauthorized(), AIMessage(content="should not run")]
    )
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = binding.build_agent(base_prompt="Be brief.")
    context = binding.context()
    payload = {"messages": [HumanMessage(content="hello")]}
    with pytest.raises(UnauthorizedResponseError):
        agent.invoke(payload, context=context)
    with pytest.raises(UnauthorizedResponseError):
        await agent.ainvoke(payload, context=context)
    assert len(model.calls) == 2
