"""The events a turn streams, and the one event a finished row still has.

Sequence numbers start at 1. A terminal event is `cancelled`, `error`, or
`done`. The data is exactly the fields the stream table names.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.stores.turn_store import Turn

_SENT_WHOLE = ConfigDict(
    extra="forbid", json_schema_serialization_defaults_required=True
)

type EventName = Literal[
    "started",
    "assistant_delta",
    "tool_call",
    "tool_result",
    "commit",
    "step",
    "cancelled",
    "error",
    "done",
]

TERMINAL: frozenset[EventName] = frozenset({"cancelled", "error", "done"})

STREAM_GONE = "The turn's stream is no longer available."
TURN_FAILED = "The turn failed."
INTERRUPTED = "The turn was interrupted."


class StartedData(BaseModel):
    """The first event. It carries the turn id."""

    model_config = _SENT_WHOLE

    turn_id: str = Field(description="The turn this stream belongs to.")


class AssistantDeltaData(BaseModel):
    """A piece of the assistant's reply."""

    model_config = _SENT_WHOLE

    text: str = Field(
        description=(
            "Text from the assistant's reply. Reasoning and tool-call "
            "arguments are not included."
        )
    )


class ToolCallData(BaseModel):
    """One tool call the assistant requested."""

    model_config = _SENT_WHOLE

    tool_call_id: str = Field(
        description="The id that pairs this call with its result."
    )
    name: str = Field(description="The tool's name.")
    arguments: dict[str, object] = Field(
        description="The tool's arguments, as an object."
    )


class ToolResultData(BaseModel):
    """The result of one tool call."""

    model_config = _SENT_WHOLE

    tool_call_id: str = Field(
        description="The id of the tool call this result answers."
    )
    status: Literal["success", "error"] = Field(
        description="Whether the tool finished or failed."
    )
    result: str | None = Field(
        description="The tool's result text when status is success, otherwise null."
    )
    error: str | None = Field(
        description="The error text when status is error, otherwise null."
    )


class CommitData(BaseModel):
    """A commit a tool wrote. It follows that tool's result."""

    model_config = _SENT_WHOLE

    commit_id: str = Field(description="The commit the tool wrote.")
    record_ids: list[str] = Field(
        description="The records that commit created, changed, or deleted."
    )
    tool_call_id: str | None = Field(
        description=(
            "The tool call that wrote the commit. Null on a scene run, which "
            "has no tool call."
        )
    )


class StepData(BaseModel):
    """A scene node started or finished. A chat turn does not emit this."""

    model_config = _SENT_WHOLE

    name: Literal["outline", "draft", "critique", "rewrite", "apply"] = Field(
        description="The scene step."
    )
    status: Literal["started", "finished"] = Field(
        description="Whether the step started or finished."
    )
    unit_id: str = Field(
        default="",
        description=(
            "The unit this step is writing. A scene critique names the scene. "
            "A rewrite names the section. Empty on an older event."
        ),
    )
    dropped: int | None = Field(
        default=None,
        description=(
            "On a finished critique, how many annotations past four were set aside."
        ),
    )
    skipped: bool | int | None = Field(
        default=None,
        description=(
            "On a finished rewrite, true when that quote was not applied. "
            "On a finished apply, how many quotes were skipped."
        ),
    )
    rewritten: int | None = Field(
        default=None,
        description="On a finished apply, how many quotes were rewritten.",
    )


class CancelledData(BaseModel):
    """The turn ended because of a stop or the recursion limit."""

    model_config = _SENT_WHOLE

    ended_by: Literal["stop", "recursion_limit"] = Field(
        description="Why the turn ended: a stop, or the recursion limit."
    )


class ErrorData(BaseModel):
    """The turn failed."""

    model_config = _SENT_WHOLE

    message: str = Field(
        description="The error, as Type: text. It never contains an API key."
    )


class DoneData(BaseModel):
    """The turn finished. The payload is empty."""

    model_config = _SENT_WHOLE


type EventData = (
    StartedData
    | AssistantDeltaData
    | ToolCallData
    | ToolResultData
    | CommitData
    | StepData
    | CancelledData
    | ErrorData
    | DoneData
)


class StreamEvent(BaseModel):
    """One event on a turn's stream, as the SSE fields.

    `data` is one JSON object. Which of its fields are set depends on `event`.
    """

    model_config = _SENT_WHOLE

    id: str = Field(description="The event's sequence number within the turn, from 1.")
    event: EventName = Field(description="The event type.")
    data: EventData = Field(
        description=(
            "The payload. started carries turn_id. assistant_delta carries "
            "text. tool_call carries tool_call_id, name, and arguments. "
            "tool_result carries tool_call_id, status, and result or error. "
            "commit carries commit_id, record_ids, and tool_call_id. "
            "step carries name, status, and unit_id, and dropped, skipped, or "
            "rewritten when that step finished with them. "
            "cancelled carries ended_by. error carries message. done is empty."
        )
    )


@dataclass(frozen=True)
class TurnEvent:
    """One event held in a turn's buffer."""

    sequence: int
    event: EventName
    data: EventData


def event_from_row(turn: Turn, *, interrupted: bool = False) -> TurnEvent:
    """The one event a subscriber gets when the buffer is already gone.

    The id is 1. The row does not store the original sequence, and this
    response is a new one-event stream that then closes. A running turn
    that is interrupted says so. A running turn that is not has no terminal
    status to report, and the stream says it is gone.
    """
    if turn.status == "success":
        return TurnEvent(1, "done", DoneData())
    if turn.status == "cancelled":
        ended_by = turn.ended_by if turn.ended_by is not None else "stop"
        return TurnEvent(1, "cancelled", CancelledData(ended_by=ended_by))
    if turn.status == "error":
        message = turn.error if turn.error else TURN_FAILED
        return TurnEvent(1, "error", ErrorData(message=message))
    if interrupted:
        return TurnEvent(1, "error", ErrorData(message=INTERRUPTED))
    return TurnEvent(1, "error", ErrorData(message=STREAM_GONE))
