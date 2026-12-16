"""Request and response bodies for fixtures and runs.

The records themselves are the evaluation models. `interrupted` is derived
from the heartbeat and is not stored.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.evaluations.comparison import Comparison
from agentic_writing_system.evaluations.history import HistoryPoint
from agentic_writing_system.evaluations.models import (
    Batch,
    Check,
    Fixture,
    FixtureDraft,
    FixtureSet,
    JudgeTarget,
    ProbeResult,
    Run,
    Score,
    ToolSummary,
    Usage,
    UsageStep,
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
            "Writer config. Empty uses the node's registry default. Naming one "
            "does not change the saved selection."
        ),
    )
    judge_config_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Judge configs. Empty uses the node's registry default. Each writes "
            "its own scores."
        ),
    )
    probe_config_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Probe configs. Empty uses the node's registry default. Each answers "
            "on its own."
        ),
    )
    outline_config_id: str | None = Field(
        default=None,
        description=(
            "Outline config for a scene run. Empty uses the node's registry "
            "default. A chat or narrative launch that names one is refused."
        ),
    )
    critique_config_id: str | None = Field(
        default=None,
        description=(
            "Critique config for a scene run. Empty uses the node's registry "
            "default. A chat or narrative launch that names one is refused."
        ),
    )
    rewrite_config_id: str | None = Field(
        default=None,
        description=(
            "Rewrite config for a scene run. Empty uses the node's registry "
            "default. A chat or narrative launch that names one is refused."
        ),
    )
    comment: str = Field(
        default="",
        description=(
            "Text stored on the run. Empty when omitted. The service does not "
            "read a diff."
        ),
    )
    base_commit: str = Field(
        default="",
        description=(
            "The commit stored on the run. Empty when omitted. The service "
            "stores this string and does not read git for the launch."
        ),
    )


class CreateSet(BaseModel):
    """A new named list of fixtures."""

    model_config = _FORBID

    title: str = Field(min_length=1, description="Name shown in the list.")
    note: str = Field(default="", description="What this set is for.")


class RenameSet(BaseModel):
    """A new title and note. Both replace what the set stored."""

    model_config = _FORBID

    title: str = Field(min_length=1, description="Name shown in the list.")
    note: str = Field(
        default="", description="What this set is for. Omitted clears the note."
    )


class AddMember(BaseModel):
    """A fixture to append. Membership stores the id, not a version."""

    model_config = _FORBID

    fixture_id: str = Field(min_length=1, description="A fixture the user has.")


class FixtureSetList(BaseModel):
    """The acting user's sets."""

    model_config = _FORBID

    sets: list[FixtureSet] = Field(
        description="The acting user's sets, each with its members in order."
    )


class LaunchBatch(BaseModel):
    """A set launch, or a run of every fixture the user has."""

    model_config = _FORBID

    set_id: str | None = Field(
        default=None,
        description=(
            "The set to launch. Empty runs every fixture the user has, in "
            "fixture id order."
        ),
    )
    config_id: str | None = Field(
        default=None,
        description=(
            "Writer config. Empty uses the node's registry default. Naming one "
            "does not change the saved selection."
        ),
    )
    judge_config_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Judge configs. Empty uses the node's registry default. Each writes "
            "its own scores."
        ),
    )
    probe_config_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Probe configs. Empty uses the node's registry default. Each answers "
            "on its own."
        ),
    )
    outline_config_id: str | None = Field(
        default=None,
        description=(
            "Outline config for a scene run. Empty uses the node's registry "
            "default. A chat or narrative launch that names one is refused."
        ),
    )
    critique_config_id: str | None = Field(
        default=None,
        description=(
            "Critique config for a scene run. Empty uses the node's registry "
            "default. A chat or narrative launch that names one is refused."
        ),
    )
    rewrite_config_id: str | None = Field(
        default=None,
        description=(
            "Rewrite config for a scene run. Empty uses the node's registry "
            "default. A chat or narrative launch that names one is refused."
        ),
    )
    comment: str = Field(
        default="",
        description=(
            "Stored on the batch and copied onto every run. Empty when omitted."
        ),
    )
    base_commit: str = Field(
        default="",
        description=(
            "Stored on the batch and copied onto every run. The string sent, or empty."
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


class BatchView(BaseModel):
    """A batch, including which fixture is running and which are waiting."""

    model_config = _FORBID

    batch_id: str = Field(description="This batch's key.")
    set_id: str = Field(
        description="The set, when the launch was a set. Empty on a run-all."
    )
    fixture_ids: list[str] = Field(
        description="The ordered fixture ids the launch started with."
    )
    comment: str = Field(
        description="Shared by every run. Empty when the launch sent none."
    )
    base_commit: str = Field(
        description="Shared by every run. The string the launch sent, or empty."
    )
    config_id: str = Field(
        description=(
            "Writer config the launch named. Empty uses the node's registry default."
        )
    )
    judge_config_ids: list[str] = Field(
        description=(
            "Judge configs the launch named. Empty uses the node's registry default."
        )
    )
    probe_config_ids: list[str] = Field(
        description=(
            "Probe configs the launch named. Empty uses the node's registry default."
        )
    )
    outline_config_id: str = Field(
        description=(
            "Outline config the launch named. Empty uses the node's registry default."
        )
    )
    critique_config_id: str = Field(
        description=(
            "Critique config the launch named. Empty uses the node's registry default."
        )
    )
    rewrite_config_id: str = Field(
        description=(
            "Rewrite config the launch named. Empty uses the node's registry default."
        )
    )
    status: str = Field(description="running, then finished or cancelled.")
    next_index: int = Field(
        description=(
            "Index in fixture_ids of the fixture that is running or will run next."
        )
    )
    running_fixture_id: str | None = Field(
        description=(
            "The fixture at next_index while the batch is running. Empty otherwise."
        )
    )
    waiting_fixture_ids: list[str] = Field(
        description="Fixture ids after the one that is running or will run next."
    )


def batch_view(batch: Batch) -> BatchView:
    """The API batch. Running and waiting are read from the index."""
    running: str | None = None
    waiting: list[str] = []
    if batch.status == "running" and batch.next_index < len(batch.fixture_ids):
        running = batch.fixture_ids[batch.next_index]
        waiting = list(batch.fixture_ids[batch.next_index + 1 :])
    return BatchView(
        batch_id=batch.batch_id,
        set_id=batch.set_id,
        fixture_ids=list(batch.fixture_ids),
        comment=batch.comment,
        base_commit=batch.base_commit,
        config_id=batch.config_id,
        judge_config_ids=list(batch.judge_config_ids),
        probe_config_ids=list(batch.probe_config_ids),
        outline_config_id=batch.outline_config_id,
        critique_config_id=batch.critique_config_id,
        rewrite_config_id=batch.rewrite_config_id,
        status=batch.status,
        next_index=batch.next_index,
        running_fixture_id=running,
        waiting_fixture_ids=waiting,
    )


class ExportUsage(BaseModel):
    """Writer, probe, and judge usage. Probe and judge are not in the writer total."""

    model_config = _FORBID

    writer: Usage | None = Field(description="The writer run's usage.")
    probe: UsageStep | None = Field(
        description="The probe calls' usage. Empty when the run cited none."
    )
    judge: UsageStep | None = Field(
        description="The judge calls' usage. Empty when the run cited none."
    )


class RunExport(BaseModel):
    """One run's stored result, without bible copies or fixture message text."""

    model_config = _FORBID

    eval_id: str = Field(description="Id of this run.")
    fixture_id: str = Field(description="The fixture this run executed.")
    fixture_version: int = Field(description="The fixture version this run executed.")
    workflow: str = Field(description="The workflow. chat, narrative, or scene.")
    workflow_version: str = Field(description="The workflow version string.")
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
    status: str = Field(description="running, success, error, or cancelled.")
    comment: str = Field(description="Text the launch sent. Empty when it sent none.")
    base_commit: str = Field(
        description="The commit the launch sent. Empty when it sent none."
    )
    started_at: datetime = Field(description="When the run row was written.")
    finished_at: datetime | None = Field(
        description="When the status left running. Empty while the run is going."
    )
    duration_ms: int | None = Field(
        description="How long the run took, once it finished."
    )
    checks: list[Check] = Field(description="Deterministic checks.")
    probes: list[ProbeResult] = Field(description="Presence answers.")
    scores: list[Score] = Field(description="Judge and human scores, with their notes.")
    tool_summary: ToolSummary | None = Field(description="Tool counts. Not a score.")
    usage: ExportUsage = Field(
        description="Usage for the writer, the probe, and the judge."
    )


class HistorySeries(BaseModel):
    """Finished runs, newest finish first."""

    model_config = _FORBID

    points: list[HistoryPoint] = Field(
        description=("One point per finished run. A run still running is not a point.")
    )


class BaseCommit(BaseModel):
    """The commit a launch can send. Empty when git could not be read."""

    model_config = _FORBID

    base_commit: str = Field(
        description=(
            "git rev-parse HEAD in the service working directory, or empty "
            "when git fails. A launch stores the string it is sent."
        )
    )


# Re-exported so the routes can name them in one place.
__all__ = [
    "AddMember",
    "BaseCommit",
    "BatchView",
    "Comparison",
    "CreateSet",
    "ExportUsage",
    "FixtureDraft",
    "FixtureSet",
    "FixtureSetList",
    "FixtureList",
    "FixtureVersions",
    "HistorySeries",
    "HumanScore",
    "LaunchBatch",
    "LaunchRun",
    "RenameSet",
    "RunExport",
    "RunList",
    "RunView",
    "batch_view",
    "run_view",
]
