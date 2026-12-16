"""Line up runs of one fixture version. A median is a reading, not a record."""

from __future__ import annotations

import statistics
from collections import defaultdict

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.call_log.records import ModelCallRecord
from agentic_writing_system.evaluations.models import (
    Check,
    JudgeTarget,
    PriceEntry,
    ProbeResult,
    Run,
    Score,
    ToolSummary,
    Usage,
    UsageStep,
)
from agentic_writing_system.evaluations.usage import writer_usage

_FORBID = ConfigDict(extra="forbid")


class DimensionSpread(BaseModel):
    """The median and range of one dimension across the judge models of one run."""

    model_config = _FORBID

    target: str = Field(description="bible, arc, or prose.")
    dimension: str = Field(description="The dimension the models scored.")
    rubric_version: str = Field(description="The rubric version the scores share.")
    median: float = Field(
        description="The median of the models' scores. Not stored on the run."
    )
    low: int = Field(description="The lowest score.")
    high: int = Field(description="The highest score.")
    spread: bool = Field(
        description=(
            "True when high minus low is wider than 1. A spread to read, not a winner."
        )
    )


class ComparedRun(BaseModel):
    """One run, as the comparison shows it."""

    model_config = _FORBID

    eval_id: str = Field(description="Id of this run.")
    status: str = Field(description="running, success, error, or cancelled.")
    interrupted: bool = Field(
        default=False,
        description=(
            "True when status is running and this run's process has no "
            "heartbeat in the last 90 seconds. Derived on read."
        ),
    )
    workflow_version: str = Field(
        description="The workflow version declared beside the base prompt."
    )
    base_prompt_hash: str = Field(description="SHA-256 of the base prompt.")
    config_id: str = Field(description="The writer config.")
    model: str = Field(description="The writer model id.")
    temperature: float | None = Field(
        description="The writer temperature. Empty means the provider default."
    )
    max_tokens: int | None = Field(
        description="The writer output cap. Empty means no cap."
    )
    reasoning_effort: str = Field(
        description="The writer reasoning effort. Empty means none was sent."
    )
    prefix_hash: str = Field(description="SHA-256 of the prefix.")
    comment: str = Field(
        description="Text the launch sent. Empty when the launch sent none."
    )
    base_commit: str = Field(
        description="The commit the launch sent. Empty when the launch sent none."
    )
    checks: list[Check] = Field(description="Deterministic checks.")
    probes: list[ProbeResult] = Field(description="Presence answers.")
    tool_summary: ToolSummary | None = Field(description="Tool counts. Not a score.")
    scores: list[Score] = Field(
        description="Each judge's scores, and any human scores."
    )
    spreads: list[DimensionSpread] = Field(
        description=(
            "Median and range, when more than one judge model scored a dimension."
        )
    )
    usage: Usage | None = Field(
        description="Writer usage. Probe and judge are not in it."
    )
    probe_usage: UsageStep | None = Field(
        default=None, description="The probe calls' tokens and cost, on their own line."
    )
    judge_usage: UsageStep | None = Field(
        default=None, description="The judge calls' tokens and cost, on their own line."
    )
    judge_error: str = Field(
        description="Why a judge call failed. Empty when scores were returned."
    )
    story_id: str = Field(
        description="The story created for this run. Removed when the run finishes."
    )
    bible_before: dict[str, object] = Field(
        description="The bible before the first message."
    )
    bible_after: dict[str, object] | None = Field(
        description="The bible after the last message that was sent."
    )


class Comparison(BaseModel):
    """The runs of one fixture version, newest first."""

    model_config = _FORBID

    fixture_id: str = Field(description="The fixture these runs share.")
    fixture_version: int = Field(description="The fixture version these runs share.")
    runs: list[ComparedRun] = Field(
        default_factory=list, description="The runs of this version, newest first."
    )


def compare(runs: list[Run]) -> Comparison:
    """Line the runs up. An empty list has no fixture to name."""
    if not runs:
        return Comparison(fixture_id="", fixture_version=0, runs=[])
    first = runs[0]
    return Comparison(
        fixture_id=first.fixture_id,
        fixture_version=first.fixture_version,
        runs=[_one(run) for run in runs],
    )


def _one(run: Run) -> ComparedRun:
    return ComparedRun(
        eval_id=run.eval_id,
        status=run.status,
        workflow_version=run.workflow_version,
        base_prompt_hash=run.base_prompt_hash,
        config_id=run.config_id,
        model=run.model,
        temperature=run.temperature,
        max_tokens=run.max_tokens,
        reasoning_effort=run.reasoning_effort,
        prefix_hash=run.prefix_hash,
        comment=run.comment,
        base_commit=run.base_commit,
        checks=list(run.checks),
        probes=list(run.probes),
        tool_summary=run.tool_summary,
        scores=list(run.scores),
        spreads=spreads(run.scores),
        usage=run.usage,
        judge_error=run.judge_error,
        story_id=run.story_id,
        bible_before=run.bible_before.model_dump(mode="json"),
        bible_after=(
            None if run.bible_after is None else run.bible_after.model_dump(mode="json")
        ),
    )


class DimensionMedian(BaseModel):
    """The median of one dimension across the judge models of one run.

    One judge's score is that median. A dimension no judge scored is absent.
    """

    model_config = _FORBID

    target: str = Field(description="bible, arc, or prose.")
    subject: str = Field(
        description="The record the scores are about. Empty for the whole artifact."
    )
    dimension: str = Field(description="The dimension the models scored.")
    rubric_version: str = Field(description="The rubric version the scores share.")
    median: float = Field(
        description="The median of the judge scores. Not stored on the run."
    )


def dimension_medians(scores: list[Score]) -> list[DimensionMedian]:
    """Median per dimension. The same grouping and median the comparison uses.

    A single judge's score is the median. A dimension with no judge score is
    left out. A declined score is not a zero.
    """
    grouped: dict[tuple[JudgeTarget, str, str, str], list[int]] = defaultdict(list)
    for score in scores:
        if score.source != "judge" or score.value is None:
            continue
        key = (score.target, score.subject, score.dimension, score.rubric_version)
        grouped[key].append(score.value)
    result: list[DimensionMedian] = []
    for key, values in grouped.items():
        target, subject, dimension, rubric_version = key
        result.append(
            DimensionMedian(
                target=target,
                subject=subject,
                dimension=dimension,
                rubric_version=rubric_version,
                median=float(statistics.median(values)),
            )
        )
    result.sort(
        key=lambda item: (
            item.target,
            item.subject,
            item.dimension,
            item.rubric_version,
        )
    )
    return result


def spreads(scores: list[Score]) -> list[DimensionSpread]:
    """Median and range per dimension, only when more than one judge model scored it.

    A range wider than 1 is a spread to read. It is not a winner.
    """
    grouped: dict[tuple[JudgeTarget, str, str, str], list[int]] = defaultdict(list)
    models: dict[tuple[JudgeTarget, str, str, str], set[str]] = defaultdict(set)
    for score in scores:
        if score.source != "judge" or score.value is None:
            continue
        key = (score.target, score.subject, score.dimension, score.rubric_version)
        grouped[key].append(score.value)
        models[key].add(score.judge_model)
    result: list[DimensionSpread] = []
    for key, values in grouped.items():
        if len(models[key]) < 2:
            continue
        low = min(values)
        high = max(values)
        target, _subject, dimension, rubric_version = key
        result.append(
            DimensionSpread(
                target=target,
                dimension=dimension,
                rubric_version=rubric_version,
                median=float(statistics.median(values)),
                low=low,
                high=high,
                spread=high - low > 1,
            )
        )
    return result


def with_side_usage(
    compared: ComparedRun,
    *,
    probe_calls: list[ModelCallRecord],
    judge_calls: list[ModelCallRecord],
    prices: list[PriceEntry],
) -> ComparedRun:
    """Writer usage stays as stored. Probe and judge cost are read beside it."""
    return compared.model_copy(
        update={
            "probe_usage": (
                None if not probe_calls else writer_usage(probe_calls, prices).total
            ),
            "judge_usage": (
                None if not judge_calls else writer_usage(judge_calls, prices).total
            ),
        }
    )
