"""The stop check ends a run without leaving a tool call unanswered."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Sequence
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.agents.arc_chat.agent import (
    CHAT_ROUNDS,
    build_chat_agent,
    turn_config,
)
from agentic_writing_system.agents.binding import ModelBinding
from agentic_writing_system.agents.stop import (
    CANCELLED_BEFORE_TOOL,
    RECURSION_BEFORE_TOOL,
    StopCheckMiddleware,
    TurnControl,
)
from agentic_writing_system.call_log.records import CallLogFilters
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.sql_conversation_store import SqlConversationStore
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.sql_turn_store import SqlTurnStore
from agentic_writing_system.stores.turn_store import Turn
from tests.agents.fakes import ScriptedChatModel
from tests.agents.support import scripted_binding


class FlagReader:
    """A turn row stand-in. Each read counts, and nothing is cached."""

    def __init__(self) -> None:
        self.stopped = False
        self.reads = 0

    def get_turn_sync(self, user_id: str, turn_id: str) -> Turn | None:
        del user_id, turn_id
        self.reads += 1
        return _flag_turn(self.stopped)

    async def get_turn(self, user_id: str, turn_id: str) -> Turn | None:
        del user_id, turn_id
        self.reads += 1
        return _flag_turn(self.stopped)


def _flag_turn(stopped: bool) -> Turn:
    from datetime import UTC, datetime

    return Turn(
        turn_id="turn",
        conversation_id="conversation",
        story_id="story",
        user_id="user",
        run_id="run",
        workflow_run_id="",
        instance_id="instance",
        status="running",
        stop_requested_at=datetime.now(UTC) if stopped else None,
        ended_by=None,
        started_at=datetime.now(UTC),
        finished_at=None,
        error=None,
    )


class GatedModel(ScriptedChatModel):
    """Blocks inside the model call until the test releases it."""

    def __init__(
        self,
        steps: Sequence[AIMessage | Exception],
        started: threading.Event | asyncio.Event,
        release: threading.Event | asyncio.Event,
    ) -> None:
        super().__init__(steps)
        self._started = started
        self._release = release

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Any:
        self._open()
        return super()._generate(messages, stop, run_manager, **kwargs)

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Any:
        await self._aopen()
        return await super()._agenerate(messages, stop, run_manager, **kwargs)

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Any:
        self._open()
        yield from super()._stream(messages, stop, run_manager, **kwargs)

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Any:
        await self._aopen()
        async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
            yield chunk

    def _open(self) -> None:
        if isinstance(self._started, threading.Event):
            self._started.set()
        if isinstance(self._release, threading.Event):
            assert self._release.wait(timeout=5)

    async def _aopen(self) -> None:
        if isinstance(self._started, asyncio.Event):
            self._started.set()
        if isinstance(self._release, asyncio.Event):
            await self._release.wait()


def _calls(*ids: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "remember",
                "args": {"text": call_id},
                "id": call_id,
                "type": "tool_call",
            }
            for call_id in ids
        ],
    )


def _unanswered(messages: Sequence[BaseMessage]) -> list[str]:
    pending: list[str] = []
    for message in messages:
        if isinstance(message, AIMessage):
            pending.extend(
                call_id
                for call in message.tool_calls
                if isinstance(call_id := call.get("id"), str)
            )
        elif isinstance(message, ToolMessage) and message.tool_call_id in pending:
            pending.remove(message.tool_call_id)
    return pending


def _remember(ran: list[str], started: Any, release: Any, *, async_tool: bool) -> Any:
    if async_tool:
        return _async_remember(ran, started, release)
    return _sync_remember(ran, started, release)


def _async_remember(ran: list[str], started: Any, release: Any) -> Any:
    @tool
    async def remember(text: str) -> str:
        """Remember a note."""
        ran.append(text)
        started.set()
        await release.wait()
        return text

    return remember


def _sync_remember(ran: list[str], started: Any, release: Any) -> Any:
    @tool
    def remember(text: str) -> str:
        """Remember a note."""
        ran.append(text)
        started.set()
        assert release.wait(timeout=5)
        return text

    return remember


async def _binding(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    model: BaseChatModel,
    call_log_store: SqlCallLogStore,
) -> ModelBinding:
    assert isinstance(model, ScriptedChatModel)
    return await scripted_binding(
        config_store, secrets_store, user_id, model, call_log_store
    )


def _agent(binding: ModelBinding, control: TurnControl, tool: Any) -> Any:
    return binding.build_agent(
        base_prompt="You are a test.",
        tools=[tool],
        checkpointer=InMemorySaver(),
        stop_check=StopCheckMiddleware(control),
    )


def _config(thread_id: str, limit: int = 40) -> dict[str, Any]:
    return {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": limit,
        "run_id": uuid4(),
    }


@pytest.mark.asyncio
async def test_a_stop_before_the_model_call_never_calls_it(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    reader = FlagReader()
    reader.stopped = True
    control = TurnControl(reader, user_id, turn_id="turn")
    model = ScriptedChatModel([AIMessage(content="should not run")])
    binding = await _binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = _agent(
        binding,
        control,
        _remember([], threading.Event(), threading.Event(), async_tool=True),
    )
    await agent.ainvoke(
        {"messages": [HumanMessage(content="go")]},
        context=binding.context(story_id="story", workflow="chat"),
        config=_config("before"),
    )
    assert model.calls == ()
    assert control.ended_by == "stop"
    assert reader.reads == 1


@pytest.mark.asyncio
async def test_a_stop_during_the_model_call_cancels_both_tools(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    reader = FlagReader()
    control = TurnControl(reader, user_id, turn_id="turn")
    started = asyncio.Event()
    release = asyncio.Event()
    model = GatedModel(
        [_calls("one", "two"), AIMessage(content="next")], started, release
    )
    binding = await _binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    ran: list[str] = []
    idle = asyncio.Event()
    idle.set()
    agent = _agent(binding, control, _remember(ran, idle, idle, async_tool=True))
    context = binding.context(story_id="story", workflow="chat")
    config = _config("during")

    async def run() -> Any:
        return await agent.ainvoke(
            {"messages": [HumanMessage(content="go")]}, context=context, config=config
        )

    task = asyncio.create_task(run())
    await started.wait()
    reader.stopped = True
    release.set()
    result = await task
    assert ran == []
    assert control.ended_by == "stop"
    assert reader.reads >= 2
    messages = result["messages"]
    assert _unanswered(messages) == []
    cancelled = [
        message
        for message in messages
        if isinstance(message, ToolMessage) and message.content == CANCELLED_BEFORE_TOOL
    ]
    assert len(cancelled) == 2
    assert {message.tool_call_id for message in cancelled} == {"one", "two"}
    assert all(message.status == "error" for message in cancelled)
    records = await call_log_store.alist(
        user_id, CallLogFilters(run_id=str(config["run_id"]))
    )
    assert [record.kind for record in records] == ["model_call"]

    await agent.ainvoke(
        {"messages": [HumanMessage(content="again")]},
        context=context,
        config=_config("during"),
    )
    assert _unanswered(model.calls[-1].messages) == []


@pytest.mark.asyncio
async def test_a_stop_during_a_tool_batch_keeps_the_batch(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    reader = FlagReader()
    control = TurnControl(reader, user_id, turn_id="turn")
    started = asyncio.Event()
    release = asyncio.Event()
    model = ScriptedChatModel([_calls("one"), AIMessage(content="should not run")])
    binding = await _binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    ran: list[str] = []
    agent = _agent(binding, control, _remember(ran, started, release, async_tool=True))

    async def run() -> None:
        await agent.ainvoke(
            {"messages": [HumanMessage(content="go")]},
            context=binding.context(story_id="story", workflow="chat"),
            config=_config("batch"),
        )

    task = asyncio.create_task(run())
    await started.wait()
    reader.stopped = True
    release.set()
    await task
    assert ran == ["one"]
    assert len(model.calls) == 1
    assert control.ended_by == "stop"


@pytest.mark.asyncio
async def test_the_recursion_limit_closes_the_thread_without_raising(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    reader = FlagReader()
    control = TurnControl(reader, user_id, turn_id="turn")
    model = ScriptedChatModel([_calls(f"call-{index}") for index in range(6)])
    binding = await _binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    ran: list[str] = []

    @tool
    async def remember(text: str) -> str:
        """Remember a note."""
        ran.append(text)
        return text

    agent = _agent(binding, control, remember)
    result = await agent.ainvoke(
        {"messages": [HumanMessage(content="go")]},
        context=binding.context(story_id="story", workflow="chat"),
        config=_config("limit", limit=8),
    )
    assert control.ended_by == "recursion_limit"
    assert ran
    messages = result["messages"]
    assert _unanswered(messages) == []
    assert any(
        isinstance(message, ToolMessage) and message.content == RECURSION_BEFORE_TOOL
        for message in messages
    )


@pytest.mark.asyncio
async def test_sync_stop_before_the_model_call_never_calls_it(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    reader = FlagReader()
    reader.stopped = True
    control = TurnControl(reader, user_id, turn_id="turn")
    model = ScriptedChatModel([AIMessage(content="should not run")])
    binding = await _binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = _agent(
        binding,
        control,
        _remember([], threading.Event(), threading.Event(), async_tool=False),
    )
    agent.invoke(
        {"messages": [HumanMessage(content="go")]},
        context=binding.context(story_id="story", workflow="chat"),
        config=_config("sync-before"),
    )
    assert model.calls == ()
    assert control.ended_by == "stop"


@pytest.mark.asyncio
async def test_sync_stop_during_the_model_call_cancels_both_tools(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    reader = FlagReader()
    control = TurnControl(reader, user_id, turn_id="turn")
    started = threading.Event()
    release = threading.Event()
    model = GatedModel(
        [_calls("one", "two"), AIMessage(content="next")], started, release
    )
    binding = await _binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    ran: list[str] = []
    idle = threading.Event()
    idle.set()
    agent = _agent(binding, control, _remember(ran, idle, idle, async_tool=False))
    context = binding.context(story_id="story", workflow="chat")
    config = _config("sync-during")
    box: list[Any] = []

    def run() -> None:
        box.append(
            agent.invoke(
                {"messages": [HumanMessage(content="go")]},
                context=context,
                config=config,
            )
        )

    thread = threading.Thread(target=run)
    thread.start()
    assert started.wait(timeout=5)
    reader.stopped = True
    release.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert ran == []
    assert control.ended_by == "stop"
    assert _unanswered(box[0]["messages"]) == []
    agent.invoke(
        {"messages": [HumanMessage(content="again")]},
        context=context,
        config=_config("sync-during"),
    )
    assert _unanswered(model.calls[-1].messages) == []


@pytest.mark.asyncio
async def test_sync_stop_during_a_tool_batch_keeps_the_batch(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    reader = FlagReader()
    control = TurnControl(reader, user_id, turn_id="turn")
    started = threading.Event()
    release = threading.Event()
    model = ScriptedChatModel([_calls("one"), AIMessage(content="should not run")])
    binding = await _binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    ran: list[str] = []
    agent = _agent(binding, control, _remember(ran, started, release, async_tool=False))

    def run() -> None:
        agent.invoke(
            {"messages": [HumanMessage(content="go")]},
            context=binding.context(story_id="story", workflow="chat"),
            config=_config("sync-batch"),
        )

    thread = threading.Thread(target=run)
    thread.start()
    assert started.wait(timeout=5)
    reader.stopped = True
    release.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert ran == ["one"]
    assert len(model.calls) == 1
    assert control.ended_by == "stop"


@pytest.mark.asyncio
async def test_sync_recursion_limit_closes_the_thread_without_raising(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    reader = FlagReader()
    control = TurnControl(reader, user_id, turn_id="turn")
    model = ScriptedChatModel([_calls(f"call-{index}") for index in range(6)])
    binding = await _binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    ran: list[str] = []

    @tool
    def remember(text: str) -> str:
        """Remember a note."""
        ran.append(text)
        return text

    agent = _agent(binding, control, remember)
    result = agent.invoke(
        {"messages": [HumanMessage(content="go")]},
        context=binding.context(story_id="story", workflow="chat"),
        config=_config("sync-limit", limit=8),
    )
    assert control.ended_by == "recursion_limit"
    assert ran
    assert _unanswered(result["messages"]) == []


@pytest.mark.asyncio
async def test_the_async_hook_reads_the_turn_row(
    engine: AsyncEngine,
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    conversations = SqlConversationStore(engine)
    conversation = await conversations.create(user_id, story.story_id)
    turns = SqlTurnStore(engine)
    turn = await turns.start_turn(
        user_id=user_id,
        conversation_id=conversation.conversation_id,
        story_id=story.story_id,
        run_id="run",
        workflow_run_id="",
        instance_id="instance",
    )
    await turns.request_stop(user_id, turn.turn_id)
    control = TurnControl(turns, user_id, turn_id=turn.turn_id)
    model = ScriptedChatModel([AIMessage(content="should not run")])
    binding = await _binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = _agent(
        binding,
        control,
        _remember([], asyncio.Event(), asyncio.Event(), async_tool=True),
    )
    await agent.ainvoke(
        {"messages": [HumanMessage(content="go")]},
        context=binding.context(story_id=story.story_id, workflow="chat"),
        config=_config("row"),
    )
    assert model.calls == ()
    assert control.ended_by == "stop"


@pytest.mark.asyncio
async def test_the_sync_hook_reads_the_turn_row(
    engine: AsyncEngine,
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
    story_store: SqlStoryStore,
) -> None:
    async def prepare() -> tuple[SqlTurnStore, str, str]:
        story = await story_store.create(user_id)
        conversations = SqlConversationStore(engine)
        conversation = await conversations.create(user_id, story.story_id)
        turns = SqlTurnStore(engine)
        turn = await turns.start_turn(
            user_id=user_id,
            conversation_id=conversation.conversation_id,
            story_id=story.story_id,
            run_id="run",
            workflow_run_id="",
            instance_id="instance",
        )
        await turns.request_stop(user_id, turn.turn_id)
        return turns, turn.turn_id, story.story_id

    turns, turn_id, story_id = await prepare()
    control = TurnControl(turns, user_id, turn_id=turn_id)
    model = ScriptedChatModel([AIMessage(content="should not run")])
    binding = await _binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    agent = _agent(
        binding,
        control,
        _remember([], threading.Event(), threading.Event(), async_tool=False),
    )
    agent.invoke(
        {"messages": [HumanMessage(content="go")]},
        context=binding.context(story_id=story_id, workflow="chat"),
        config=_config("sync-row"),
    )
    assert model.calls == ()
    assert control.ended_by == "stop"


@pytest.mark.asyncio
async def test_the_real_recursion_limit_runs_one_batch_per_round(
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    steps = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "read_framing",
                    "args": {},
                    "id": f"call-{index}",
                    "type": "tool_call",
                }
            ],
        )
        for index in range(CHAT_ROUNDS + 1)
    ]
    model = ScriptedChatModel(steps)
    binding = await _binding(
        config_store, secrets_store, user_id, model, call_log_store
    )
    control = TurnControl(None, user_id)
    agent = build_chat_agent(binding, story_store, InMemorySaver(), control)
    result = await agent.ainvoke(
        {"messages": [HumanMessage(content="go")]},
        context=binding.context(story_id=story.story_id, workflow="chat"),
        config=turn_config(thread_id="forty", run_id=uuid4()),
    )
    assert control.ended_by == "recursion_limit"
    messages = result["messages"]
    ran = [
        message
        for message in messages
        if isinstance(message, ToolMessage) and message.content != RECURSION_BEFORE_TOOL
    ]
    assert len(ran) == CHAT_ROUNDS
    assert _unanswered(messages) == []
    last = next(
        message
        for message in reversed(messages)
        if isinstance(message, AIMessage) and message.tool_calls
    )
    answered = {
        message.tool_call_id for message in messages if isinstance(message, ToolMessage)
    }
    assert [call.get("id") for call in last.tool_calls] == [f"call-{CHAT_ROUNDS}"]
    assert all(call.get("id") in answered for call in last.tool_calls)
