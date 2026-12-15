"""Records every model call and tool call the shared builder makes.

The middleware is last in the list, so it wraps only the provider call and
each retry is its own record. Store failures are logged and swallowed: the
model's result and the model's exception are what the agent sees.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from langchain.agents.middleware.types import (
    AgentMiddleware,
    ExtendedModelResponse,
    ModelRequest,
    ModelResponse,
)
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command
from pydantic import BaseModel

from agentic_writing_system.call_log.records import (
    CallOutcome,
    LoggedToolCall,
    ModelCallRecord,
    PromptMessage,
    ToolCallRecord,
)
from agentic_writing_system.call_log.store import CallLogStore
from agentic_writing_system.model_configuration.configs import ModelConfig

logger = logging.getLogger(__name__)

_EXACT_SECRET_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "access_token",
        "auth_token",
        "secret",
        "client_secret",
    }
)
_SECRET_SUFFIXES = ("_api_key", "_secret", "_token")

type _ToolStatus = Literal["success", "error"]


class ContentFiltered(Exception):
    """The provider stopped the response with finish_reason content_filter."""

    def __init__(self) -> None:
        super().__init__("The provider's content filter stopped the response.")


class CallLogMiddleware(AgentMiddleware[Any, Any, Any]):
    """Writes a call-log record around each model call and each tool call.

    `tool_call_id` values seen on a model response are remembered on this
    instance so the tool record can name the model call that requested it.
    The map lives as long as the agent does.
    """

    def __init__(
        self, store: CallLogStore, instance_id: str, config: ModelConfig
    ) -> None:
        super().__init__()
        self._store = store
        self._instance_id = instance_id
        self._config = config
        self._parents: dict[str, str] = {}

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any] | AIMessage | ExtendedModelResponse[Any]:
        call_id, running, wrote = self._begin(request)
        clock = time.perf_counter()
        try:
            result = handler(request)
        except BaseException as exc:
            self._write_model(call_id, wrote, self._failed(running, exc, clock))
            raise
        filtered = _content_filtered(result)
        if filtered is not None:
            self._write_model(
                call_id, wrote, self._refused(running, result, filtered, clock)
            )
            raise filtered
        self._write_model(call_id, wrote, self._succeeded(running, result, clock))
        return result

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any] | AIMessage | ExtendedModelResponse[Any]:
        call_id, running, wrote = await self._abegin(request)
        clock = time.perf_counter()
        try:
            result = await handler(request)
        except BaseException as exc:
            # A cancellation is delivered once, so this await still runs.
            await self._awrite_model(call_id, wrote, self._failed(running, exc, clock))
            raise
        filtered = _content_filtered(result)
        if filtered is not None:
            await self._awrite_model(
                call_id, wrote, self._refused(running, result, filtered, clock)
            )
            raise filtered
        await self._awrite_model(
            call_id, wrote, self._succeeded(running, result, clock)
        )
        return result

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        started_at = _now()
        clock = time.perf_counter()
        try:
            result = handler(request)
        except BaseException as exc:
            self._write_tool(
                request,
                started_at,
                clock,
                status="error",
                result=None,
                error=exception_text(exc),
            )
            raise
        status, value, error = _tool_outcome(result)
        self._write_tool(
            request, started_at, clock, status=status, result=value, error=error
        )
        return result

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        started_at = _now()
        clock = time.perf_counter()
        try:
            result = await handler(request)
        except BaseException as exc:
            await self._awrite_tool(
                request,
                started_at,
                clock,
                status="error",
                result=None,
                error=exception_text(exc),
            )
            raise
        status, value, error = _tool_outcome(result)
        await self._awrite_tool(
            request, started_at, clock, status=status, result=value, error=error
        )
        return result

    def _begin(self, request: ModelRequest[Any]) -> tuple[str, ModelCallRecord, bool]:
        call_id = uuid4().hex
        running = _running_record(call_id, request, self._instance_id, self._config)
        wrote = self._guard(call_id, lambda: self._store.start(running))
        return call_id, running, wrote

    async def _abegin(
        self, request: ModelRequest[Any]
    ) -> tuple[str, ModelCallRecord, bool]:
        call_id = uuid4().hex
        running = _running_record(call_id, request, self._instance_id, self._config)
        wrote = await self._aguard(call_id, lambda: self._store.astart(running))
        return call_id, running, wrote

    def _succeeded(
        self, running: ModelCallRecord, result: object, clock: float
    ) -> ModelCallRecord:
        response, assistant = _as_response(result)
        tool_calls = _response_tool_calls(assistant)
        self._remember(running.call_id, tool_calls)
        text = assistant.text if assistant is not None else ""
        return running.model_copy(
            update={
                "status": "success",
                "finished_at": _now(),
                "duration_ms": _duration_ms(clock),
                "response_text": text,
                "response_tool_calls": tool_calls,
                "structured_response": _structured(response.structured_response),
                "usage": _usage(assistant),
                "response_metadata": _metadata(assistant),
                "error": "",
            }
        )

    def _failed(
        self, running: ModelCallRecord, exc: BaseException, clock: float
    ) -> ModelCallRecord:
        # Parsing structured output raises after the model has replied, and
        # that exception carries the assistant message.
        assistant = _message_on_error(exc)
        tool_calls = _response_tool_calls(assistant)
        self._remember(running.call_id, tool_calls)
        return running.model_copy(
            update={
                "status": "error",
                "finished_at": _now(),
                "duration_ms": _duration_ms(clock),
                "response_text": "" if assistant is None else assistant.text,
                "response_tool_calls": tool_calls,
                "structured_response": None,
                "usage": _usage(assistant),
                "response_metadata": _metadata(assistant),
                "error": exception_text(exc),
            }
        )

    def _refused(
        self,
        running: ModelCallRecord,
        result: object,
        exc: BaseException,
        clock: float,
    ) -> ModelCallRecord:
        """An error record for a response the provider filtered.

        The tool calls stay on the record and are not remembered. The message
        is not returned, so those tools do not run.
        """
        response, assistant = _as_response(result)
        text = assistant.text if assistant is not None else ""
        return running.model_copy(
            update={
                "status": "error",
                "finished_at": _now(),
                "duration_ms": _duration_ms(clock),
                "response_text": text,
                "response_tool_calls": _response_tool_calls(assistant),
                "structured_response": _structured(response.structured_response),
                "usage": _usage(assistant),
                "response_metadata": _metadata(assistant),
                "error": exception_text(exc),
            }
        )

    def _write_model(self, call_id: str, wrote: bool, record: ModelCallRecord) -> None:
        if wrote:
            outcome = _outcome(record)
            self._guard(call_id, lambda: self._store.finish(call_id, outcome))
            return
        self._guard(call_id, lambda: self._store.add(record))

    async def _awrite_model(
        self, call_id: str, wrote: bool, record: ModelCallRecord
    ) -> None:
        if wrote:
            outcome = _outcome(record)
            await self._aguard(call_id, lambda: self._store.afinish(call_id, outcome))
            return
        await self._aguard(call_id, lambda: self._store.aadd(record))

    def _write_tool(
        self,
        request: ToolCallRequest,
        started_at: str,
        clock: float,
        *,
        status: _ToolStatus,
        result: object,
        error: str,
    ) -> None:
        record = self._tool_record(request, started_at, clock, status, result, error)
        self._guard(record.call_id, lambda: self._store.add(record))

    async def _awrite_tool(
        self,
        request: ToolCallRequest,
        started_at: str,
        clock: float,
        *,
        status: _ToolStatus,
        result: object,
        error: str,
    ) -> None:
        record = self._tool_record(request, started_at, clock, status, result, error)
        await self._aguard(record.call_id, lambda: self._store.aadd(record))

    def _tool_record(
        self,
        request: ToolCallRequest,
        started_at: str,
        clock: float,
        status: _ToolStatus,
        result: object,
        error: str,
    ) -> ToolCallRecord:
        runtime = request.runtime
        run_id, thread_id = _execution(runtime)
        tool_call = request.tool_call
        tool_call_id = _as_text(tool_call.get("id"))
        return ToolCallRecord(
            call_id=uuid4().hex,
            parent_call_id=self._parents.get(tool_call_id, ""),
            tool_call_id=tool_call_id,
            user_id=_context_text(runtime, "user_id"),
            run_id=run_id,
            thread_id=thread_id,
            workflow_run_id=_context_text(runtime, "workflow_run_id"),
            story_id=_context_text(runtime, "story_id"),
            workflow=_context_text(runtime, "workflow"),
            node_id=_context_text(runtime, "node_id"),
            config_id=_context_text(runtime, "config_id"),
            instance_id=self._instance_id,
            started_at=started_at,
            finished_at=_now(),
            status=status,
            tool_name=_as_text(tool_call.get("name")),
            arguments=_jsonable(tool_call.get("args")),
            result=result,
            error=error,
            duration_ms=_duration_ms(clock),
        )

    def _remember(self, call_id: str, tool_calls: list[LoggedToolCall]) -> None:
        for tool_call in tool_calls:
            if tool_call.id != "":
                self._parents[tool_call.id] = call_id

    def _guard(self, call_id: str, fn: Callable[[], None]) -> bool:
        try:
            fn()
        except Exception as exc:
            _log_store_failure(call_id, exc)
            return False
        return True

    async def _aguard(self, call_id: str, fn: Callable[[], Awaitable[None]]) -> bool:
        try:
            await fn()
        except Exception as exc:
            _log_store_failure(call_id, exc)
            return False
        return True


def scrub(value: Any) -> Any:
    """Replace secret-keyed values with `[redacted]`, walking dicts and lists.

    A key matches as a whole name, compared case-insensitively. `token_usage`
    and `prompt_tokens` do not match, so usage numbers survive.
    """
    if isinstance(value, dict):
        scrubbed: dict[str, Any] = {}
        for key, item in value.items():
            text = str(key)
            scrubbed[text] = "[redacted]" if _secret_key(text) else scrub(item)
        return scrubbed
    if isinstance(value, list):
        return [scrub(item) for item in value]
    return value


def _secret_key(key: str) -> bool:
    folded = key.casefold()
    return folded in _EXACT_SECRET_KEYS or folded.endswith(_SECRET_SUFFIXES)


_ROLES = {"human": "user", "ai": "assistant"}


def _role(kind: str) -> str:
    """`system`, `user`, `assistant`, or `tool`. Other LangChain types stay."""
    return _ROLES.get(kind, kind)


def _message_on_error(exc: BaseException) -> AIMessage | None:
    """The assistant message a structured-output failure still carries.

    The caught exception is checked first, then its cause. A connection
    error, a timeout, and a cancellation have no message.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        message = getattr(current, "ai_message", None)
        if isinstance(message, AIMessage):
            return message
        chained = (
            current.__cause__ if current.__cause__ is not None else current.__context__
        )
        current = chained if isinstance(chained, BaseException) else None
    return None


def exception_text(exc: BaseException) -> str:
    """`Type: text`, or just the type when the exception has no text."""
    text = str(exc)
    name = type(exc).__name__
    if text.strip() == "":
        return name
    return f"{name}: {text}"


def _log_store_failure(call_id: str, exc: Exception) -> None:
    # The exception text can carry the SQL parameters, which are the prompt.
    logger.error("call log store failed for call %s (%s)", call_id, type(exc).__name__)


def _running_record(
    call_id: str, request: ModelRequest[Any], instance_id: str, config: ModelConfig
) -> ModelCallRecord:
    runtime = request.runtime
    run_id, thread_id = _execution(runtime)
    return ModelCallRecord(
        call_id=call_id,
        run_id=run_id,
        thread_id=thread_id,
        workflow_run_id=_context_text(runtime, "workflow_run_id"),
        status="running",
        started_at=_now(),
        instance_id=instance_id,
        user_id=_context_text(runtime, "user_id"),
        story_id=_context_text(runtime, "story_id"),
        workflow=_context_text(runtime, "workflow"),
        node_id=_context_text(runtime, "node_id"),
        config_id=_context_text(runtime, "config_id"),
        config_model=config.model,
        model=_model_id(request.model),
        temperature=config.temperature,
        max_tokens=config.max_tokens,
        reasoning_effort=config.reasoning_effort or "",
        model_settings=_dict_or_none(scrub(request.model_settings)),
        tools=_tool_names(list(request.tools)),
        response_schema=_schema_name(request.response_format),
        prompt_messages=_prompt_messages(request),
    )


def _outcome(record: ModelCallRecord) -> CallOutcome:
    status: Literal["success", "error"] = (
        "error" if record.status == "error" else "success"
    )
    return CallOutcome(
        status=status,
        finished_at=record.finished_at,
        duration_ms=record.duration_ms,
        response_text=record.response_text,
        response_tool_calls=list(record.response_tool_calls),
        structured_response=record.structured_response,
        usage=record.usage,
        response_metadata=record.response_metadata,
        error=record.error,
    )


def _content_filtered(result: object) -> ContentFiltered | None:
    """The refusal when the assistant message's finish reason is content_filter."""
    assistant = _as_response(result)[1]
    if assistant is None:
        return None
    reason = _finish_reason(assistant)
    if reason is not None and reason.casefold() == "content_filter":
        return ContentFiltered()
    return None


def _finish_reason(message: AIMessage) -> str | None:
    meta = message.response_metadata
    if not isinstance(meta, dict):
        return None
    reason = meta.get("finish_reason")
    if isinstance(reason, str) and reason:
        return reason
    return None


def _as_response(result: object) -> tuple[ModelResponse[Any], AIMessage | None]:
    if isinstance(result, ExtendedModelResponse):
        response = result.model_response
    elif isinstance(result, AIMessage):
        response = ModelResponse(result=[result])
    elif isinstance(result, ModelResponse):
        response = result
    else:
        response = ModelResponse(result=[])
    assistant = next(
        (item for item in response.result if isinstance(item, AIMessage)), None
    )
    return response, assistant


def _response_tool_calls(message: AIMessage | None) -> list[LoggedToolCall]:
    if message is None:
        return []
    logged: list[LoggedToolCall] = []
    for call in message.tool_calls:
        args = call.get("args")
        logged.append(
            LoggedToolCall(
                name=_as_text(call.get("name")),
                args=args if isinstance(args, dict) else {},
                id=_as_text(call.get("id")),
            )
        )
    return logged


def _prompt_messages(request: ModelRequest[Any]) -> list[PromptMessage]:
    messages: list[BaseMessage] = []
    if request.system_message is not None:
        messages.append(request.system_message)
    messages.extend(request.messages)
    return [_prompt_message(message) for message in messages]


def _prompt_message(message: BaseMessage) -> PromptMessage:
    fields: dict[str, Any] = {
        "role": _role(message.type),
        "content": _content(message.content),
    }
    tool_calls = getattr(message, "tool_calls", None)
    if isinstance(tool_calls, list) and tool_calls:
        fields["tool_calls"] = (
            _response_tool_calls(message) if isinstance(message, AIMessage) else []
        )
    name = getattr(message, "name", None)
    if isinstance(name, str) and name != "":
        fields["name"] = name
    tool_call_id = getattr(message, "tool_call_id", None)
    if isinstance(tool_call_id, str) and tool_call_id != "":
        fields["tool_call_id"] = tool_call_id
    return PromptMessage.model_validate(fields)


def _content(content: object) -> str | list[Any]:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        converted = _jsonable(content)
        if isinstance(converted, list):
            return converted
    return str(content)


def _tool_names(tools: list[Any]) -> list[str]:
    names: list[str] = []
    for tool in tools:
        if isinstance(tool, dict):
            kind = tool.get("type")
            names.append(kind if isinstance(kind, str) else "")
            continue
        name = getattr(tool, "name", "")
        names.append(name if isinstance(name, str) else "")
    return names


def _schema_name(response_format: object | None) -> str:
    if response_format is None:
        return ""
    spec = getattr(response_format, "schema_spec", None)
    name = getattr(spec, "name", None) if spec is not None else None
    if isinstance(name, str) and name != "":
        return name
    specs = getattr(response_format, "schema_specs", None)
    if isinstance(specs, list) and specs:
        spec_name = getattr(specs[0], "name", None)
        if isinstance(spec_name, str) and spec_name != "":
            return spec_name
    schema = getattr(response_format, "schema", response_format)
    if isinstance(schema, type):
        return schema.__name__
    if isinstance(schema, dict):
        title = schema.get("title")
        return title if isinstance(title, str) else ""
    return ""


def _tool_outcome(result: object) -> tuple[_ToolStatus, object, str]:
    message = _tool_message(result)
    if message is not None and message.status == "error":
        return "error", None, _error_text(message.content)
    if message is not None:
        return "success", _jsonable(message.content), ""
    if isinstance(result, Command):
        return "success", _jsonable(result.update), ""
    return "success", _jsonable(result), ""


def _tool_message(result: object) -> ToolMessage | None:
    if isinstance(result, ToolMessage):
        return result
    if isinstance(result, Command):
        return _message_in(result.update)
    return None


def _message_in(update: object) -> ToolMessage | None:
    if isinstance(update, dict):
        messages = update.get("messages")
    elif isinstance(update, list | tuple):
        messages = update
    else:
        return None
    if isinstance(messages, ToolMessage):
        return messages
    if isinstance(messages, list | tuple):
        for item in messages:
            if isinstance(item, ToolMessage):
                return item
    return None


def _error_text(content: object) -> str:
    if isinstance(content, str):
        return content
    return json.dumps(_jsonable(content), ensure_ascii=False)


def _usage(message: AIMessage | None) -> dict[str, Any] | None:
    if message is None or message.usage_metadata is None:
        return None
    return dict(message.usage_metadata)


def _metadata(message: AIMessage | None) -> dict[str, Any] | None:
    if message is None or not message.response_metadata:
        return None
    scrubbed = scrub(dict(message.response_metadata))
    return _dict_or_none(scrubbed)


def _dict_or_none(value: object) -> dict[str, Any] | None:
    if isinstance(value, dict) and value:
        return value
    return None


def _structured(value: object) -> object:
    if value is None:
        return None
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return _jsonable(value)


def _model_id(model: object) -> str:
    for name in ("model_name", "model"):
        value = getattr(model, name, None)
        if isinstance(value, str) and value != "":
            return value
    return ""


def _execution(runtime: object | None) -> tuple[str, str]:
    info = getattr(runtime, "execution_info", None) if runtime is not None else None
    if info is None:
        return "", ""
    return _as_text(getattr(info, "run_id", None)), _as_text(
        getattr(info, "thread_id", None)
    )


def _context_text(runtime: object | None, name: str) -> str:
    context = getattr(runtime, "context", None) if runtime is not None else None
    if context is None:
        return ""
    return _as_text(getattr(context, name, None))


def _as_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return str(value)


def _jsonable(value: object) -> object:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return str(value)


def _duration_ms(clock: float) -> int:
    return round((time.perf_counter() - clock) * 1000)


def _now() -> str:
    return datetime.now(UTC).isoformat()
