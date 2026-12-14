"""The call log records the request the model saw, and each attempt."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Collection
from datetime import datetime
from typing import Any, cast

import httpx
import pytest
from langchain.agents.structured_output import (
    ProviderStrategy,
    StructuredOutputValidationError,
)
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

from agentic_writing_system.agents.binding import ModelBinding, ModelBindings
from agentic_writing_system.agents.call_logging import ContentFiltered
from agentic_writing_system.call_log.records import (
    CallLogFilters,
    CallOutcome,
    CallRecord,
    CallRecords,
    ListCursor,
    ModelCallRecord,
    ToolCallRecord,
)
from agentic_writing_system.call_log.store import CallLogStore
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.stores.config_store import ConfigStore
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from tests.agents.fakes import ScriptedChatModel
from tests.agents.support import scripted_binding, state_messages

_PREFIX = "STANDING-PREFIX"
_BASE = "You are the arc agent."


def _payload(text: str = "hello") -> dict[str, list[HumanMessage]]:
    return {"messages": [HumanMessage(content=text)]}


def _config(run_id: str, thread_id: str | None = None) -> RunnableConfig:
    # LangGraph stores str(config["run_id"]). The typed dict says UUID.
    raw: dict[str, Any] = {"run_id": run_id}
    if thread_id is not None:
        raw["configurable"] = {"thread_id": thread_id}
    return cast(RunnableConfig, raw)


async def _owned(store: SqlCallLogStore, user_id: str, run_id: str) -> CallRecords:
    found = await store.alist(user_id, CallLogFilters(run_id=run_id))
    found.reverse()
    return found


def _models(records: list[CallRecord]) -> list[ModelCallRecord]:
    return [record for record in records if isinstance(record, ModelCallRecord)]


def _tools(records: list[CallRecord]) -> list[ToolCallRecord]:
    return [record for record in records if isinstance(record, ToolCallRecord)]


async def test_the_record_is_the_request_and_its_attribution(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    model = ScriptedChatModel(
        [AIMessage(content="plain"), AIMessage(content="threaded")]
    )
    binding = await scripted_binding(
        config_store,
        secrets_store,
        user_id,
        model,
        call_log_store,
        prefix=_PREFIX,
        temperature=0.2,
        max_tokens=12,
        reasoning_effort="low",
    )
    context = binding.context(
        story_id="story-1", workflow="planning", workflow_run_id="wf-1"
    )
    agent = binding.build_agent(base_prompt=_BASE)
    agent.invoke(_payload(), context=context, config=_config("run-plain"))
    threaded = binding.build_agent(base_prompt=_BASE, checkpointer=InMemorySaver())
    threaded.invoke(
        _payload(),
        context=context,
        config=_config("run-thread", "thread-9"),
    )

    plain = _models(await _owned(call_log_store, user_id, "run-plain"))
    assert len(plain) == 1
    record = plain[0]
    assert record.status == "success"
    assert record.prompt_messages[0].role == "system"
    assert record.prompt_messages[0].content == [
        {"type": "text", "text": _PREFIX},
        {"type": "text", "text": _BASE},
    ]
    assert record.prompt_messages[1].role == "user"
    assert record.prompt_messages[1].content == "hello"
    assert record.run_id == "run-plain"
    assert record.thread_id == ""
    assert record.workflow_run_id == "wf-1"
    assert record.story_id == "story-1"
    assert record.workflow == "planning"
    assert record.user_id == user_id
    assert record.node_id == "chat"
    assert record.config_id == binding.config.id
    assert record.config_model == binding.config.model
    assert record.model == model.model_name
    assert record.temperature == 0.2
    assert record.max_tokens == 12
    assert record.reasoning_effort == "low"
    assert record.instance_id == "test-instance"
    assert record.response_text == "plain"
    assert record.duration_ms is not None
    assert record.finished_at != ""
    assert record.error == ""

    threaded_records = _models(await _owned(call_log_store, user_id, "run-thread"))
    assert len(threaded_records) == 1
    assert threaded_records[0].thread_id == "thread-9"


async def test_retries_are_separate_records_and_an_exhausted_retry_raises(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    recovered = ScriptedChatModel(
        [
            httpx.ConnectError("first outage"),
            httpx.ConnectError("second outage"),
            AIMessage(content="recovered"),
        ]
    )
    binding = await scripted_binding(
        config_store, secrets_store, user_id, recovered, call_log_store
    )
    agent = binding.build_agent(base_prompt=_BASE)
    agent.invoke(_payload(), context=binding.context(), config=_config("run-recover"))
    records = _models(await _owned(call_log_store, user_id, "run-recover"))
    assert [record.status for record in records] == ["error", "error", "success"]
    assert records[0].error == "ConnectError: first outage"
    assert records[1].error == "ConnectError: second outage"
    assert records[0].duration_ms is not None
    assert records[1].duration_ms is not None
    assert records[2].response_text == "recovered"
    assert all(record.run_id == "run-recover" for record in records)

    errors = [httpx.ConnectError("still down") for _ in range(3)]
    exhausted = ScriptedChatModel(errors)
    binding = await scripted_binding(
        config_store, secrets_store, user_id, exhausted, call_log_store
    )
    agent = binding.build_agent(base_prompt=_BASE)
    with pytest.raises(httpx.ConnectError) as failure:
        agent.invoke(
            _payload(), context=binding.context(), config=_config("run-give-up")
        )
    assert failure.value is errors[2]
    given_up = _models(await _owned(call_log_store, user_id, "run-give-up"))
    assert [record.status for record in given_up] == ["error", "error", "error"]
    assert all(record.error == "ConnectError: still down" for record in given_up)
    assert all(record.response_text == "" for record in given_up)


async def test_a_cancelled_model_call_is_finished_as_an_error(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    started = asyncio.Event()
    model = _HangingModel(started)
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = binding.build_agent(base_prompt=_BASE)
    task = asyncio.create_task(
        agent.ainvoke(
            _payload(), context=binding.context(), config=_config("run-cancel")
        )
    )
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=5)
    assert task.cancelled()
    records = _models(await _owned(call_log_store, user_id, "run-cancel"))
    assert len(records) == 1
    assert records[0].status == "error"
    assert records[0].error == "CancelledError"
    assert records[0].response_text == ""


async def test_a_non_transient_failure_is_one_record_and_the_same_exception(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    exc = RuntimeError("no such model")
    model = ScriptedChatModel([exc])
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = binding.build_agent(base_prompt=_BASE)
    with pytest.raises(RuntimeError) as caught:
        agent.invoke(_payload(), context=binding.context(), config=_config("run-once"))
    assert caught.value is exc
    records = _models(await _owned(call_log_store, user_id, "run-once"))
    assert len(records) == 1
    assert records[0].status == "error"
    assert records[0].error == "RuntimeError: no such model"


async def test_invoke_ainvoke_and_astream_each_finish_one_record(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    model = ScriptedChatModel(
        [
            AIMessage(content="sync-reply"),
            AIMessage(content="async-reply"),
            AIMessage(content="stream-reply-complete"),
        ]
    )
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = binding.build_agent(base_prompt=_BASE)
    context = binding.context()
    agent.invoke(_payload(), context=context, config=_config("run-sync"))
    await agent.ainvoke(_payload(), context=context, config=_config("run-async"))
    streamed = [
        chunk
        async for chunk in agent.astream(
            _payload(),
            context=context,
            config=_config("run-stream"),
            stream_mode="messages",
        )
    ]
    assert streamed
    for run_id, text in (
        ("run-sync", "sync-reply"),
        ("run-async", "async-reply"),
        ("run-stream", "stream-reply-complete"),
    ):
        records = _models(await _owned(call_log_store, user_id, run_id))
        assert len(records) == 1
        assert records[0].status == "success"
        assert records[0].response_text == text


async def test_a_tool_call_is_a_child_record(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    model = ScriptedChatModel(
        [
            _call("echo", {"text": "hi"}, "call_1"),
            AIMessage(content="done"),
        ]
    )
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = binding.build_agent(base_prompt=_BASE, tools=[_echo()])
    agent.invoke(_payload(), context=binding.context(), config=_config("run-tool"))
    records = await _owned(call_log_store, user_id, "run-tool")
    models = _models(records)
    tools = _tools(records)
    assert len(models) == 2
    assert len(tools) == 1
    requested = models[0].response_tool_calls
    assert len(requested) == 1
    assert requested[0].id == "call_1"
    assert requested[0].name == "echo"
    assert requested[0].args == {"text": "hi"}
    assert tools[0].tool_call_id == "call_1"
    assert tools[0].parent_call_id == models[0].call_id
    assert tools[0].arguments == {"text": "hi"}
    assert tools[0].result == "hi"
    assert tools[0].status == "success"
    assert tools[0].run_id == "run-tool"
    assert "echo" in models[0].tools


async def test_a_tool_error_message_and_a_raised_tool_are_recorded(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    refused = ScriptedChatModel(
        [_call("refuse", {"text": "x"}, "call_r"), AIMessage(content="after")]
    )
    binding = await scripted_binding(
        config_store, secrets_store, user_id, refused, call_log_store
    )
    agent = binding.build_agent(base_prompt=_BASE, tools=[_refuse()])
    await agent.ainvoke(
        _payload(), context=binding.context(), config=_config("run-refuse")
    )
    refused_tools = _tools(await _owned(call_log_store, user_id, "run-refuse"))
    assert len(refused_tools) == 1
    assert refused_tools[0].status == "error"
    assert refused_tools[0].error == "nope"
    assert refused_tools[0].result is None

    blown = ScriptedChatModel([_call("boom", {"text": "x"}, "call_b")])
    binding = await scripted_binding(
        config_store, secrets_store, user_id, blown, call_log_store
    )
    agent = binding.build_agent(base_prompt=_BASE, tools=[_boom()])
    with pytest.raises(RuntimeError, match="tool blew up"):
        agent.invoke(_payload(), context=binding.context(), config=_config("run-boom"))
    blown_tools = _tools(await _owned(call_log_store, user_id, "run-boom"))
    assert len(blown_tools) == 1
    assert blown_tools[0].status == "error"
    assert blown_tools[0].error == "RuntimeError: tool blew up"
    assert blown_tools[0].parent_call_id != ""


async def test_a_structured_response_keeps_the_schema_name_and_the_data(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    model = ScriptedChatModel([_call("Score", {"score": 4}, "call_s")])
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = binding.build_agent(base_prompt=_BASE, response_format=Score)
    agent.invoke(_payload(), context=binding.context(), config=_config("run-score"))
    records = _models(await _owned(call_log_store, user_id, "run-score"))
    assert len(records) == 1
    assert records[0].response_schema == "Score"
    assert records[0].structured_response == {"score": 4}


async def test_a_structured_output_failure_keeps_the_model_message(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    raw = "{outline: leave at dusk}"
    model = ScriptedChatModel(
        [
            AIMessage(
                content=raw,
                usage_metadata={
                    "input_tokens": 3,
                    "output_tokens": 2,
                    "total_tokens": 5,
                },
                response_metadata={"finish_reason": "stop", "api_key": "secret-a"},
            )
        ]
    )
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = binding.build_agent(
        base_prompt=_BASE, response_format=ProviderStrategy(Outline)
    )
    with pytest.raises(StructuredOutputValidationError):
        agent.invoke(
            _payload(), context=binding.context(), config=_config("run-bad-json")
        )
    records = _models(await _owned(call_log_store, user_id, "run-bad-json"))
    assert len(records) == 1
    assert records[0].status == "error"
    assert records[0].response_text == raw
    assert records[0].structured_response is None
    assert records[0].response_tool_calls == []
    assert records[0].usage == {
        "input_tokens": 3,
        "output_tokens": 2,
        "total_tokens": 5,
    }
    metadata = records[0].response_metadata
    assert metadata is not None
    assert metadata["finish_reason"] == "stop"
    assert metadata["api_key"] == "[redacted]"
    assert records[0].error.startswith("StructuredOutputValidationError:")


@pytest.mark.parametrize("invoke", ["invoke", "ainvoke"])
async def test_a_content_filter_is_an_error_and_is_not_retried(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
    invoke: str,
) -> None:
    model = ScriptedChatModel(
        [
            AIMessage(
                content="",
                usage_metadata={
                    "input_tokens": 11,
                    "output_tokens": 0,
                    "total_tokens": 11,
                },
                response_metadata={
                    "finish_reason": "content_filter",
                    "cost": 0.01376,
                },
            )
        ]
    )
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = binding.build_agent(base_prompt=_BASE)
    run_id = f"run-filter-{invoke}"
    with pytest.raises(ContentFiltered, match="content filter"):
        if invoke == "ainvoke":
            await agent.ainvoke(
                _payload(), context=binding.context(), config=_config(run_id)
            )
        else:
            agent.invoke(_payload(), context=binding.context(), config=_config(run_id))
    assert len(model.calls) == 1
    records = _models(await _owned(call_log_store, user_id, run_id))
    assert len(records) == 1
    record = records[0]
    assert record.status == "error"
    assert record.response_text == ""
    assert record.response_tool_calls == []
    assert record.usage == {
        "input_tokens": 11,
        "output_tokens": 0,
        "total_tokens": 11,
    }
    metadata = record.response_metadata
    assert metadata is not None
    assert metadata["finish_reason"] == "content_filter"
    assert metadata["cost"] == 0.01376
    assert (
        record.error
        == "ContentFiltered: The provider's content filter stopped the response."
    )


async def test_secret_keys_are_redacted_and_token_counts_are_kept(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    model = ScriptedChatModel(
        [
            AIMessage(
                content="ok",
                usage_metadata={
                    "input_tokens": 5,
                    "output_tokens": 6,
                    "total_tokens": 11,
                },
                response_metadata={
                    "token_usage": {"prompt_tokens": 5, "completion_tokens": 6},
                    "nested": {
                        "api_key": "secret-a",
                        "Authorization": "Bearer x",
                        "items": [{"x_api_key": "k", "refresh_token": "r", "kept": 1}],
                    },
                },
            )
        ]
    )
    binding = await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = binding.build_agent(base_prompt=_BASE)
    agent.invoke(_payload(), context=binding.context(), config=_config("run-scrub"))
    records = _models(await _owned(call_log_store, user_id, "run-scrub"))
    metadata = records[0].response_metadata
    assert metadata is not None
    assert metadata["token_usage"] == {"prompt_tokens": 5, "completion_tokens": 6}
    nested = metadata["nested"]
    assert isinstance(nested, dict)
    assert nested["api_key"] == "[redacted]"
    assert nested["Authorization"] == "[redacted]"
    items = nested["items"]
    assert isinstance(items, list)
    assert items[0] == {
        "x_api_key": "[redacted]",
        "refresh_token": "[redacted]",
        "kept": 1,
    }
    assert records[0].usage == {
        "input_tokens": 5,
        "output_tokens": 6,
        "total_tokens": 11,
    }


async def test_a_store_failure_does_not_replace_the_model(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR)
    started = _Faulty(call_log_store, start=True)
    model = ScriptedChatModel([AIMessage(content="still here")])
    binding = await _faulty_binding(
        config_store, secrets_store, user_id, model, started
    )
    agent = binding.build_agent(base_prompt=_BASE)
    result = state_messages(
        await agent.ainvoke(
            _payload("UNIQUE-PROMPT-TEXT"),
            context=binding.context(),
            config=_config("run-start"),
        )
    )
    assert result[-1].content == "still here"
    landed = _models(await _owned(call_log_store, user_id, "run-start"))
    assert len(landed) == 1
    assert landed[0].status == "success"
    assert landed[0].response_text == "still here"
    assert landed[0].prompt_messages[-1].content == "UNIQUE-PROMPT-TEXT"
    assert "UNIQUE-PROMPT-TEXT" not in caplog.text
    assert "still here" not in caplog.text

    finishing = _Faulty(call_log_store, finish=True)
    model = ScriptedChatModel([AIMessage(content="after a failed finish")])
    binding = await _faulty_binding(
        config_store, secrets_store, user_id, model, finishing
    )
    agent = binding.build_agent(base_prompt=_BASE)
    result = state_messages(
        agent.invoke(
            _payload(), context=binding.context(), config=_config("run-finish")
        )
    )
    assert result[-1].content == "after a failed finish"

    exc = RuntimeError("model broke")
    model = ScriptedChatModel([exc])
    binding = await _faulty_binding(
        config_store, secrets_store, user_id, model, finishing
    )
    agent = binding.build_agent(base_prompt=_BASE)
    with pytest.raises(RuntimeError) as caught:
        agent.invoke(_payload(), context=binding.context(), config=_config("run-both"))
    assert caught.value is exc


class _HangingModel(ScriptedChatModel):
    """Waits inside the model call so a test can cancel that task."""

    def __init__(self, started: asyncio.Event) -> None:
        super().__init__([AIMessage(content="unused")])
        self._started = started

    async def _agenerate(
        self,
        messages: list[Any],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Any:
        del messages, stop, run_manager, kwargs
        self._started.set()
        await asyncio.Event().wait()
        msg = "the model call should have been cancelled"
        raise AssertionError(msg)


class Score(BaseModel):
    """A one-shot score."""

    score: int


class Outline(BaseModel):
    """A one-shot outline, used to force provider-side JSON."""

    outline: str


class _Faulty:
    """A real store whose start or finish raises. The other operations delegate."""

    def __init__(
        self, inner: SqlCallLogStore, *, start: bool = False, finish: bool = False
    ) -> None:
        self._inner = inner
        self._start = start
        self._finish = finish

    def start(self, record: ModelCallRecord) -> None:
        if self._start:
            raise RuntimeError("start failed")
        self._inner.start(record)

    async def astart(self, record: ModelCallRecord) -> None:
        if self._start:
            raise RuntimeError("start failed")
        await self._inner.astart(record)

    def finish(self, call_id: str, outcome: CallOutcome) -> None:
        if self._finish:
            raise RuntimeError("finish failed")
        self._inner.finish(call_id, outcome)

    async def afinish(self, call_id: str, outcome: CallOutcome) -> None:
        if self._finish:
            raise RuntimeError("finish failed")
        await self._inner.afinish(call_id, outcome)

    def add(self, record: ModelCallRecord | ToolCallRecord) -> None:
        self._inner.add(record)

    async def aadd(self, record: ModelCallRecord | ToolCallRecord) -> None:
        await self._inner.aadd(record)

    def get(self, user_id: str, call_id: str) -> CallRecord | None:
        return self._inner.get(user_id, call_id)

    async def aget(self, user_id: str, call_id: str) -> CallRecord | None:
        return await self._inner.aget(user_id, call_id)

    def list(
        self,
        user_id: str,
        filters: CallLogFilters | None = None,
        *,
        limit: int | None = None,
        before: ListCursor | None = None,
    ) -> CallRecords:
        return self._inner.list(user_id, filters, limit=limit, before=before)

    async def alist(
        self,
        user_id: str,
        filters: CallLogFilters | None = None,
        *,
        limit: int | None = None,
        before: ListCursor | None = None,
    ) -> CallRecords:
        return await self._inner.alist(user_id, filters, limit=limit, before=before)

    def delete(
        self,
        user_id: str | None,
        excluding: Collection[str],
        live_instance_ids: Collection[str],
        older_than: datetime | None = None,
    ) -> int:
        return self._inner.delete(user_id, excluding, live_instance_ids, older_than)

    async def adelete(
        self,
        user_id: str | None,
        excluding: Collection[str],
        live_instance_ids: Collection[str],
        older_than: datetime | None = None,
    ) -> int:
        return await self._inner.adelete(
            user_id, excluding, live_instance_ids, older_than
        )


async def _faulty_binding(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    model: ScriptedChatModel,
    call_log: CallLogStore,
) -> ModelBinding:
    await secrets_store.set(user_id, "sk-test-not-a-real-key")

    def factory(config: ModelConfig, key: str) -> ScriptedChatModel:
        del config, key
        return model

    return await ModelBindings(
        config_store,
        secrets_store,
        call_log,
        "test-instance",
        chat_model_factory=factory,
        retry_initial_delay=0.0,
    ).resolve(user_id, "chat")


def _call(name: str, args: dict[str, object], call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def _echo() -> BaseTool:
    @tool
    def echo(text: str) -> str:
        """Return the text unchanged."""
        return text

    return _as_tool(echo)


def _refuse() -> BaseTool:
    @tool
    def refuse(text: str) -> ToolMessage:
        """Refuse the request."""
        del text
        return ToolMessage(content="nope", tool_call_id="call_r", status="error")

    return _as_tool(refuse)


def _boom() -> BaseTool:
    @tool
    def boom(text: str) -> str:
        """Raise."""
        del text
        raise RuntimeError("tool blew up")

    return _as_tool(boom)


def _as_tool(value: object) -> BaseTool:
    if not isinstance(value, BaseTool):
        msg = "tool decorator did not return a tool"
        raise AssertionError(msg)
    return value
