"""Token counts prefer usage, then the provider usage, and are null otherwise."""

from __future__ import annotations

from agentic_writing_system.call_log.tokens import TokenCounts, token_counts

_USAGE = {
    "input_tokens": 11,
    "output_tokens": 7,
    "total_tokens": 18,
    "input_token_details": {"cache_read": 4, "cache_creation": 1},
    "output_token_details": {"reasoning": 3},
}
_PROVIDER = {
    "token_usage": {
        "prompt_tokens": 5,
        "completion_tokens": 6,
        "total_tokens": 9,
        "prompt_tokens_details": {"cached_tokens": 2},
        "completion_tokens_details": {"reasoning_tokens": 1},
    },
    "model_name": "custom/draft",
}


def test_usage_is_preferred_and_a_missing_number_stays_null() -> None:
    assert token_counts(_USAGE, _PROVIDER) == TokenCounts(
        input=11, output=7, reasoning=3, cached_input=4, total=18
    )
    partial = {"input_tokens": 5, "output_tokens": 6}
    assert token_counts(partial, _PROVIDER) == TokenCounts(
        input=5, output=6, reasoning=None, cached_input=None, total=None
    )
    # A flag is not a count, and a present usage is not mixed with the provider.
    assert token_counts({"input_tokens": True, "output_tokens": 2}, _PROVIDER) == (
        TokenCounts(input=None, output=2, reasoning=None, cached_input=None, total=None)
    )


def test_an_empty_usage_falls_back_to_provider_usage() -> None:
    assert token_counts(None, _PROVIDER) == TokenCounts(
        input=5, output=6, reasoning=1, cached_input=2, total=9
    )
    assert token_counts({}, _PROVIDER) == TokenCounts(
        input=5, output=6, reasoning=1, cached_input=2, total=9
    )
    assert token_counts({"unrelated": 1}, _PROVIDER) == TokenCounts(
        input=5, output=6, reasoning=1, cached_input=2, total=9
    )


def test_neither_source_is_null() -> None:
    assert token_counts(None, None) is None
    assert token_counts({}, {}) is None
    assert token_counts(None, {"model_name": "custom/draft"}) is None
    assert token_counts(None, {"token_usage": {}}) is None
    assert token_counts(None, {"token_usage": "5"}) is None
