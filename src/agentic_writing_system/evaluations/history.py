"""A reading of finished runs. Not a stored aggregate."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.evaluations.comparison import (
    DimensionMedian,
    dimension_medians,
)
from agentic_writing_system.evaluations.models import Run

_FORBID = ConfigDict(extra="forbid")


class HistoryPoint(BaseModel):
    """One finished run, as the history series shows it."""

    model_config = _FORBID

    eval_id: str = Field(description="The run this point was read from.")
    finished_at: datetime = Field(description="When the run's status left running.")
    fixture_id: str = Field(description="The fixture the run executed.")
    fixture_version: int = Field(description="The fixture version the run executed.")
    checks_passed: int = Field(description="How many checks passed.")
    checks_total: int = Field(description="How many checks the run recorded.")
    duration_ms: int | None = Field(description="Wall clock from start to finish.")
    cost_usd: float | None = Field(
        description=(
            "The writer total in USD. Empty when the run could not price it, "
            "which is not a zero."
        )
    )
    dimensions: list[DimensionMedian] = Field(
        description=(
            "Each judge dimension as the median across the judge models on "
            "this run. A dimension no judge scored is absent."
        )
    )


def history_points(runs: list[Run]) -> list[HistoryPoint]:
    """Finished runs, newest finish first. A run still running is not a point."""
    points: list[HistoryPoint] = []
    for run in runs:
        if run.status == "running" or run.finished_at is None:
            continue
        cost = None if run.usage is None else run.usage.total.cost_usd
        points.append(
            HistoryPoint(
                eval_id=run.eval_id,
                finished_at=run.finished_at,
                fixture_id=run.fixture_id,
                fixture_version=run.fixture_version,
                checks_passed=sum(1 for check in run.checks if check.status == "pass"),
                checks_total=len(run.checks),
                duration_ms=run.duration_ms,
                cost_usd=cost,
                dimensions=dimension_medians(run.scores),
            )
        )
    points.sort(key=lambda point: point.finished_at, reverse=True)
    return points
