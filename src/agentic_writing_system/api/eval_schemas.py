"""Request and response bodies for fixtures and runs.

The records themselves are the evaluation models. `interrupted` is derived
from the heartbeat and is not stored.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.evaluations.comparison import Comparison
from agentic_writing_system.evaluations.models import (
    Fixture,
    FixtureDraft,
    JudgeTarget,
    Run,
)

_FORBID = ConfigDict(extra="forbid")


class FixtureList(BaseModel):
    """Every version the acting user owns."""

    model_config = _FORBID

    fixtures: list[Fixture] = Field(description="Every version the acting user owns.")


class FixtureVersions(BaseModel):
    """Every version of one fixture, newest first."""

    model_config = _FORBID

    versions: list[Fixture] = Field(
        description="Every version of one fixture, newest first."
    )


class LaunchRun(BaseModel):
    """What a launch names. A config id does not change the saved selection."""

    model_config = _FORBID

    fixture_id: str = Field(min_length=1, description="The fixture to run.")
    fixture_version: int = Field(ge=1, description="The fixture version to run.")
    workflow: str = Field(default="chat", description="Must be the fixture's workflow.")
    config_id: str | None = Field(
        default=None,
        description=(
            "Writer config. Empty uses the saved selection, which is not changed."
        ),
    )
    judge_config_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Judge configs. Empty uses the saved selection. Each writes its own scores."
        ),
    )
    probe_config_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Probe configs. Empty uses the saved selection. Each answers on its own."
        ),
    )


class RunView(Run):
    """A run plus whether its process is gone."""

    interrupted: bool = Field(
        default=False,
        description=(
            "True when status is running and this run's process has no "
            "heartbeat in the last 90 seconds. Derived on read."
        ),
    )


class RunList(BaseModel):
    """Runs, newest first."""

    model_config = _FORBID

    runs: list[RunView] = Field(description="Runs, newest first.")


class HumanScore(BaseModel):
    """A person's score on one dimension of a finished run."""

    model_config = _FORBID

    target: JudgeTarget = Field(default="bible", description="bible, arc, or prose.")
    dimension: str = Field(min_length=1, description="The dimension this score is for.")
    rubric_id: str = Field(default="bible", description="Which rubric.")
    rubric_version: str = Field(default="1", description="The rubric version.")
    value: int | None = Field(
        default=None, ge=1, le=5, description="1 to 5. Empty when the person declined."
    )
    note: str = Field(default="", description="Why. A human score may leave it empty.")


def run_view(run: Run, *, interrupted: bool) -> RunView:
    """The API row. `interrupted` is derived, not stored."""
    return RunView.model_validate({**run.model_dump(), "interrupted": interrupted})


# Re-exported so the routes can name them in one place.
__all__ = [
    "Comparison",
    "FixtureDraft",
    "FixtureList",
    "FixtureVersions",
    "HumanScore",
    "LaunchRun",
    "RunList",
    "RunView",
    "run_view",
]
