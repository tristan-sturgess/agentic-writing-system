"""Fixture, run, check, probe, and score records.

A fixture version is immutable. A run copies the version it executed. The
bible copies are story documents. Prompts stay in the call log.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agentic_writing_system.story_bible.records import StoryDocument

_FORBID = ConfigDict(extra="forbid")

JudgeTarget = Literal["arc", "bible", "prose"]
RunStatus = Literal["running", "success", "error", "cancelled"]
BatchStatus = Literal["running", "finished", "cancelled"]
CheckStatus = Literal["pass", "fail"]
ScoreSource = Literal["judge", "human"]
IssueSeverity = Literal["minor", "major", "critical"]


class Expectation(BaseModel):
    """One deterministic predicate, optionally after one message.

    Exactly one predicate is set. ``property_containing`` also names the
    entity the property belongs to.
    """

    model_config = _FORBID

    after_message: int | None = Field(
        default=None,
        ge=1,
        description="The 1-based message this predicate follows. Empty means the last.",
    )
    entity_named: str | None = Field(
        default=None, description="A normalized entity name that must exist."
    )
    min_entities: int | None = Field(
        default=None, ge=0, description="The least number of entities."
    )
    min_assertions: int | None = Field(
        default=None, ge=0, description="The least number of assertions."
    )
    min_events: int | None = Field(
        default=None, ge=0, description="The least number of events."
    )
    min_arcs: int | None = Field(
        default=None, ge=0, description="The least number of arcs."
    )
    min_units: int | None = Field(
        default=None, ge=0, description="The least number of Narrative Units."
    )
    leaf_depicts: str | None = Field(
        default=None,
        description=(
            "A name or title a leaf's subject must match, after normalization."
        ),
    )
    unit_brief_containing: str | None = Field(
        default=None,
        description=("A phrase some unit's brief must contain, after normalization."),
    )
    assertion_linking: list[str] | None = Field(
        default=None,
        description="Entity names one assertion must include, after normalization.",
    )
    property_entity: str | None = Field(
        default=None,
        description="The entity that owns the property, with property_containing.",
    )
    property_containing: str | None = Field(
        default=None,
        description=(
            "A phrase the property's statement must contain, after normalization."
        ),
    )
    event_titled: str | None = Field(
        default=None, description="A normalized event title that must exist."
    )
    arc_titled: str | None = Field(
        default=None, description="A normalized arc title that must exist."
    )

    @model_validator(mode="after")
    def one_predicate(self) -> Expectation:
        flags = [
            self.entity_named is not None,
            self.min_entities is not None,
            self.min_assertions is not None,
            self.min_events is not None,
            self.min_arcs is not None,
            self.min_units is not None,
            self.leaf_depicts is not None,
            self.unit_brief_containing is not None,
            self.assertion_linking is not None,
            self.property_containing is not None,
            self.event_titled is not None,
            self.arc_titled is not None,
        ]
        if sum(flags) != 1:
            msg = "an expectation sets exactly one predicate"
            raise ValueError(msg)
        if self.property_containing is not None and not self.property_entity:
            msg = "property_containing names the entity"
            raise ValueError(msg)
        if self.property_containing is None and self.property_entity is not None:
            msg = "property_entity is only set with property_containing"
            raise ValueError(msg)
        if self.assertion_linking is not None and len(self.assertion_linking) < 2:
            msg = "assertion_linking names at least two entities"
            raise ValueError(msg)
        return self


class ProbeQuestion(BaseModel):
    """A presence question. The probe answers it from an extract, not the bible."""

    model_config = _FORBID

    name: str = Field(min_length=1, description="The name results line up on.")
    question: str = Field(
        min_length=1, description="The question, answered from the extract."
    )
    after_message: int | None = Field(
        default=None,
        ge=1,
        description="The 1-based message this question follows. Empty means the last.",
    )


def _require_messages(workflow: str, messages: list[str]) -> None:
    if workflow == "scene":
        if messages:
            msg = "a scene fixture sends no messages"
            raise ValueError(msg)
        return
    if not messages:
        msg = "the fixture sends at least one message"
        raise ValueError(msg)


class Fixture(BaseModel):
    """One immutable version of a task."""

    model_config = _FORBID

    fixture_id: str = Field(description="Stable id. The file name, without .json.")
    version: int = Field(
        ge=1, description="The immutable version. A changed task is a new one."
    )
    user_id: str = Field(description="The user who owns this version.")
    title: str = Field(description="A short name for the task.")
    note: str = Field(default="", description="Why this task is in the suite.")
    workflow: str = Field(description="The workflow: chat, narrative, or scene.")
    judge_targets: list[JudgeTarget] = Field(
        default_factory=list,
        description="Which rubrics run. The first suite names bible only.",
    )
    starting_document: StoryDocument | None = Field(
        default=None,
        description="The bible the run starts from. Empty means a new empty story.",
    )
    messages: list[str] = Field(
        description=(
            "The user messages, in order. Empty for a scene fixture, which sends none."
        ),
    )
    expectations: list[Expectation] = Field(
        default_factory=list,
        description="Deterministic predicates. They call no model.",
    )
    probes: list[ProbeQuestion] = Field(
        default_factory=list, description="Presence questions. Empty means no probe."
    )

    @model_validator(mode="after")
    def messages_match_the_workflow(self) -> Fixture:
        _require_messages(self.workflow, self.messages)
        return self


class FixtureDraft(BaseModel):
    """The body of a new fixture version. The store assigns the version."""

    model_config = _FORBID

    title: str = Field(min_length=1, description="A short name for the task.")
    note: str = Field(default="", description="Why this task is in the suite.")
    workflow: str = Field(
        default="chat",
        description="The workflow: chat, narrative, or scene.",
    )
    judge_targets: list[JudgeTarget] = Field(
        default_factory=list,
        description="Which rubrics run. The first suite names bible only.",
    )
    starting_document: StoryDocument | None = Field(
        default=None,
        description="The bible the run starts from. Empty means a new empty story.",
    )
    messages: list[str] = Field(
        description=(
            "The user messages, in order. Empty for a scene fixture, which sends none."
        ),
    )
    expectations: list[Expectation] = Field(
        default_factory=list,
        description="Deterministic predicates. They call no model.",
    )
    probes: list[ProbeQuestion] = Field(
        default_factory=list, description="Presence questions. Empty means no probe."
    )

    @model_validator(mode="after")
    def messages_match_the_workflow(self) -> FixtureDraft:
        _require_messages(self.workflow, self.messages)
        return self

    def same_task(self, fixture: Fixture) -> bool:
        """Whether this draft is the same task as an existing version."""
        return self.model_dump() == _task(fixture)


def _task(fixture: Fixture) -> dict[str, object]:
    return FixtureDraft.model_validate(
        fixture.model_dump(exclude={"fixture_id", "version", "user_id"})
    ).model_dump()


class Check(BaseModel):
    """One deterministic pass or fail. A check calls no model."""

    model_config = _FORBID

    check_id: str = Field(description="Id of this check row.")
    name: str = Field(description="The check name, including the predicate's argument.")
    after_message: int | None = Field(
        default=None,
        description="The message this check follows. Empty for a structural check.",
    )
    status: CheckStatus = Field(
        description="pass or fail. A fail does not change the run status."
    )
    detail: str = Field(default="", description="Why it failed. Empty on a pass.")


class ProbeResult(BaseModel):
    """One presence answer. Stored beside the checks, not inside them."""

    model_config = _FORBID

    probe_id: str = Field(description="Id of this probe result.")
    name: str = Field(description="The question name results line up on.")
    after_message: int | None = Field(
        default=None,
        description="The message this question follows. Empty means the last.",
    )
    status: CheckStatus = Field(
        description="pass or fail. A probe calls a model, so it is not a check."
    )
    detail: str = Field(
        default="", description="The reason, naming a line of the extract."
    )
    config_id: str = Field(description="The probe config that answered.")
    model: str = Field(description="The model id that answered.")
    call_ids: list[str] = Field(
        default_factory=list,
        description="The probe's model calls. They join the cited set.",
    )


class ScoreIssue(BaseModel):
    """One problem a judge reading found on one dimension."""

    model_config = _FORBID

    quote: str = Field(
        description=(
            "A passage copied exactly from the prose. Empty when the issue is "
            "something missing."
        )
    )
    problem: str = Field(description="What is wrong, on this dimension.")
    severity: IssueSeverity = Field(
        description="minor, major, or critical, as the rubric defines them."
    )


class Score(BaseModel):
    """One dimension of one judge, or a person's score on that dimension."""

    model_config = _FORBID

    score_id: str = Field(description="Id of this score row.")
    target: JudgeTarget = Field(
        description="bible, arc, or prose. The first suite scores bible."
    )
    subject: str = Field(
        default="",
        description="The record the score is about. Empty for the whole bible.",
    )
    dimension: str = Field(description="One rubric dimension. Scores are not averaged.")
    rubric_id: str = Field(description="Which rubric. bible for the first suite.")
    rubric_version: str = Field(
        description="The rubric version that defined this score."
    )
    value: int | None = Field(
        default=None,
        ge=1,
        le=5,
        description="1 to 5. Empty only when a person declined.",
    )
    source: ScoreSource = Field(description="judge or human.")
    note: str = Field(
        default="", description="The reason, naming a feature of the artifact."
    )
    judge_call_ids: list[str] = Field(
        default_factory=list,
        description="The judge's model calls. Empty for a human score.",
    )
    judge_model: str = Field(
        default="",
        description="The model that wrote the score. Empty for a human score.",
    )
    issues: list[ScoreIssue] = Field(
        default_factory=list,
        description=(
            "The issues the judge listed, when the rubric scores from issues. "
            "Empty otherwise, and for a human score."
        ),
    )


class UsageStep(BaseModel):
    """Token sums and cost for one node, or for the writer total."""

    model_config = _FORBID

    node_id: str = Field(description="The node, or total for the sum.")
    call_count: int = Field(
        default=0, description="How many model calls this step counts."
    )
    input_tokens: int | None = Field(
        default=None, description="Input tokens. Empty when unknown."
    )
    output_tokens: int | None = Field(
        default=None, description="Output tokens. Empty when unknown."
    )
    reasoning_tokens: int | None = Field(
        default=None,
        description="Reasoning tokens, counted inside output when the provider does.",
    )
    cached_input_tokens: int | None = Field(
        default=None, description="Cached input tokens. Empty when unknown."
    )
    total_tokens: int | None = Field(
        default=None, description="Total tokens. Empty when unknown."
    )
    duration_ms: int | None = Field(
        default=None, description="Sum of the calls' durations."
    )
    cost_usd: float | None = Field(
        default=None,
        description="USD from the price snapshot. Empty when the model was not priced.",
    )


class Usage(BaseModel):
    """The writer run's usage. Probe and judge calls are not steps of it."""

    model_config = _FORBID

    steps: list[UsageStep] = Field(
        default_factory=list, description="One step per node in the writer run."
    )
    total: UsageStep = Field(
        description="The writer run's tokens and cost. Probe and judge are not in it."
    )


class PriceEntry(BaseModel):
    """USD per million tokens for one model, on the day the runner read it."""

    model_config = _FORBID

    model: str = Field(description="The model id this price is for.")
    input_per_million: float | None = Field(
        default=None, description="USD per million input tokens."
    )
    output_per_million: float | None = Field(
        default=None, description="USD per million output tokens."
    )
    cached_input_per_million: float | None = Field(
        default=None, description="USD per million cached input tokens."
    )
    as_of: str = Field(default="", description="When the runner read this price.")


class ToolSummary(BaseModel):
    """Counts from the tool records. Not a score, and not a failing check."""

    model_config = _FORBID

    tool_calls: int = Field(default=0, description="How many tool calls the run made.")
    errors: int = Field(
        default=0,
        description=(
            "How many tool results were errors, including ones later corrected."
        ),
    )
    messages_without_tool_calls: int = Field(
        default=0, description="Fixture messages whose turn made no tool call."
    )


class Run(BaseModel):
    """One execution of one fixture version."""

    model_config = _FORBID

    eval_id: str = Field(description="Id of this run.")
    user_id: str = Field(description="The user who launched the run.")
    status: RunStatus = Field(description="running, success, error, or cancelled.")
    fixture_id: str = Field(description="The fixture this run executed.")
    fixture_version: int = Field(description="The fixture version this run executed.")
    fixture_messages: list[str] = Field(
        description="The messages, copied from the fixture version."
    )
    starting_document: StoryDocument | None = Field(
        default=None,
        description="The bible the run started from, copied from the fixture.",
    )
    workflow: str = Field(description="The workflow adapter. chat for this slice.")
    workflow_version: str = Field(
        description="The workflow version declared beside the base prompt."
    )
    base_prompt_hash: str = Field(description="SHA-256 of the base prompt.")
    config_id: str = Field(
        description="The writer config. Naming one does not change the saved selection."
    )
    model: str = Field(description="The writer model id.")
    temperature: float | None = Field(
        default=None,
        description="The writer temperature. Empty means the provider default.",
    )
    max_tokens: int | None = Field(
        default=None, description="The writer output cap. Empty means no cap."
    )
    reasoning_effort: str = Field(
        default="",
        description="The writer reasoning effort. Empty means none was sent.",
    )
    prefix_hash: str = Field(
        description=(
            "SHA-256 of the prefix. The hash of an empty string when there is none."
        )
    )
    story_id: str = Field(
        description="The story created for this run. Removed when the run finishes."
    )
    thread_id: str = Field(description="The conversation the messages were sent on.")
    workflow_run_id: str = Field(
        description="The id on the writer calls. Probe and judge use their own."
    )
    bible_before: StoryDocument = Field(
        description="The bible before the first message."
    )
    bible_after: StoryDocument | None = Field(
        default=None, description="The bible after the last message that was sent."
    )
    workflow_call_ids: list[str] = Field(
        default_factory=list, description="The writer run's model-call ids."
    )
    usage: Usage | None = Field(
        default=None, description="Writer usage. Probe and judge are not in it."
    )
    price_snapshot: list[PriceEntry] = Field(
        default_factory=list,
        description="Prices read for this run. Empty when none were available.",
    )
    tool_summary: ToolSummary | None = Field(
        default=None, description="Tool counts. Not a score, and not a failing check."
    )
    checks: list[Check] = Field(
        default_factory=list,
        description="Deterministic checks. A check calls no model.",
    )
    probes: list[ProbeResult] = Field(
        default_factory=list, description="Presence answers, stored beside the checks."
    )
    scores: list[Score] = Field(
        default_factory=list, description="Judge and human scores. No stored aggregate."
    )
    instance_id: str = Field(description="The process that started the run.")
    started_at: datetime = Field(description="When the run row was written.")
    finished_at: datetime | None = Field(
        default=None, description="When the status left running."
    )
    duration_ms: int | None = Field(
        default=None, description="How long the run took, once it finished."
    )
    error: str = Field(
        default="", description="The exception text when status is error."
    )
    judge_error: str = Field(
        default="",
        description="Why a judge call failed. Empty when the judge returned scores.",
    )
    stop_requested: bool = Field(
        default=False,
        description=("Stop was asked. Cancelled is written when the turn ends."),
    )
    comment: str = Field(
        default="",
        description=(
            "Text the launch sent. Empty when the launch sent none. "
            "The service does not read a diff."
        ),
    )
    base_commit: str = Field(
        default="",
        description=(
            "The commit the launch sent. Empty when the launch sent none. "
            "The stored value is that string."
        ),
    )
    batch_id: str = Field(
        default="",
        description="The batch this run belongs to. Empty on a single-fixture run.",
    )


class RunFilters(BaseModel):
    """Equality filters for a run list. A field left unset is not applied."""

    model_config = _FORBID

    fixture_id: str | None = None
    fixture_version: int | None = None
    workflow_version: str | None = None
    model: str | None = None


class SetMember(BaseModel):
    """One fixture in a set. Membership stores no version."""

    model_config = _FORBID

    fixture_id: str = Field(
        description="The fixture. A launch uses its latest version."
    )
    position: int = Field(
        ge=0, description="The place in the set. Removing a member closes the gap."
    )


class FixtureSet(BaseModel):
    """The user's named, ordered list of fixtures. It does not own them."""

    model_config = _FORBID

    set_id: str = Field(description="Stable id.")
    user_id: str = Field(description="Owner.")
    title: str = Field(description="Name shown in the list.")
    note: str = Field(default="", description="What this set is for.")
    members: list[SetMember] = Field(
        default_factory=list, description="Members in position order."
    )


class Batch(BaseModel):
    """One set launch or run-all. A single-fixture run is not a batch."""

    model_config = _FORBID

    batch_id: str = Field(description="This batch's key.")
    user_id: str = Field(description="The user who launched the batch.")
    set_id: str = Field(
        default="",
        description="The set, when the launch was a set. Empty on a run-all.",
    )
    fixture_ids: list[str] = Field(
        description="The ordered fixture ids the launch started with."
    )
    comment: str = Field(
        default="", description="Shared by every run. Empty when the launch sent none."
    )
    base_commit: str = Field(
        default="",
        description="Shared by every run. The string the launch sent, or empty.",
    )
    config_id: str = Field(
        default="",
        description=(
            "Writer config the launch named. Empty uses the node's registry default."
        ),
    )
    judge_config_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Judge configs the launch named. Empty uses the node's registry default."
        ),
    )
    probe_config_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Probe configs the launch named. Empty uses the node's registry default."
        ),
    )
    outline_config_id: str = Field(
        default="",
        description=(
            "Outline config a scene launch named. Empty uses the node's registry "
            "default. A chat or narrative launch that names one is refused."
        ),
    )
    critique_config_id: str = Field(
        default="",
        description=(
            "Critique config a scene launch named. Empty uses the node's registry "
            "default. A chat or narrative launch that names one is refused."
        ),
    )
    rewrite_config_id: str = Field(
        default="",
        description=(
            "Rewrite config a scene launch named. Empty uses the node's registry "
            "default. A chat or narrative launch that names one is refused."
        ),
    )
    status: BatchStatus = Field(
        description="running, then finished or cancelled. A dead process stays running."
    )
    next_index: int = Field(
        ge=0,
        description=(
            "Index in fixture_ids of the fixture that is running or will run next."
        ),
    )
    instance_id: str = Field(
        description="The process that started the batch. The interrupted rule reads it."
    )
    started_at: datetime = Field(description="When the batch row was written.")
