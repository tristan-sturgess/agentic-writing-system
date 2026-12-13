"""Request and response bodies for conversations and turns."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agentic_writing_system.stores.turn_store import EndedBy, Turn, TurnStatus
from agentic_writing_system.story_bible.records import RecordId
from agentic_writing_system.turns.transcript import TranscriptItem

_SENT_WHOLE = ConfigDict(
    extra="forbid", json_schema_serialization_defaults_required=True
)

# A conversation belongs to one agent. The two do not share a thread.
WorkflowName = Literal["chat", "narrative"]
TurnWorkflow = Literal["chat", "narrative", "scene"]


class StartTurn(BaseModel):
    """What the writer sends to start a turn."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(description="What the writer typed. Blank is rejected.")
    record_id: RecordId | None = Field(
        default=None,
        # The id goes into a sentence the model reads, so it is kept short.
        max_length=200,
        description=(
            "The record the writer has selected. Omit it, or send null, when "
            "none is selected. The service writes the note from this id, and "
            "an id the story does not have is still named. An id that is not "
            "a record id is rejected."
        ),
    )

    @model_validator(mode="after")
    def message_is_not_blank(self) -> Self:
        if self.message.strip() == "":
            raise ValueError("message must not be blank")
        return self


class TurnView(BaseModel):
    """One turn row. `interrupted` is derived from the heartbeat, not stored."""

    model_config = _SENT_WHOLE

    turn_id: str = Field(description="The turn's id. The store assigns it.")
    conversation_id: str = Field(description="The conversation this turn is on.")
    story_id: str = Field(description="The story the conversation belongs to.")
    user_id: str = Field(description="The user who started the turn.")
    run_id: str = Field(description="The id of this invoke, shared with the call log.")
    workflow_run_id: str = Field(
        description="The workflow run. Empty for a chat turn, which is the run."
    )
    instance_id: str = Field(description="The process that started the turn.")
    status: TurnStatus = Field(
        description=(
            "running, success, error, or cancelled. What happened, not what was asked."
        )
    )
    interrupted: bool = Field(
        description=(
            "True when status is running and this turn's process has no "
            "heartbeat in the last 90 seconds, or no heartbeat row. False "
            "when the turn is not running. Derived on read; the stored "
            "status stays running."
        )
    )
    stop_requested_at: datetime | None = Field(
        description=(
            "When a stop was requested. Null until then, and on a turn "
            "that was not stopped."
        )
    )
    ended_by: EndedBy | None = Field(
        description=(
            "stop or recursion_limit when the turn was cancelled. Null otherwise."
        )
    )
    started_at: datetime = Field(description="When the turn was started, in UTC.")
    finished_at: datetime | None = Field(
        description="When the turn finished. Null while it is running."
    )
    error: str | None = Field(
        description=(
            "The error, as Type: text, when status is error. Null otherwise. "
            "It never contains an API key."
        )
    )
    workflow: TurnWorkflow = Field(
        description="Which workflow the turn ran. A scene run is scene."
    )
    unit_id: str = Field(
        description="The unit a scene run writes. Empty for a chat turn."
    )


class TurnStarted(BaseModel):
    """The body of a started turn when the client did not ask for the stream."""

    model_config = _SENT_WHOLE

    turn_id: str = Field(
        description="The turn that was started. The same id is in the Turn-Id header."
    )


class RunningTurn(BaseModel):
    """A turn is already running, so this one was not started."""

    model_config = _SENT_WHOLE

    detail: str = Field(description="One sentence saying a turn is already running.")
    turn_id: str = Field(description="The turn that is running.")


class CreateConversation(BaseModel):
    """Which agent the new conversation belongs to."""

    model_config = ConfigDict(extra="forbid")

    workflow: WorkflowName = Field(
        default="chat",
        description=(
            "chat or narrative. Omitted, the conversation is an arc-planning "
            "one, so a client written before the field still starts one."
        ),
    )


class ConversationCreated(BaseModel):
    """A new conversation."""

    model_config = _SENT_WHOLE

    conversation_id: str = Field(
        description="The conversation's id. It is the thread id."
    )
    story_id: str = Field(description="The story the conversation belongs to.")
    workflow: WorkflowName = Field(
        description="The agent this conversation belongs to: chat or narrative."
    )
    created_at: datetime = Field(
        description="When the conversation was created, in UTC."
    )


class ConversationItem(BaseModel):
    """A conversation on a story, and the latest turn on it if it has one."""

    model_config = _SENT_WHOLE

    conversation_id: str = Field(
        description="The conversation's id. It is the thread id."
    )
    workflow: WorkflowName = Field(
        description="The agent this conversation belongs to: chat or narrative."
    )
    created_at: datetime = Field(
        description="When the conversation was created, in UTC."
    )
    turn_id: str | None = Field(
        description="The latest turn's id. Null when the conversation has no turn."
    )
    turn_status: TurnStatus | None = Field(
        description="The latest turn's status. Null when the conversation has no turn."
    )
    interrupted: bool = Field(
        description=(
            "True when the latest turn is running and its process has no "
            "recent heartbeat. False when there is no turn, or the turn is "
            "not running."
        )
    )


class ConversationList(BaseModel):
    """The acting user's conversations on a story, newest first."""

    model_config = _SENT_WHOLE

    conversations: list[ConversationItem] = Field(
        description=(
            "Newest first. Equal creation times break by conversation id, descending."
        )
    )


class ConversationDetail(BaseModel):
    """A conversation, its transcript, and the latest turn so a client can subscribe."""

    model_config = _SENT_WHOLE

    conversation_id: str = Field(
        description="The conversation's id. It is the thread id."
    )
    story_id: str = Field(description="The story the conversation belongs to.")
    workflow: WorkflowName = Field(
        description="The agent this conversation belongs to: chat or narrative."
    )
    created_at: datetime = Field(
        description="When the conversation was created, in UTC."
    )
    turn_id: str | None = Field(
        description="The latest turn's id. Null when the conversation has no turn."
    )
    turn_status: TurnStatus | None = Field(
        description="The latest turn's status. Null when the conversation has no turn."
    )
    interrupted: bool = Field(
        description=(
            "True when the latest turn is running and its process has no "
            "recent heartbeat. False when there is no turn, or the turn is "
            "not running."
        )
    )
    transcript: list[TranscriptItem] = Field(
        description=(
            "The thread, in order. A user item is only what the writer typed. "
            "An assistant item is the text, then that message's tool calls. "
            "A system message is not included. Empty when there is no thread yet."
        )
    )


class StartScene(BaseModel):
    """Start a scene run on one leaf. An omitted body means do not replace."""

    model_config = ConfigDict(extra="forbid")

    replace: bool = Field(
        default=False,
        description=(
            "When true, the run may replace prose already on the unit. "
            "When false, a unit that already has prose is refused."
        ),
    )


class StoryTurn(BaseModel):
    """One turn on a story, enough to find a scene run that is going."""

    model_config = ConfigDict(extra="forbid")

    turn_id: str = Field(description="The turn's id.")
    workflow: TurnWorkflow = Field(description="Which workflow the turn ran.")
    status: TurnStatus = Field(description="The turn's status.")
    interrupted: bool = Field(
        description=(
            "True when the turn is running and its process has no recent heartbeat."
        )
    )
    unit_id: str = Field(
        description="The unit a scene run writes. Empty for a chat turn."
    )
    conversation_id: str = Field(
        description="The conversation a chat turn belongs to. Empty for a scene run."
    )


class StoryTurnList(BaseModel):
    """The story's turns, newest first."""

    model_config = ConfigDict(extra="forbid")

    turns: list[StoryTurn] = Field(description="Newest first.")


def turn_view(turn: Turn, *, interrupted: bool) -> TurnView:
    """The API row for a turn. `interrupted` is derived, not stored."""
    return TurnView(
        turn_id=turn.turn_id,
        conversation_id=turn.conversation_id,
        story_id=turn.story_id,
        user_id=turn.user_id,
        run_id=turn.run_id,
        workflow_run_id=turn.workflow_run_id,
        instance_id=turn.instance_id,
        status=turn.status,
        interrupted=interrupted,
        stop_requested_at=turn.stop_requested_at,
        ended_by=turn.ended_by,
        started_at=turn.started_at,
        finished_at=turn.finished_at,
        error=turn.error,
        workflow=_stored_workflow(turn.workflow),
        unit_id=turn.unit_id,
    )


def _stored_workflow(value: str) -> TurnWorkflow:
    if value == "narrative":
        return "narrative"
    if value == "scene":
        return "scene"
    return "chat"
