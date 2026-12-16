"""The comparison as text, and the probe and judge calls beside a run."""

from __future__ import annotations

from agentic_writing_system.call_log.records import ModelCallRecord
from agentic_writing_system.call_log.store import CallLogStore
from agentic_writing_system.evaluations.comparison import (
    ComparedRun,
    Comparison,
    compare,
    with_side_usage,
)
from agentic_writing_system.evaluations.models import Run, UsageStep
from agentic_writing_system.evaluations.usage import writer_usage


def format_comparison(comparison: Comparison) -> str:
    """One block per run, under the fixture they share."""
    if not comparison.runs:
        return f"{comparison.fixture_id} version {comparison.fixture_version}: no runs."
    header = f"{comparison.fixture_id} version {comparison.fixture_version}"
    return "\n\n".join([header, *(_run_block(run) for run in comparison.runs)])


def _run_block(run: ComparedRun) -> str:
    lines = [
        f"{run.model} ({run.config_id})  {run.status}  {run.eval_id}",
        f"workflow {run.workflow_version}  prompt {run.base_prompt_hash[:12]}",
        "checks:",
    ]
    for check in run.checks:
        where = "" if check.after_message is None else f" after {check.after_message}"
        detail = f"  {check.detail}" if check.detail else ""
        lines.append(f"  {check.status}  {check.name}{where}{detail}")
    lines.append("probes:")
    if not run.probes:
        lines.append("  none")
    for probe in run.probes:
        detail = f"  {probe.detail}" if probe.detail else ""
        lines.append(f"  {probe.status}  {probe.name}  {probe.model}{detail}")
    lines.append("scores:")
    if not run.scores:
        lines.append("  none")
    for score in run.scores:
        value = "declined" if score.value is None else str(score.value)
        lines.append(
            f"  {score.dimension}  {value}  {score.judge_model or score.source}"
            f"  {score.note}"
        )
    if run.spreads:
        lines.append("spread:")
        for spread in run.spreads:
            mark = "  read this" if spread.spread else ""
            lines.append(
                f"  {spread.dimension}  median {spread.median:g}"
                f"  {spread.low}–{spread.high}{mark}"
            )
    if run.judge_error:
        lines.append(f"judge error: {run.judge_error}")
    lines.append(
        "usage: "
        + _usage_line("writer", None if run.usage is None else run.usage.total)
    )
    lines.append("usage: " + _usage_line("probe", run.probe_usage))
    lines.append("usage: " + _usage_line("judge", run.judge_usage))
    if run.tool_summary is not None:
        summary = run.tool_summary
        lines.append(
            "tools: "
            f"{summary.tool_calls} calls, {summary.errors} errors, "
            f"{summary.messages_without_tool_calls} messages with no tool call"
        )
    return "\n".join(lines)


def _usage_line(label: str, step: UsageStep | None) -> str:
    if step is None or step.call_count == 0:
        return f"{label}  no calls"
    cost = "not priced" if step.cost_usd is None else f"${step.cost_usd:.4f}"
    return (
        f"{label}  {step.call_count} calls  "
        f"in {step.input_tokens}  out {step.output_tokens}  {cost}"
    )


async def side_steps(
    log: CallLogStore, user_id: str, run: Run
) -> tuple[UsageStep | None, UsageStep | None]:
    """Probe and judge usage for one run, read from the calls those rows cite."""
    probe_ids = [call_id for probe in run.probes for call_id in probe.call_ids]
    judge_ids = [
        call_id
        for score in run.scores
        if score.source == "judge"
        for call_id in score.judge_call_ids
    ]
    probe_calls = await _models(log, user_id, probe_ids)
    judge_calls = await _models(log, user_id, judge_ids)
    probe = (
        None if not probe_calls else writer_usage(probe_calls, run.price_snapshot).total
    )
    judge = (
        None if not judge_calls else writer_usage(judge_calls, run.price_snapshot).total
    )
    return probe, judge


async def attach_side_usage(
    log: CallLogStore, user_id: str, runs: list[Run]
) -> Comparison:
    """Line the runs up and fill probe and judge usage from the call log."""
    compared = compare(runs)
    filled: list[ComparedRun] = []
    for run, view in zip(runs, compared.runs, strict=True):
        probe_ids = [call_id for probe in run.probes for call_id in probe.call_ids]
        judge_ids = [
            call_id
            for score in run.scores
            if score.source == "judge"
            for call_id in score.judge_call_ids
        ]
        filled.append(
            with_side_usage(
                view,
                probe_calls=await _models(log, user_id, probe_ids),
                judge_calls=await _models(log, user_id, judge_ids),
                prices=run.price_snapshot,
            )
        )
    return compared.model_copy(update={"runs": filled})


async def _models(
    log: CallLogStore, user_id: str, call_ids: list[str]
) -> list[ModelCallRecord]:
    found: list[ModelCallRecord] = []
    seen: set[str] = set()
    for call_id in call_ids:
        if call_id in seen:
            continue
        seen.add(call_id)
        record = await log.aget(user_id, call_id)
        if isinstance(record, ModelCallRecord):
            found.append(record)
    return found
