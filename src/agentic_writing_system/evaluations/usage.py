"""Writer-run usage, read from the cited model calls. No second meter.

Cost stays empty when the run has no price for that model. Tokens and
latency are still stored. A missing count is skipped, not stored as zero.
"""

from __future__ import annotations

from collections import defaultdict

from agentic_writing_system.call_log.records import ModelCallRecord
from agentic_writing_system.call_log.tokens import token_counts
from agentic_writing_system.evaluations.models import PriceEntry, Usage, UsageStep


def writer_usage(calls: list[ModelCallRecord], prices: list[PriceEntry]) -> Usage:
    """One step per node, plus a total. Only the calls passed in are counted."""
    by_node: dict[str, list[ModelCallRecord]] = defaultdict(list)
    for call in calls:
        by_node[call.node_id or "chat"].append(call)
    steps = [
        _step(node_id, grouped, prices) for node_id, grouped in sorted(by_node.items())
    ]
    return Usage(steps=steps, total=_step("total", calls, prices))


def _step(
    node_id: str, calls: list[ModelCallRecord], prices: list[PriceEntry]
) -> UsageStep:
    inputs: list[int] = []
    outputs: list[int] = []
    reasonings: list[int] = []
    cached: list[int] = []
    totals: list[int] = []
    durations: list[int] = []
    cost = 0.0
    priced = False
    by_model = {entry.model: entry for entry in prices}
    for call in calls:
        counts = token_counts(call.usage, call.response_metadata)
        if counts is not None:
            if counts.input is not None:
                inputs.append(counts.input)
            if counts.output is not None:
                outputs.append(counts.output)
            if counts.reasoning is not None:
                reasonings.append(counts.reasoning)
            if counts.cached_input is not None:
                cached.append(counts.cached_input)
            if counts.total is not None:
                totals.append(counts.total)
        if call.duration_ms is not None:
            durations.append(call.duration_ms)
        entry = by_model.get(call.model)
        if counts is None or entry is None:
            continue
        piece = _cost(counts.input, counts.output, counts.cached_input, entry)
        if piece is not None:
            cost += piece
            priced = True
    return UsageStep(
        node_id=node_id,
        call_count=len(calls),
        input_tokens=_sum(inputs),
        output_tokens=_sum(outputs),
        reasoning_tokens=_sum(reasonings),
        cached_input_tokens=_sum(cached),
        total_tokens=_sum(totals),
        duration_ms=_sum(durations),
        cost_usd=cost if priced else None,
    )


def _sum(values: list[int]) -> int | None:
    if not values:
        return None
    return sum(values)


def _cost(
    input_tokens: int | None,
    output_tokens: int | None,
    cached_input: int | None,
    price: PriceEntry,
) -> float | None:
    """USD for one call. Reasoning inside the output count is not priced again."""
    if price.input_per_million is None and price.output_per_million is None:
        return None
    total = 0.0
    fresh = input_tokens
    if cached_input is not None and fresh is not None:
        fresh = max(0, fresh - cached_input)
    if fresh is not None and price.input_per_million is not None:
        total += fresh * price.input_per_million / 1_000_000
    if cached_input is not None:
        cached_price = (
            price.cached_input_per_million
            if price.cached_input_per_million is not None
            else price.input_per_million
        )
        if cached_price is not None:
            total += cached_input * cached_price / 1_000_000
    if output_tokens is not None and price.output_per_million is not None:
        total += output_tokens * price.output_per_million / 1_000_000
    return total
