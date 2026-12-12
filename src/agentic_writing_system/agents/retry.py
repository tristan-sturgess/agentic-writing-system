"""Which model-call failures are tried again.

A retry belongs to this middleware, not to the chat client, so each attempt
can be recorded on its own. A failure that would happen the same way again,
such as a rejected key or an unknown model, is not retried.
"""

from __future__ import annotations

import httpx
from langchain.agents.middleware.model_retry import ModelRetryMiddleware
from openrouter.errors.no_response_error import NoResponseError

# 408 is a request timeout. 429 and 5xx are the responses another attempt can
# change. Other statuses are the provider refusing the request.
_TRANSIENT_STATUSES = frozenset({408, 429})


def is_transient(exc: Exception) -> bool:
    """True when another attempt can fix this failure.

    A connection error, a timeout, or an HTTP status of 408, 429, or 500 and
    above. An unclassified exception is not retried: the middleware's own
    default retries those, and a bug would then be attempted three times.
    """
    if isinstance(exc, (httpx.TransportError, TimeoutError, ConnectionError)):
        return True
    # The SDK raises this when the request produced no HTTP response at all.
    if isinstance(exc, NoResponseError):
        return True
    status = _status_code(exc)
    if status is None:
        return False
    return status in _TRANSIENT_STATUSES or status >= 500


def model_retry_middleware(*, initial_delay: float = 1.0) -> ModelRetryMiddleware:
    """The retry middleware every agent is built with.

    Three attempts: the call, then two retries. The wait is `initial_delay`
    before the second attempt and twice that before the third, each moved by
    up to a quarter. The last failure is raised, and the turn ends as an error.
    Tests pass `initial_delay=0` so the suite does not sleep.
    """
    return ModelRetryMiddleware(
        max_retries=2,
        retry_on=is_transient,
        on_failure="error",
        initial_delay=initial_delay,
        backoff_factor=2.0,
        jitter=True,
    )


def _status_code(exc: Exception) -> int | None:
    """The HTTP status on an SDK error, or on an exception that carries a response."""
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    response = getattr(exc, "response", None)
    code = getattr(response, "status_code", None)
    if isinstance(code, int):
        return code
    return None
