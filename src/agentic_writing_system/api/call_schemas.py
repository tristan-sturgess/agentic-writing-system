"""Response bodies for the call list and one call record.

A summary carries no prompt, response, arguments, or result. Those are bodies,
and they are only on the record. `interrupted` and `tokens` are derived on
read and are not stored.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.call_log.records import (
    CallRecord,
    LoggedToolCall,
    ModelCallRecord,
    ModelStatus,
    PromptMessage,
    ToolCallRecord,
    ToolStatus,
)
from agentic_writing_system.call_log.tokens import TokenCounts, token_counts

_SENT_WHOLE = ConfigDict(
    extra="forbid", json_schema_serialization_defaults_required=True
)


class Tokens(BaseModel):
    """Input, output, reasoning, cached input, and total.

    Each number is null when the source does not give it. The object itself
    is null when the record has neither `usage` nor provider usage.
    """

    model_config = _SENT_WHOLE

    input: int | None = Field(
        description="Input tokens. Null when this source does not give a count."
    )
    output: int | None = Field(
        description="Output tokens. Null when this source does not give a count."
    )
    reasoning: int | None = Field(
        description=(
            "Reasoning tokens, when the source counts them separately. "
            "Null when it does not."
        )
    )
    cached_input: int | None = Field(
        description=(
            "Cached input tokens, when the source counts them separately. "
            "Null when it does not."
        )
    )
    total: int | None = Field(
        description="Total tokens. Null when this source does not give a count."
    )


class LoggedToolCallView(BaseModel):
    """One tool call on a message or a model response: name, arguments, and id."""

    model_config = _SENT_WHOLE

    name: str = Field(description="The tool's name.")
    args: dict[str, Any] = Field(
        description="The arguments the model gave this tool call."
    )
    id: str = Field(description="The id the model gave this tool call.")


class PromptMessageView(BaseModel):
    """One message of the request the model was given.

    Plain text is a string. Block content is the blocks. The system message
    is included.
    """

    model_config = _SENT_WHOLE

    role: str = Field(description="system, user, assistant, or tool.")
    content: str | list[Any] = Field(
        description=(
            "The message text, or the content blocks when the message is blocks."
        )
    )
    tool_calls: list[LoggedToolCallView] | None = Field(
        description="Tool calls on this message. Null when the message has none."
    )
    name: str | None = Field(
        description="The message name, when it has one. Null otherwise."
    )
    tool_call_id: str | None = Field(
        description=(
            "The tool call this message answers, when the role is tool. Null otherwise."
        )
    )


def _summary_fields(record: CallRecord, *, interrupted: bool) -> dict[str, Any]:
    return {
        "call_id": record.call_id,
        "kind": record.kind,
        "status": record.status,
        "interrupted": interrupted,
        "started_at": record.started_at,
        "finished_at": record.finished_at,
        "duration_ms": record.duration_ms,
        "run_id": record.run_id,
        "thread_id": record.thread_id,
        "workflow_run_id": record.workflow_run_id,
        "story_id": record.story_id,
        "workflow": record.workflow,
        "node_id": record.node_id,
        "config_id": record.config_id,
        "instance_id": record.instance_id,
        "error": record.error,
    }


class ModelCallSummary(BaseModel):
    """A model call, without its prompt or response."""

    model_config = _SENT_WHOLE

    call_id: str = Field(description="This record's id.")
    kind: Literal["model_call"] = Field(
        default="model_call", description="This summary is a model call."
    )
    status: ModelStatus = Field(
        description=(
            "running, then success or error. The stored status. Interrupted "
            "is derived and does not change it."
        )
    )
    interrupted: bool = Field(
        description=(
            "True when status is running and this call's process has no "
            "heartbeat in the last 90 seconds, or no heartbeat row. False "
            "for every other record."
        )
    )
    started_at: str = Field(
        description=(
            "When the call started, as an ISO timestamp. The list orders by "
            "this, newest first."
        )
    )
    finished_at: str = Field(
        description=(
            "When the call finished, as an ISO timestamp. Empty while it is running."
        )
    )
    duration_ms: int | None = Field(
        description=(
            "Milliseconds from the start of the call to its finish. Null while it is "
            "running."
        )
    )
    run_id: str = Field(
        description=(
            "The id of the invoke. A turn's model calls and tool calls share it."
        )
    )
    thread_id: str = Field(
        description=("The conversation thread. Empty when the call had none.")
    )
    workflow_run_id: str = Field(
        description="The workflow run. Empty for a chat turn, which is the run."
    )
    story_id: str = Field(
        description=("The story the call was made for. Empty when it had none.")
    )
    workflow: str = Field(
        description=(
            "The workflow, or chat for the arc-planning conversation. Empty when it "
            "had "
            "none."
        )
    )
    node_id: str = Field(
        description=(
            "The registry id of the node that made the call. Empty when it had none."
        )
    )
    config_id: str = Field(
        description="The model config resolved for that node. Empty when it had none."
    )
    instance_id: str = Field(
        description=(
            "The process that made the call. Interrupted is derived from this id's "
            "heartbeat."
        )
    )
    error: str = Field(
        description=(
            "The exception type and text, as Type: text, when the call failed. "
            "Empty on success. It never contains an API key."
        )
    )
    config_model: str = Field(description="The model id on the resolved config.")
    model: str = Field(
        description=(
            "The model id the request names. Equal to config_model unless a "
            "fallback swapped the model."
        )
    )
    tokens: Tokens | None = Field(
        description=(
            "Input, output, reasoning, cached input, and total. Taken from "
            "usage, or from the provider usage in response metadata when usage "
            "is empty. Null when the record has neither."
        )
    )
    requested_tools: list[str] = Field(
        description=(
            "Names of the tool calls the model asked for, in order. Empty when it "
            "asked "
            "for none."
        )
    )


class ToolCallSummary(BaseModel):
    """A tool call, without its arguments or result."""

    model_config = _SENT_WHOLE

    call_id: str = Field(description="This record's id.")
    kind: Literal["tool_call"] = Field(
        default="tool_call", description="This summary is a tool call."
    )
    status: ToolStatus = Field(
        description="success or error. A tool record is written finished."
    )
    interrupted: bool = Field(
        description=(
            "True when status is running and this call's process has no "
            "heartbeat in the last 90 seconds, or no heartbeat row. False "
            "for every other record. A tool record is written finished, so "
            "it is never interrupted."
        )
    )
    started_at: str = Field(
        description=(
            "When the call started, as an ISO timestamp. The list orders by "
            "this, newest first."
        )
    )
    finished_at: str = Field(
        description=(
            "When the call finished, as an ISO timestamp. Empty while it is running."
        )
    )
    duration_ms: int | None = Field(
        description=(
            "Milliseconds from the start of the call to its finish. Null while it is "
            "running."
        )
    )
    run_id: str = Field(
        description=(
            "The id of the invoke. A turn's model calls and tool calls share it."
        )
    )
    thread_id: str = Field(
        description=("The conversation thread. Empty when the call had none.")
    )
    workflow_run_id: str = Field(
        description="The workflow run. Empty for a chat turn, which is the run."
    )
    story_id: str = Field(
        description=("The story the call was made for. Empty when it had none.")
    )
    workflow: str = Field(
        description=(
            "The workflow, or chat for the arc-planning conversation. Empty when it "
            "had "
            "none."
        )
    )
    node_id: str = Field(
        description=(
            "The registry id of the node that made the call. Empty when it had none."
        )
    )
    config_id: str = Field(
        description="The model config resolved for that node. Empty when it had none."
    )
    instance_id: str = Field(
        description=(
            "The process that made the call. Interrupted is derived from this id's "
            "heartbeat."
        )
    )
    error: str = Field(
        description=(
            "The error content. Empty on success. For a Story Bible tool it is "
            "the refusal or the conflict. It never contains an API key."
        )
    )
    parent_call_id: str = Field(description="The model call that requested this tool.")
    tool_call_id: str = Field(description="The id the model gave this tool call.")
    tool_name: str = Field(description="The tool that ran.")


type CallSummary = Annotated[
    ModelCallSummary | ToolCallSummary,
    Field(discriminator="kind"),
]


class CallPage(BaseModel):
    """One page of the call list, newest first."""

    model_config = _SENT_WHOLE

    calls: list[CallSummary] = Field(
        description=(
            "Summaries, newest started_at first. A summary has no prompt, "
            "response, arguments, or result."
        )
    )
    next_before: str | None = Field(
        description=(
            "Pass this back as before, with the same filters, to read the next "
            "older page. Null when no older call matches. Opaque to the client."
        )
    )


class ModelCallView(BaseModel):
    """One model call, as stored, plus interrupted and tokens."""

    model_config = _SENT_WHOLE

    call_id: str = Field(description="This record's id.")
    run_id: str = Field(
        description=(
            "The id of the invoke. A turn's model calls and tool calls share it."
        )
    )
    thread_id: str = Field(
        description=("The conversation thread. Empty when the call had none.")
    )
    workflow_run_id: str = Field(
        description="The workflow run. Empty for a chat turn, which is the run."
    )
    kind: Literal["model_call"] = Field(
        default="model_call", description="This record is a model call."
    )
    status: ModelStatus = Field(
        description=(
            "running, then success or error. The stored status. Interrupted "
            "is derived and does not change it."
        )
    )
    started_at: str = Field(description="When the call started, as an ISO timestamp.")
    finished_at: str = Field(
        description=(
            "When the call finished, as an ISO timestamp. Empty while it is running."
        )
    )
    duration_ms: int | None = Field(
        description=(
            "Milliseconds from the start of the call to its finish. Null while it is "
            "running."
        )
    )
    instance_id: str = Field(
        description=(
            "The process that made the call. Interrupted is derived from this id's "
            "heartbeat."
        )
    )
    user_id: str = Field(description="The user who made the call.")
    story_id: str = Field(
        description=("The story the call was made for. Empty when it had none.")
    )
    workflow: str = Field(
        description=(
            "The workflow, or chat for the arc-planning conversation. Empty when it "
            "had "
            "none."
        )
    )
    node_id: str = Field(
        description=(
            "The registry id of the node that made the call. Empty when it had none."
        )
    )
    config_id: str = Field(
        description="The model config resolved for that node. Empty when it had none."
    )
    config_model: str = Field(description="The model id on the resolved config.")
    model: str = Field(
        description=(
            "The model id the request names. Equal to config_model unless a "
            "fallback swapped the model."
        )
    )
    temperature: float | None = Field(
        description="The config's temperature. Null when the config omits it."
    )
    max_tokens: int | None = Field(
        description="The config's max tokens. Null when the config omits it."
    )
    reasoning_effort: str = Field(
        description="The config's reasoning effort. Empty when the config omits it."
    )
    model_settings: dict[str, Any] | None = Field(
        description=(
            "The request's model settings, after secret scrubbing. Null when "
            "the request had none. It never contains an API key."
        )
    )
    tools: list[str] = Field(
        description=(
            "Names of the tools offered on this call. Empty when none were offered."
        )
    )
    response_schema: str = Field(
        description=(
            "Name of the schema when a response format was set. Empty otherwise."
        )
    )
    prompt_messages: list[PromptMessageView] = Field(
        description=(
            "The request as structured messages: the system message, then each message."
        )
    )
    response_text: str = Field(
        description=("The text of the assistant message. Empty on error.")
    )
    response_tool_calls: list[LoggedToolCallView] = Field(
        description=(
            "Tool calls the model requested, each with its name, arguments, and "
            "id. Kept when the tool later fails."
        )
    )
    structured_response: Any = Field(
        description="The parsed object for a structured call. Null when there is none."
    )
    usage: dict[str, Any] | None = Field(
        description=(
            "The assistant message's usage metadata. Null when the message had none."
        )
    )
    response_metadata: dict[str, Any] | None = Field(
        description=(
            "Provider metadata, after secret scrubbing. It never contains an API key."
        )
    )
    error: str = Field(
        description=(
            "The exception type and text, as Type: text, when the call failed. "
            "Empty on success. It never contains an API key."
        )
    )
    interrupted: bool = Field(
        description=(
            "True when status is running and this call's process has no "
            "heartbeat in the last 90 seconds, or no heartbeat row. False "
            "for every other record."
        )
    )
    tokens: Tokens | None = Field(
        description=(
            "Input, output, reasoning, cached input, and total. Taken from "
            "usage, or from the provider usage in response metadata when usage "
            "is empty. Null when the record has neither."
        )
    )


class ToolCallView(BaseModel):
    """One tool call, as stored, plus interrupted. Tokens are a model call's."""

    model_config = _SENT_WHOLE

    call_id: str = Field(description="This record's id.")
    kind: Literal["tool_call"] = Field(
        default="tool_call", description="This record is a tool call."
    )
    parent_call_id: str = Field(description="The model call that requested this tool.")
    tool_call_id: str = Field(description="The id the model gave this tool call.")
    user_id: str = Field(description="The user who made the call.")
    run_id: str = Field(
        description=(
            "The id of the invoke. A turn's model calls and tool calls share it."
        )
    )
    thread_id: str = Field(
        description=("The conversation thread. Empty when the call had none.")
    )
    workflow_run_id: str = Field(
        description="The workflow run. Empty for a chat turn, which is the run."
    )
    story_id: str = Field(
        description=("The story the call was made for. Empty when it had none.")
    )
    workflow: str = Field(
        description=(
            "The workflow, or chat for the arc-planning conversation. Empty when it "
            "had "
            "none."
        )
    )
    node_id: str = Field(
        description=(
            "The registry id of the node that made the call. Empty when it had none."
        )
    )
    config_id: str = Field(
        description="The model config resolved for that node. Empty when it had none."
    )
    instance_id: str = Field(
        description=(
            "The process that made the call. Interrupted is derived from this id's "
            "heartbeat."
        )
    )
    started_at: str = Field(description="When the call started, as an ISO timestamp.")
    finished_at: str = Field(
        description=(
            "When the call finished, as an ISO timestamp. Empty while it is running."
        )
    )
    status: ToolStatus = Field(
        description="success or error. A tool record is written finished."
    )
    tool_name: str = Field(description="The tool that ran.")
    arguments: Any = Field(
        description=("The arguments the tool received. Null when it had none.")
    )
    result: Any = Field(description="The tool's result. Null on error.")
    error: str = Field(
        description=(
            "The error content. Empty on success. For a Story Bible tool it is "
            "the refusal or the conflict. It never contains an API key."
        )
    )
    duration_ms: int | None = Field(
        description=(
            "Milliseconds the tool invocation took. Null when it was not recorded."
        )
    )
    interrupted: bool = Field(
        description=(
            "True when status is running and this call's process has no "
            "heartbeat in the last 90 seconds, or no heartbeat row. False "
            "for every other record. A tool record is written finished, so "
            "it is never interrupted."
        )
    )


type CallRecordView = Annotated[
    ModelCallView | ToolCallView,
    Field(discriminator="kind"),
]


class CallsDeleted(BaseModel):
    """How many call records the clear-log removed."""

    model_config = _SENT_WHOLE

    deleted: int = Field(
        description=(
            "How many call records were removed. A cited record, a tool record "
            "whose parent is cited, and a running record of a live instance are kept."
        )
    )


def tokens_for(record: CallRecord) -> Tokens | None:
    """The record's token counts, or null when it has neither source.

    A tool record has no usage. A model call uses `usage` first and the
    provider usage in `response_metadata` when that is empty.
    """
    if not isinstance(record, ModelCallRecord):
        return None
    return _token_view(token_counts(record.usage, record.response_metadata))


def _token_view(counts: TokenCounts | None) -> Tokens | None:
    if counts is None:
        return None
    return Tokens(
        input=counts.input,
        output=counts.output,
        reasoning=counts.reasoning,
        cached_input=counts.cached_input,
        total=counts.total,
    )


def _tool_call(call: LoggedToolCall) -> LoggedToolCallView:
    return LoggedToolCallView(name=call.name, args=dict(call.args), id=call.id)


def _message(message: PromptMessage) -> PromptMessageView:
    tool_calls = None
    if message.tool_calls is not None:
        tool_calls = [_tool_call(call) for call in message.tool_calls]
    return PromptMessageView(
        role=message.role,
        content=message.content,
        tool_calls=tool_calls,
        name=message.name,
        tool_call_id=message.tool_call_id,
    )


def call_summary(
    record: CallRecord, *, interrupted: bool, tokens: Tokens | None
) -> CallSummary:
    """The list row for a record. Bodies are left out."""
    common = _summary_fields(record, interrupted=interrupted)
    if isinstance(record, ToolCallRecord):
        return ToolCallSummary(
            **common,
            parent_call_id=record.parent_call_id,
            tool_call_id=record.tool_call_id,
            tool_name=record.tool_name,
        )
    return ModelCallSummary(
        **common,
        config_model=record.config_model,
        model=record.model,
        tokens=tokens,
        requested_tools=[call.name for call in record.response_tool_calls],
    )


def call_view(
    record: CallRecord, *, interrupted: bool, tokens: Tokens | None
) -> CallRecordView:
    """The stored record plus interrupted and tokens."""
    if isinstance(record, ToolCallRecord):
        return ToolCallView(
            call_id=record.call_id,
            kind=record.kind,
            parent_call_id=record.parent_call_id,
            tool_call_id=record.tool_call_id,
            user_id=record.user_id,
            run_id=record.run_id,
            thread_id=record.thread_id,
            workflow_run_id=record.workflow_run_id,
            story_id=record.story_id,
            workflow=record.workflow,
            node_id=record.node_id,
            config_id=record.config_id,
            instance_id=record.instance_id,
            started_at=record.started_at,
            finished_at=record.finished_at,
            status=record.status,
            tool_name=record.tool_name,
            arguments=record.arguments,
            result=record.result,
            error=record.error,
            duration_ms=record.duration_ms,
            interrupted=interrupted,
        )
    return ModelCallView(
        call_id=record.call_id,
        run_id=record.run_id,
        thread_id=record.thread_id,
        workflow_run_id=record.workflow_run_id,
        kind=record.kind,
        status=record.status,
        started_at=record.started_at,
        finished_at=record.finished_at,
        duration_ms=record.duration_ms,
        instance_id=record.instance_id,
        user_id=record.user_id,
        story_id=record.story_id,
        workflow=record.workflow,
        node_id=record.node_id,
        config_id=record.config_id,
        config_model=record.config_model,
        model=record.model,
        temperature=record.temperature,
        max_tokens=record.max_tokens,
        reasoning_effort=record.reasoning_effort,
        model_settings=record.model_settings,
        tools=list(record.tools),
        response_schema=record.response_schema,
        prompt_messages=[_message(message) for message in record.prompt_messages],
        response_text=record.response_text,
        response_tool_calls=[_tool_call(call) for call in record.response_tool_calls],
        structured_response=record.structured_response,
        usage=record.usage,
        response_metadata=record.response_metadata,
        error=record.error,
        interrupted=interrupted,
        tokens=tokens,
    )
