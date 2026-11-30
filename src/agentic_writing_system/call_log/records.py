"""The two call-log records, the outcome a finish writes, and list filters.

An empty text field is `""`. An empty number or object is `None`. A list is
`[]` when there is nothing to put in it: a list is neither a number nor an
object, and `[]` round-trips as a JSON list. `error` is always text, so a
tool error whose content is not a string is stored as JSON text.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

type CallKind = Literal["model_call", "tool_call"]
type ModelStatus = Literal["running", "success", "error"]
type ToolStatus = Literal["success", "error"]


class LoggedToolCall(BaseModel):
    """One tool call on a message: the name, the arguments, and the id."""

    model_config = ConfigDict(extra="forbid")

    name: str = ""
    args: dict[str, Any] = Field(default_factory=dict)
    id: str = ""


class PromptMessage(BaseModel):
    """One message of the request the model was given.

    `role` is `system`, `user`, `assistant`, or `tool`. `content`
    is the string when the message is text, and the blocks when it is blocks.
    `tool_calls`, `name`, and `tool_call_id` are present only when the message
    has them.
    """

    model_config = ConfigDict(extra="forbid")

    role: str
    content: str | list[Any]
    tool_calls: list[LoggedToolCall] | None = None
    name: str | None = None
    tool_call_id: str | None = None


class ModelCallRecord(BaseModel):
    """One attempt to call a model. `kind` is `model_call`."""

    model_config = ConfigDict(extra="forbid")

    call_id: str
    run_id: str = ""
    thread_id: str = ""
    workflow_run_id: str = ""
    kind: Literal["model_call"] = "model_call"
    status: ModelStatus
    started_at: str
    finished_at: str = ""
    duration_ms: int | None = None
    instance_id: str = ""
    user_id: str = ""
    story_id: str = ""
    workflow: str = ""
    node_id: str = ""
    config_id: str = ""
    config_model: str = ""
    model: str = ""
    temperature: float | None = None
    max_tokens: int | None = None
    reasoning_effort: str = ""
    model_settings: dict[str, Any] | None = None
    tools: list[str] = Field(default_factory=list)
    response_schema: str = ""
    prompt_messages: list[PromptMessage] = Field(default_factory=list)
    response_text: str = ""
    response_tool_calls: list[LoggedToolCall] = Field(default_factory=list)
    structured_response: Any = None
    usage: dict[str, Any] | None = None
    response_metadata: dict[str, Any] | None = None
    error: str = ""


class ToolCallRecord(BaseModel):
    """One tool invocation. `kind` is `tool_call`. It is written once, finished."""

    model_config = ConfigDict(extra="forbid")

    call_id: str
    kind: Literal["tool_call"] = "tool_call"
    parent_call_id: str = ""
    tool_call_id: str = ""
    user_id: str = ""
    run_id: str = ""
    thread_id: str = ""
    workflow_run_id: str = ""
    story_id: str = ""
    workflow: str = ""
    node_id: str = ""
    config_id: str = ""
    instance_id: str = ""
    started_at: str
    finished_at: str = ""
    status: ToolStatus
    tool_name: str = ""
    arguments: Any = None
    result: Any = None
    error: str = ""
    duration_ms: int | None = None


type CallRecord = ModelCallRecord | ToolCallRecord
# A name for `list[CallRecord]`. Methods named `list` would hide the builtin
# in their own annotations, and mypy would then not see a list.
type CallRecords = list[CallRecord]


class CallOutcome(BaseModel):
    """The fields `finish` writes onto a model call.

    A finish for an id the store has never seen still inserts a row. That row
    carries these fields and nothing else: attribution and the other identity
    fields are empty.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["success", "error"]
    finished_at: str
    duration_ms: int | None = None
    response_text: str = ""
    response_tool_calls: list[LoggedToolCall] = Field(default_factory=list)
    structured_response: Any = None
    usage: dict[str, Any] | None = None
    response_metadata: dict[str, Any] | None = None
    error: str = ""


@dataclass(frozen=True)
class ListCursor:
    """The last row of the previous page.

    The next page is strictly older: an earlier `started_at`, or the same
    `started_at` and a lesser `call_id`. The list orders both descending, so
    this pair is a total position.
    """

    started_at: str
    call_id: str


class CallLogFilters(BaseModel):
    """Equality filters for `list`. A field left unset is not applied.

    `user_id` is not a filter. It is the scope of the read.
    """

    model_config = ConfigDict(extra="forbid")

    run_id: str | None = None
    thread_id: str | None = None
    workflow_run_id: str | None = None
    story_id: str | None = None
    workflow: str | None = None
    node_id: str | None = None
    config_id: str | None = None
    kind: CallKind | None = None
    parent_call_id: str | None = None


def parse_record(raw: object) -> CallRecord | None:
    """The record in a stored document, or None when the document cannot be read."""
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind")
    model: type[ModelCallRecord] | type[ToolCallRecord]
    if kind == "model_call":
        model = ModelCallRecord
    elif kind == "tool_call":
        model = ToolCallRecord
    else:
        return None
    try:
        return model.model_validate(raw)
    except ValidationError:
        return None


def apply_outcome(record: ModelCallRecord, outcome: CallOutcome) -> ModelCallRecord:
    """The same model call with the finish fields written over the running ones.

    `model_dump` turns nested models into dicts. Validating the merge puts
    them back, so a later dump does not warn that a tool call is a dict.
    """
    merged = record.model_dump()
    merged.update(outcome.model_dump())
    return ModelCallRecord.model_validate(merged)


def record_from_outcome(call_id: str, outcome: CallOutcome) -> ModelCallRecord:
    """A model call built from a finish that had no start.

    Attribution is empty. `started_at` is the finish time so the row has a
    place in the list order; the start time was never recorded.
    """
    started_at = outcome.finished_at
    if started_at == "":
        started_at = datetime.now(UTC).isoformat()
    return ModelCallRecord(
        call_id=call_id,
        status=outcome.status,
        started_at=started_at,
        finished_at=outcome.finished_at,
        duration_ms=outcome.duration_ms,
        response_text=outcome.response_text,
        response_tool_calls=list(outcome.response_tool_calls),
        structured_response=outcome.structured_response,
        usage=outcome.usage,
        response_metadata=outcome.response_metadata,
        error=outcome.error,
    )
