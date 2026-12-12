"""Token counts for a model call, from one of the two sources the log stores.

`usage` is the assistant message's `usage_metadata`. When that is empty, the
counts come from the provider usage in `response_metadata`, which LangChain
keeps as `token_usage`. The result is null when the record has neither.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# A non-empty `usage` is used whole. These are the keys that make it non-empty.
_USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "input_token_details",
    "output_token_details",
)
_PROVIDER_KEYS = (
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "prompt_tokens_details",
    "completion_tokens_details",
)


@dataclass(frozen=True)
class TokenCounts:
    """One source's counts. A missing number is null, not zero."""

    input: int | None
    output: int | None
    reasoning: int | None
    cached_input: int | None
    total: int | None


def token_counts(usage: object, response_metadata: object) -> TokenCounts | None:
    """Counts from `usage`, then from `response_metadata["token_usage"]`.

    A source is empty when it is missing or has none of its count keys. A
    present source is not mixed with the other: a number it omits stays null.
    """
    from_usage = _langchain_usage(usage)
    if from_usage is not None:
        return from_usage
    return _provider_usage(response_metadata)


def _langchain_usage(usage: object) -> TokenCounts | None:
    if not isinstance(usage, dict) or not any(key in usage for key in _USAGE_KEYS):
        return None
    return TokenCounts(
        input=_count(usage.get("input_tokens")),
        output=_count(usage.get("output_tokens")),
        reasoning=_detail(usage.get("output_token_details"), "reasoning"),
        cached_input=_detail(usage.get("input_token_details"), "cache_read"),
        total=_count(usage.get("total_tokens")),
    )


def _provider_usage(metadata: object) -> TokenCounts | None:
    if not isinstance(metadata, dict):
        return None
    usage: Any = metadata.get("token_usage")
    if not isinstance(usage, dict) or not any(key in usage for key in _PROVIDER_KEYS):
        return None
    return TokenCounts(
        input=_count(usage.get("prompt_tokens")),
        output=_count(usage.get("completion_tokens")),
        reasoning=_detail(usage.get("completion_tokens_details"), "reasoning_tokens"),
        cached_input=_detail(usage.get("prompt_tokens_details"), "cached_tokens"),
        total=_count(usage.get("total_tokens")),
    )


def _count(value: object) -> int | None:
    # `bool` is an `int` subclass. A flag is not a token count.
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _detail(value: object, key: str) -> int | None:
    if not isinstance(value, dict):
        return None
    return _count(value.get(key))
