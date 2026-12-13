"""Conversation and turn endpoints, against the fake model, in process."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agentic_writing_system.agents.arc_chat.agent import NODE_ID, build_chat_agent
from agentic_writing_system.agents.stop import RESULT_NOT_RECORDED, TurnControl
from agentic_writing_system.api.app import create_app
from agentic_writing_system.call_log.records import CallLogFilters
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.engine import create_app_engine
from agentic_writing_system.stores.sql_turn_store import SqlTurnStore
from agentic_writing_system.stores.users import LOCAL_USER_ID
from agentic_writing_system.turns.buffer import TurnBuffer
from agentic_writing_system.turns.events import INTERRUPTED
from agentic_writing_system.turns.run import TurnRun
from tests.agents.fakes import ScriptedChatModel


class WaitingModel(ScriptedChatModel):
    """Blocks inside the model call until the test releases it."""

    def __init__(
        self,
        steps: list[AIMessage | Exception],
        entered: asyncio.Event,
        release: asyncio.Event,
    ) -> None:
        super().__init__(steps)
        self._entered = entered
        self._release = release

    async def _astream(
        self,
        messages: list[Any],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> AsyncIterator[Any]:
        self._entered.set()
        await self._release.wait()
        async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
            yield chunk

    async def _agenerate(
        self,
        messages: list[Any],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Any:
        self._entered.set()
        await self._release.wait()
        return await super()._agenerate(messages, stop, run_manager, **kwargs)


class BlockOnSecondCall(ScriptedChatModel):
    """Runs the first scripted step, then waits inside the next model call."""

    def __init__(
        self,
        steps: list[AIMessage | Exception],
        entered: asyncio.Event,
        release: asyncio.Event,
    ) -> None:
        super().__init__(steps)
        self._entered = entered
        self._release = release
        self._started = 0

    async def _astream(
        self,
        messages: list[Any],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> AsyncIterator[Any]:
        self._started += 1
        if self._started >= 2:
            self._entered.set()
            await self._release.wait()
        async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
            yield chunk

    async def _agenerate(
        self,
        messages: list[Any],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Any:
        self._started += 1
        if self._started >= 2:
            self._entered.set()
            await self._release.wait()
        return await super()._agenerate(messages, stop, run_manager, **kwargs)


class StopAwareModel(ScriptedChatModel):
    """Blocks until the turn row has a stop time, then returns its script."""

    def __init__(
        self,
        steps: list[AIMessage | Exception],
        turns: SqlTurnStore,
        turn_id: dict[str, str],
    ) -> None:
        super().__init__(steps)
        self._turns = turns
        self._turn_id = turn_id
        self._entered = asyncio.Event()

    async def _astream(
        self,
        messages: list[Any],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> AsyncIterator[Any]:
        self._entered.set()
        await self._until_stopped()
        async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
            yield chunk

    async def _agenerate(
        self,
        messages: list[Any],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Any:
        self._entered.set()
        await self._until_stopped()
        return await super()._agenerate(messages, stop, run_manager, **kwargs)

    async def _until_stopped(self) -> None:
        while True:
            turn_id = self._turn_id.get("id")
            if turn_id is not None:
                current = await self._turns.get_turn(LOCAL_USER_ID, turn_id)
                if current is not None and current.stop_requested_at is not None:
                    return
            await asyncio.sleep(0.01)


class Holder:
    model: ScriptedChatModel


def _tool_call() -> AIMessage:
    return AIMessage(
        content="Adding Mara.",
        tool_calls=[
            {
                "name": "create_entity",
                "args": {"name": "Mara"},
                "id": "call-mara",
                "type": "tool_call",
            }
        ],
    )


def _parse_sse(body: bytes) -> list[tuple[str, str, dict[str, Any]]]:
    events: list[tuple[str, str, dict[str, Any]]] = []
    for block in body.decode().split("\n\n"):
        if not block.strip() or block.lstrip().startswith(":"):
            continue
        event_name = ""
        event_id = ""
        data = ""
        for line in block.split("\n"):
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("id:"):
                event_id = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data = line.split(":", 1)[1].strip()
        if event_name:
            payload = json.loads(data) if data else {}
            events.append((event_id, event_name, payload))
    return events


@pytest.fixture
async def holder() -> Holder:
    return Holder()


@pytest.fixture
async def app(settings: Settings, holder: Holder) -> AsyncIterator[Any]:
    application = create_app(
        settings,
        chat_model_factory=lambda _config, _key: holder.model,
        retry_initial_delay=0.0,
        buffer_grace_seconds=30.0,
        heartbeat_interval_seconds=3600.0,
        shutdown_grace_seconds=0.5,
    )
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app: Any) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test", timeout=5
    ) as http:
        yield http


async def _story(client: AsyncClient) -> str:
    response = await client.post("/api/stories")
    assert response.status_code == 201
    story_id = response.json()["id"]
    assert isinstance(story_id, str)
    return story_id


async def _conversation(client: AsyncClient, story_id: str) -> str:
    response = await client.post(f"/api/stories/{story_id}/conversations")
    assert response.status_code == 201
    conversation_id = response.json()["conversation_id"]
    assert isinstance(conversation_id, str)
    return conversation_id


async def _key(client: AsyncClient) -> None:
    response = await client.put("/api/key", json={"key": "sk-test-not-a-real-key"})
    assert response.status_code == 200


async def _until(client: AsyncClient, turn_id: str, status: str) -> dict[str, Any]:
    last: dict[str, Any] = {}
    for _ in range(50):
        response = await client.get(f"/api/turns/{turn_id}")
        assert response.status_code == 200
        last = response.json()
        if last["status"] == status:
            return last
        await asyncio.sleep(0.01)
    msg = f"turn stayed {last.get('status')}"
    raise AssertionError(msg)


@pytest.mark.asyncio
async def test_a_turn_streams_a_commit_and_the_buffer_replays_it(
    client: AsyncClient, holder: Holder
) -> None:
    holder.model = ScriptedChatModel([_tool_call(), AIMessage(content="Mara is in.")])
    await _key(client)
    story_id = await _story(client)
    conversation_id = await _conversation(client, story_id)
    async with client.stream(
        "POST",
        f"/api/conversations/{conversation_id}/turns",
        json={"message": "Add Mara."},
        headers={"Accept": "text/event-stream"},
    ) as response:
        assert response.status_code == 201
        turn_id = response.headers["turn-id"]
        events = _parse_sse(await response.aread())
    names = [name for _event_id, name, _data in events]
    assert names[0] == "started"
    assert events[0][2]["turn_id"] == turn_id
    result_at = names.index("tool_result")
    assert names[result_at + 1] == "commit"
    assert events[result_at][2]["tool_call_id"] == "call-mara"
    assert events[result_at + 1][2]["tool_call_id"] == "call-mara"
    assert events[result_at + 1][2]["record_ids"]
    assert names[-1] == "done"
    text = "".join(
        data["text"] for _i, name, data in events if name == "assistant_delta"
    )
    assert text.count("Mara is in.") == 1
    replay = await client.get(f"/api/turns/{turn_id}/events")
    assert replay.status_code == 200
    assert _parse_sse(replay.content) == events
    row = await client.get(f"/api/turns/{turn_id}")
    assert row.json()["status"] == "success"


@pytest.mark.asyncio
async def test_an_exhausted_transient_failure_ends_the_turn_as_an_error(
    client: AsyncClient, holder: Holder
) -> None:
    holder.model = ScriptedChatModel(
        [httpx.ConnectError("still down") for _ in range(3)]
    )
    await _key(client)
    story_id = await _story(client)
    conversation_id = await _conversation(client, story_id)
    async with client.stream(
        "POST",
        f"/api/conversations/{conversation_id}/turns",
        json={"message": "Hello"},
        headers={"Accept": "text/event-stream"},
    ) as response:
        assert response.status_code == 201
        turn_id = response.headers["turn-id"]
        events = _parse_sse(await response.aread())
    names = [name for _event_id, name, _data in events]
    assert names[0] == "started"
    assert names[-1] == "error"
    assert events[-1][2]["message"] == "ConnectError: still down"
    row = await client.get(f"/api/turns/{turn_id}")
    assert row.json()["status"] == "error"
    assert row.json()["error"] == "ConnectError: still down"
    detail = await client.get(f"/api/conversations/{conversation_id}")
    assert detail.json()["transcript"] == [{"type": "user", "text": "Hello"}]


@pytest.mark.asyncio
async def test_a_gone_buffer_yields_the_terminal_event_from_the_row(
    client: AsyncClient, holder: Holder, app: Any
) -> None:
    holder.model = ScriptedChatModel([AIMessage(content="Hello.")])
    await _key(client)
    conversation_id = await _conversation(client, await _story(client))
    started = await client.post(
        f"/api/conversations/{conversation_id}/turns", json={"message": "Hi"}
    )
    assert started.status_code == 201
    turn_id = started.json()["turn_id"]
    await _until(client, turn_id, "success")
    app.state.turn_buffers.drop(turn_id)
    replay = await client.get(f"/api/turns/{turn_id}/events")
    assert _parse_sse(replay.content) == [("1", "done", {})]


@pytest.mark.asyncio
async def test_a_second_prompt_is_refused_while_one_runs_and_a_stop_ends_it(
    client: AsyncClient, holder: Holder
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    holder.model = WaitingModel(
        [_tool_call(), AIMessage(content="After.")], entered, release
    )
    await _key(client)
    conversation_id = await _conversation(client, await _story(client))
    try:
        first = await client.post(
            f"/api/conversations/{conversation_id}/turns", json={"message": "Add Mara."}
        )
        assert first.status_code == 201
        turn_id = first.json()["turn_id"]
        await asyncio.wait_for(entered.wait(), timeout=2)
        second = await client.post(
            f"/api/conversations/{conversation_id}/turns", json={"message": "Again."}
        )
        assert second.status_code == 409
        assert second.json()["turn_id"] == turn_id
        stopped = await client.post(f"/api/turns/{turn_id}/stop")
        assert stopped.status_code == 202
        assert stopped.json()["status"] == "running"
        assert stopped.json()["stop_requested_at"] is not None
    finally:
        release.set()
    row = await _until(client, turn_id, "cancelled")
    assert row["ended_by"] == "stop"
    again = await client.post(
        f"/api/conversations/{conversation_id}/turns", json={"message": "Next."}
    )
    assert again.status_code == 201
    await _until(client, again.json()["turn_id"], "success")


@pytest.mark.asyncio
async def test_no_key_is_422_and_writes_no_turn(client: AsyncClient, app: Any) -> None:
    conversation_id = await _conversation(client, await _story(client))
    refused = await client.post(
        f"/api/conversations/{conversation_id}/turns", json={"message": "Hello"}
    )
    assert refused.status_code == 422
    assert refused.json() == {"detail": "No OpenRouter API key is set."}
    detail = await client.get(f"/api/conversations/{conversation_id}")
    assert detail.json()["turn_id"] is None
    turns = await app.state.turn_store.list_turns(LOCAL_USER_ID, conversation_id)
    assert turns == []


@pytest.mark.asyncio
async def test_the_transcript_keeps_the_typed_text_and_the_log_keeps_the_note(
    client: AsyncClient, holder: Holder, app: Any
) -> None:
    holder.model = ScriptedChatModel([AIMessage(content="Seen.")])
    await _key(client)
    story_id = await _story(client)
    conversation_id = await _conversation(client, story_id)
    started = await client.post(
        f"/api/conversations/{conversation_id}/turns",
        json={"message": "Hello", "record_id": "ev_storm"},
    )
    turn_id = started.json()["turn_id"]
    row = await _until(client, turn_id, "success")
    detail = await client.get(f"/api/conversations/{conversation_id}")
    body = detail.json()
    assert body["transcript"][0] == {"type": "user", "text": "Hello"}
    assert "ev_storm" not in body["transcript"][0]["text"]
    records = await app.state.call_log.alist(
        LOCAL_USER_ID, CallLogFilters(run_id=row["run_id"])
    )
    contents = [
        message.content
        for record in records
        if record.kind == "model_call"
        for message in record.prompt_messages
    ]
    rendered = json.dumps(contents)
    assert "Hello" in rendered
    assert "The writer has the record ev_storm selected." in rendered
    assert {record.workflow_run_id for record in records} == {""}


@pytest.mark.asyncio
async def test_a_turn_logs_the_workflow_run_id_it_was_given(
    client: AsyncClient, holder: Holder, app: Any
) -> None:
    holder.model = ScriptedChatModel([AIMessage(content="Noted.")])
    await _key(client)
    story_id = await _story(client)
    conversation_id = await _conversation(client, story_id)
    binding = await app.state.bindings.resolve(LOCAL_USER_ID, NODE_ID)
    control = TurnControl(app.state.turn_store, LOCAL_USER_ID)
    agent = build_chat_agent(
        binding, app.state.story_store, app.state.checkpointer, control
    )
    run_id = uuid4()
    turn = await app.state.turn_store.start_turn(
        user_id=LOCAL_USER_ID,
        conversation_id=conversation_id,
        story_id=story_id,
        run_id=str(run_id),
        workflow_run_id="eval-run-1",
        instance_id=app.state.instance_id,
    )
    control.turn_id = turn.turn_id
    buffer = TurnBuffer()
    app.state.turn_buffers.add(turn.turn_id, buffer)
    await TurnRun(
        agent=agent,
        binding=binding,
        story_id=story_id,
        conversation_id=conversation_id,
        message=HumanMessage(content="Hello"),
        run_id=run_id,
        control=control,
        turns=app.state.turn_store,
        user_id=LOCAL_USER_ID,
        turn_id=turn.turn_id,
        buffer=buffer,
        buffers=app.state.turn_buffers,
        secrets=app.state.secrets_store,
        workflow_run_id=turn.workflow_run_id,
    ).run()
    records = await app.state.call_log.alist(
        LOCAL_USER_ID, CallLogFilters(run_id=str(run_id))
    )
    assert records
    assert {record.workflow_run_id for record in records} == {"eval-run-1"}
    finished = await client.get(f"/api/turns/{turn.turn_id}")
    assert finished.json()["status"] == "success"


@pytest.mark.asyncio
async def test_deleting_a_story_with_a_running_turn_is_refused(
    client: AsyncClient, holder: Holder
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    holder.model = WaitingModel([AIMessage(content="Later.")], entered, release)
    await _key(client)
    story_id = await _story(client)
    conversation_id = await _conversation(client, story_id)
    turn_id = ""
    try:
        started = await client.post(
            f"/api/conversations/{conversation_id}/turns", json={"message": "Hi"}
        )
        assert started.status_code == 201
        turn_id = started.json()["turn_id"]
        await asyncio.wait_for(entered.wait(), timeout=2)
        refused = await client.delete(f"/api/stories/{story_id}")
        assert refused.status_code == 409
        assert refused.json() == {
            "detail": "A turn is already running.",
            "turn_id": turn_id,
        }
        assert (await client.get(f"/api/stories/{story_id}")).status_code == 200
        still = await client.get(f"/api/conversations/{conversation_id}")
        assert still.status_code == 200
    finally:
        release.set()
    if turn_id:
        await _until(client, turn_id, "success")


@pytest.mark.asyncio
async def test_deleting_a_conversation_or_a_story_removes_the_thread(
    client: AsyncClient, holder: Holder, app: Any
) -> None:
    holder.model = ScriptedChatModel(
        [AIMessage(content="One."), AIMessage(content="Two.")]
    )
    await _key(client)
    first_story = await _story(client)
    second_story = await _story(client)
    first = await _conversation(client, first_story)
    second = await _conversation(client, second_story)
    one = await client.post(f"/api/conversations/{first}/turns", json={"message": "Hi"})
    two = await client.post(
        f"/api/conversations/{second}/turns", json={"message": "Hi"}
    )
    await _until(client, one.json()["turn_id"], "success")
    await _until(client, two.json()["turn_id"], "success")
    assert (
        await app.state.checkpointer.aget_tuple({"configurable": {"thread_id": first}})
        is not None
    )
    deleted = await client.delete(f"/api/conversations/{first}")
    assert deleted.status_code == 204
    assert (
        await app.state.checkpointer.aget_tuple({"configurable": {"thread_id": first}})
        is None
    )
    assert (await client.get(f"/api/conversations/{first}")).status_code == 404
    removed = await client.delete(f"/api/stories/{second_story}")
    assert removed.status_code == 204
    assert (
        await app.state.checkpointer.aget_tuple({"configurable": {"thread_id": second}})
        is None
    )


@pytest.mark.asyncio
async def test_a_tool_that_raises_is_closed_and_the_next_turn_is_valid(
    client: AsyncClient, holder: Holder, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("the tool broke")

    monkeypatch.setattr(
        "agentic_writing_system.agents.story_tools.tools.finish_write", explode
    )
    holder.model = ScriptedChatModel([_tool_call(), AIMessage(content="Recovered.")])
    await _key(client)
    conversation_id = await _conversation(client, await _story(client))
    started = await client.post(
        f"/api/conversations/{conversation_id}/turns", json={"message": "Add Mara."}
    )
    row = await _until(client, started.json()["turn_id"], "error")
    assert row["error"] == "RuntimeError: the tool broke"
    assert "sk-test" not in row["error"]
    again = await client.post(
        f"/api/conversations/{conversation_id}/turns", json={"message": "Continue."}
    )
    assert again.status_code == 201
    await _until(client, again.json()["turn_id"], "success")
    received = holder.model.calls[-1].messages
    pending: list[str] = []
    for message in received:
        tool_calls = getattr(message, "tool_calls", None)
        if tool_calls:
            pending.extend(call["id"] for call in tool_calls)
        tool_call_id = getattr(message, "tool_call_id", None)
        if isinstance(tool_call_id, str) and tool_call_id in pending:
            pending.remove(tool_call_id)
    assert pending == []


@pytest.mark.asyncio
async def test_unknown_ids_are_404_and_a_blank_message_is_400(
    client: AsyncClient,
) -> None:
    assert (await client.get("/api/stories/missing/conversations")).status_code == 404
    assert (await client.get("/api/conversations/missing")).status_code == 404
    assert (await client.delete("/api/conversations/missing")).status_code == 404
    assert (await client.get("/api/turns/missing")).status_code == 404
    assert (await client.get("/api/turns/missing/events")).status_code == 404
    assert (await client.post("/api/turns/missing/stop")).status_code == 404
    story_id = await _story(client)
    conversation_id = await _conversation(client, story_id)
    blank = await client.post(
        f"/api/conversations/{conversation_id}/turns", json={"message": "   "}
    )
    assert blank.status_code == 400
    malformed = await client.post(
        f"/api/conversations/{conversation_id}/turns",
        json={"message": "Hello", "record_id": "not a record"},
    )
    assert malformed.status_code == 400
    assert malformed.json()["detail"][0]["loc"] == ["body", "record_id"]
    listed = await client.get(f"/api/stories/{story_id}/conversations")
    assert listed.status_code == 200
    assert listed.json()["conversations"][0]["conversation_id"] == conversation_id
    assert listed.json()["conversations"][0]["turn_id"] is None
    assert listed.json()["conversations"][0]["interrupted"] is False


async def _take(
    app: Any,
    turn_id: str,
    count: int,
    headers: dict[str, str] | None = None,
) -> list[tuple[str, str, dict[str, Any]]]:
    """Read `count` events from a live stream and then drop the connection.

    The in-process client waits until the ASGI app returns, and this stream
    stays open while the turn does, so the body is taken from the ASGI
    `send` channel directly.
    """
    queue: asyncio.Queue[bytes | None] = asyncio.Queue()
    started = asyncio.Event()
    disconnected = asyncio.Event()
    status: dict[str, int] = {}
    body_sent = False
    raw_headers = [
        (name.lower().encode(), value.encode())
        for name, value in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": f"/api/turns/{turn_id}/events",
        "raw_path": f"/api/turns/{turn_id}/events".encode(),
        "query_string": b"",
        "headers": raw_headers,
        "server": ("test", 80),
        "client": ("test", 123),
    }

    async def receive() -> dict[str, Any]:
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            status["code"] = message["status"]
            started.set()
        elif message["type"] == "http.response.body":
            body = message.get("body", b"")
            if body:
                await queue.put(body)
            if not message.get("more_body", False):
                await queue.put(None)

    task = asyncio.create_task(app(scope, receive, send))
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        assert status["code"] == 200
        collected = bytearray()
        while True:
            chunk = await asyncio.wait_for(queue.get(), timeout=2)
            if chunk is None:
                break
            collected.extend(chunk)
            parsed = _parse_sse(bytes(collected))
            if len(parsed) >= count:
                return parsed[:count]
        return _parse_sse(bytes(collected))
    finally:
        disconnected.set()
        try:
            await asyncio.wait_for(task, timeout=2)
        except TimeoutError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def _wire(buffer: Any) -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (str(event.sequence), event.event, json.loads(event.data.model_dump_json()))
        for event in buffer.snapshot()
    ]


async def _seed_open_tool_call(app: Any, conversation_id: str) -> None:
    binding = await app.state.bindings.resolve(LOCAL_USER_ID, NODE_ID)
    agent = build_chat_agent(
        binding,
        app.state.story_store,
        app.state.checkpointer,
        TurnControl(None, LOCAL_USER_ID),
    )
    await agent.aupdate_state(
        {"configurable": {"thread_id": conversation_id}},
        {
            "messages": [
                HumanMessage(content="Add Mara."),
                AIMessage(
                    content="Adding Mara.",
                    tool_calls=[
                        {
                            "name": "create_entity",
                            "args": {"name": "Mara"},
                            "id": "call-mara",
                            "type": "tool_call",
                        }
                    ],
                ),
            ]
        },
        as_node="model",
    )


async def _age_heartbeat(app: Any, instance_id: str) -> None:
    rows = await app.state.call_log.aheartbeats()
    row = next(item for item in rows if item.instance_id == instance_id)
    await app.state.call_log.abeat(
        instance_id,
        started_at=row.started_at,
        beat_at=datetime.now(UTC) - timedelta(seconds=91),
    )


async def _stored_turn(settings: Settings, turn_id: str) -> Any:
    engine = create_app_engine(settings)
    store = SqlTurnStore(engine)
    try:
        return await store.get_turn(LOCAL_USER_ID, turn_id)
    finally:
        store.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_a_dead_instance_reads_interrupted_and_a_live_one_does_not(
    client: AsyncClient, app: Any
) -> None:
    story_id = await _story(client)
    live_conversation = await _conversation(client, story_id)
    dead_conversation = await _conversation(client, story_id)
    done_conversation = await _conversation(client, story_id)
    live = await app.state.turn_store.start_turn(
        user_id=LOCAL_USER_ID,
        conversation_id=live_conversation,
        story_id=story_id,
        run_id="run-live",
        workflow_run_id="",
        instance_id=app.state.instance_id,
    )
    dead = await app.state.turn_store.start_turn(
        user_id=LOCAL_USER_ID,
        conversation_id=dead_conversation,
        story_id=story_id,
        run_id="run-dead",
        workflow_run_id="",
        instance_id="dead-instance",
    )
    finished = await app.state.turn_store.start_turn(
        user_id=LOCAL_USER_ID,
        conversation_id=done_conversation,
        story_id=story_id,
        run_id="run-done",
        workflow_run_id="",
        instance_id="dead-instance",
    )
    await app.state.turn_store.finish_turn(
        LOCAL_USER_ID, finished.turn_id, status="success"
    )

    async def flags(turn_id: str, conversation_id: str) -> tuple[bool, bool, bool]:
        turn = (await client.get(f"/api/turns/{turn_id}")).json()
        detail = (await client.get(f"/api/conversations/{conversation_id}")).json()
        listed = (await client.get(f"/api/stories/{story_id}/conversations")).json()
        row = next(
            item
            for item in listed["conversations"]
            if item["conversation_id"] == conversation_id
        )
        return turn["interrupted"], detail["interrupted"], row["interrupted"]

    assert await flags(live.turn_id, live_conversation) == (False, False, False)
    assert await flags(dead.turn_id, dead_conversation) == (True, True, True)
    assert await flags(finished.turn_id, done_conversation) == (False, False, False)
    dead_row = (await client.get(f"/api/turns/{dead.turn_id}")).json()
    assert dead_row["status"] == "running"


@pytest.mark.asyncio
async def test_a_prompt_closes_a_tool_call_no_interrupted_turn_accounts_for(
    client: AsyncClient, holder: Holder, app: Any
) -> None:
    """An earlier turn that ended, and could not close its tool calls."""
    holder.model = ScriptedChatModel([AIMessage(content="Continued.")])
    await _key(client)
    story_id = await _story(client)
    conversation_id = await _conversation(client, story_id)
    await _seed_open_tool_call(app, conversation_id)
    accepted = await client.post(
        f"/api/conversations/{conversation_id}/turns", json={"message": "Continue."}
    )
    assert accepted.status_code == 201
    await _until(client, accepted.json()["turn_id"], "success")
    received = holder.model.calls[-1].messages
    assert [
        message.content for message in received if isinstance(message, ToolMessage)
    ] == [RESULT_NOT_RECORDED]
    assert isinstance(received[-1], HumanMessage)


@pytest.mark.asyncio
async def test_a_second_prompt_waits_for_a_live_turn_and_runs_after_a_dead_one(
    client: AsyncClient, holder: Holder, app: Any
) -> None:
    holder.model = ScriptedChatModel([AIMessage(content="Continued.")])
    await _key(client)
    story_id = await _story(client)
    conversation_id = await _conversation(client, story_id)
    await _seed_open_tool_call(app, conversation_id)
    first = await app.state.turn_store.start_turn(
        user_id=LOCAL_USER_ID,
        conversation_id=conversation_id,
        story_id=story_id,
        run_id="run-dead",
        workflow_run_id="",
        instance_id=app.state.instance_id,
    )
    refused = await client.post(
        f"/api/conversations/{conversation_id}/turns", json={"message": "Again."}
    )
    assert refused.status_code == 409
    assert refused.json()["turn_id"] == first.turn_id
    await _age_heartbeat(app, app.state.instance_id)
    aged = (await client.get(f"/api/turns/{first.turn_id}")).json()
    assert aged["status"] == "running"
    assert aged["interrupted"] is True
    accepted = await client.post(
        f"/api/conversations/{conversation_id}/turns", json={"message": "Continue."}
    )
    assert accepted.status_code == 201
    await _until(client, accepted.json()["turn_id"], "success")
    received = holder.model.calls[-1].messages
    assert any(
        isinstance(message, ToolMessage) and message.content == RESULT_NOT_RECORDED
        for message in received
    )
    pending: list[str] = []
    for message in received:
        tool_calls = getattr(message, "tool_calls", None)
        if tool_calls:
            pending.extend(call["id"] for call in tool_calls)
        tool_call_id = getattr(message, "tool_call_id", None)
        if isinstance(tool_call_id, str) and tool_call_id in pending:
            pending.remove(tool_call_id)
    assert pending == []


@pytest.mark.asyncio
async def test_delete_refuses_a_live_turn_and_allows_an_interrupted_one(
    client: AsyncClient, holder: Holder, app: Any
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    holder.model = WaitingModel([AIMessage(content="Later.")], entered, release)
    await _key(client)
    live_story = await _story(client)
    live_conversation = await _conversation(client, live_story)
    turn_id = ""
    try:
        started = await client.post(
            f"/api/conversations/{live_conversation}/turns", json={"message": "Hi"}
        )
        assert started.status_code == 201
        turn_id = started.json()["turn_id"]
        await asyncio.wait_for(entered.wait(), timeout=2)
        refused_conversation = await client.delete(
            f"/api/conversations/{live_conversation}"
        )
        assert refused_conversation.status_code == 409
        assert refused_conversation.json()["turn_id"] == turn_id
        refused_story = await client.delete(f"/api/stories/{live_story}")
        assert refused_story.status_code == 409
        assert refused_story.json()["turn_id"] == turn_id
    finally:
        release.set()
    if turn_id:
        await _until(client, turn_id, "success")

    dead_story = await _story(client)
    dead_conversation = await _conversation(client, dead_story)
    await app.state.turn_store.start_turn(
        user_id=LOCAL_USER_ID,
        conversation_id=dead_conversation,
        story_id=dead_story,
        run_id="run-dead",
        workflow_run_id="",
        instance_id="dead-instance",
    )
    deleted = await client.delete(f"/api/conversations/{dead_conversation}")
    assert deleted.status_code == 204
    gone = await client.get(f"/api/conversations/{dead_conversation}")
    assert gone.status_code == 404

    other_story = await _story(client)
    other_conversation = await _conversation(client, other_story)
    await app.state.turn_store.start_turn(
        user_id=LOCAL_USER_ID,
        conversation_id=other_conversation,
        story_id=other_story,
        run_id="run-other",
        workflow_run_id="",
        instance_id="dead-instance",
    )
    removed = await client.delete(f"/api/stories/{other_story}")
    assert removed.status_code == 204
    assert (await client.get(f"/api/stories/{other_story}")).status_code == 404


@pytest.mark.asyncio
async def test_an_interrupted_turn_streams_one_error(
    client: AsyncClient, app: Any
) -> None:
    story_id = await _story(client)
    conversation_id = await _conversation(client, story_id)
    turn = await app.state.turn_store.start_turn(
        user_id=LOCAL_USER_ID,
        conversation_id=conversation_id,
        story_id=story_id,
        run_id="run-dead",
        workflow_run_id="",
        instance_id="dead-instance",
    )
    body = await client.get(f"/api/turns/{turn.turn_id}/events")
    assert _parse_sse(body.content) == [("1", "error", {"message": INTERRUPTED})]
    again = await client.get(
        f"/api/turns/{turn.turn_id}/events", headers={"Last-Event-ID": "4"}
    )
    assert _parse_sse(again.content) == [("1", "error", {"message": INTERRUPTED})]


@pytest.mark.asyncio
async def test_last_event_id_replays_the_tail_and_a_gone_buffer_sends_the_row(
    client: AsyncClient, holder: Holder, app: Any
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    holder.model = BlockOnSecondCall(
        [_tool_call(), AIMessage(content="Done.")], entered, release
    )
    await _key(client)
    conversation_id = await _conversation(client, await _story(client))
    try:
        started = await client.post(
            f"/api/conversations/{conversation_id}/turns",
            json={"message": "Add Mara."},
        )
        assert started.status_code == 201
        turn_id = started.json()["turn_id"]
        await asyncio.wait_for(entered.wait(), timeout=2)
        recorded = _wire(app.state.turn_buffers.get(turn_id))
        assert len(recorded) > 3
        assert await _take(app, turn_id, len(recorded)) == recorded
        assert (
            await _take(app, turn_id, len(recorded) - 3, {"Last-Event-ID": "3"})
            == recorded[3:]
        )
        assert (
            await _take(app, turn_id, len(recorded), {"Last-Event-ID": "nope"})
            == recorded
        )
    finally:
        release.set()
    await _until(client, turn_id, "success")
    finished = _wire(app.state.turn_buffers.get(turn_id))
    assert finished[-1][1] == "done"
    seen = await client.get(
        f"/api/turns/{turn_id}/events",
        headers={"Last-Event-ID": finished[-1][0]},
    )
    assert _parse_sse(seen.content) == []
    app.state.turn_buffers.drop(turn_id)
    gone = await client.get(
        f"/api/turns/{turn_id}/events", headers={"Last-Event-ID": "3"}
    )
    assert _parse_sse(gone.content) == [("1", "done", {})]


@pytest.mark.asyncio
async def test_shutdown_cancels_a_turn_that_reaches_a_boundary(
    settings: Settings, holder: Holder
) -> None:
    application = create_app(
        settings,
        chat_model_factory=lambda _config, _key: holder.model,
        retry_initial_delay=0.0,
        heartbeat_interval_seconds=3600.0,
        shutdown_grace_seconds=2.0,
    )
    turn_box: dict[str, str] = {}
    turn_id = ""
    async with application.router.lifespan_context(application):
        model = StopAwareModel([_tool_call()], application.state.turn_store, turn_box)
        holder.model = model
        transport = ASGITransport(app=application)
        async with AsyncClient(
            transport=transport, base_url="http://test", timeout=5
        ) as client:
            await _key(client)
            conversation_id = await _conversation(client, await _story(client))
            started = await client.post(
                f"/api/conversations/{conversation_id}/turns",
                json={"message": "Add Mara."},
            )
            assert started.status_code == 201
            turn_id = started.json()["turn_id"]
            turn_box["id"] = turn_id
            await asyncio.wait_for(model._entered.wait(), timeout=2)
    row = await _stored_turn(settings, turn_id)
    assert row is not None
    assert row.status == "cancelled"
    assert row.ended_by == "stop"


@pytest.mark.asyncio
async def test_shutdown_leaves_a_turn_running_when_it_misses_the_grace(
    settings: Settings, holder: Holder
) -> None:
    application = create_app(
        settings,
        chat_model_factory=lambda _config, _key: holder.model,
        retry_initial_delay=0.0,
        heartbeat_interval_seconds=3600.0,
        shutdown_grace_seconds=0.05,
    )
    entered = asyncio.Event()
    release = asyncio.Event()
    turn_id = ""
    async with application.router.lifespan_context(application):
        holder.model = WaitingModel([AIMessage(content="nope")], entered, release)
        transport = ASGITransport(app=application)
        async with AsyncClient(
            transport=transport, base_url="http://test", timeout=5
        ) as client:
            await _key(client)
            conversation_id = await _conversation(client, await _story(client))
            started = await client.post(
                f"/api/conversations/{conversation_id}/turns", json={"message": "Hi"}
            )
            assert started.status_code == 201
            turn_id = started.json()["turn_id"]
            await asyncio.wait_for(entered.wait(), timeout=2)
    row = await _stored_turn(settings, turn_id)
    assert row is not None
    assert row.status == "running"
    assert row.error is None
    assert row.finished_at is None
    assert row.stop_requested_at is not None


def _tool_names(model: ScriptedChatModel) -> set[str]:
    names: set[str] = set()
    for recorded in model.calls:
        for tool in recorded.tools:
            if isinstance(tool, dict):
                function = tool.get("function")
                if isinstance(function, dict) and isinstance(function.get("name"), str):
                    names.add(function["name"])
                continue
            name = getattr(tool, "name", None)
            if isinstance(name, str):
                names.add(name)
    return names


@pytest.mark.asyncio
async def test_a_conversation_belongs_to_one_agent(client: AsyncClient) -> None:
    story_id = await _story(client)
    omitted = await client.post(f"/api/stories/{story_id}/conversations")
    assert omitted.status_code == 201
    assert omitted.json()["workflow"] == "chat"
    narrative = await client.post(
        f"/api/stories/{story_id}/conversations",
        json={"workflow": "narrative"},
    )
    assert narrative.status_code == 201
    assert narrative.json()["workflow"] == "narrative"
    refused = await client.post(
        f"/api/stories/{story_id}/conversations",
        json={"workflow": "scene"},
    )
    assert refused.status_code == 400
    chat_list = await client.get(
        f"/api/stories/{story_id}/conversations", params={"workflow": "chat"}
    )
    narrative_list = await client.get(
        f"/api/stories/{story_id}/conversations", params={"workflow": "narrative"}
    )
    assert chat_list.status_code == 200
    assert narrative_list.status_code == 200
    assert [row["conversation_id"] for row in chat_list.json()["conversations"]] == [
        omitted.json()["conversation_id"]
    ]
    assert [row["workflow"] for row in chat_list.json()["conversations"]] == ["chat"]
    assert [
        row["conversation_id"] for row in narrative_list.json()["conversations"]
    ] == [narrative.json()["conversation_id"]]
    detail = await client.get(
        f"/api/conversations/{narrative.json()['conversation_id']}"
    )
    assert detail.json()["workflow"] == "narrative"
    bad_filter = await client.get(
        f"/api/stories/{story_id}/conversations", params={"workflow": "scene"}
    )
    assert bad_filter.status_code == 400


@pytest.mark.asyncio
async def test_a_narrative_turn_uses_the_narrative_agent(
    client: AsyncClient, holder: Holder, app: Any
) -> None:
    await _key(client)
    story_id = await _story(client)
    narrative_id = (
        await client.post(
            f"/api/stories/{story_id}/conversations",
            json={"workflow": "narrative"},
        )
    ).json()["conversation_id"]
    chat_id = await _conversation(client, story_id)
    holder.model = ScriptedChatModel([AIMessage(content="An act.")])
    started = await client.post(
        f"/api/conversations/{narrative_id}/turns",
        json={"message": "Plan the acts."},
    )
    assert started.status_code == 201
    row = await _until(client, started.json()["turn_id"], "success")
    narrative_tools = _tool_names(holder.model)
    assert "create_unit" in narrative_tools
    assert "create_entity" not in narrative_tools
    system = holder.model.calls[0].messages[0].content
    rendered = system if isinstance(system, str) else json.dumps(system)
    assert "narrative-planning assistant" in rendered
    records = await app.state.call_log.alist(
        LOCAL_USER_ID, CallLogFilters(run_id=row["run_id"])
    )
    assert records
    assert {record.node_id for record in records} == {"narrative"}
    assert {record.workflow for record in records} == {"narrative"}
    assert {record.config_id for record in records} == {"orchestration"}

    holder.model = ScriptedChatModel([AIMessage(content="An arc.")])
    chat_started = await client.post(
        f"/api/conversations/{chat_id}/turns", json={"message": "Plan the arcs."}
    )
    assert chat_started.status_code == 201
    chat_row = await _until(client, chat_started.json()["turn_id"], "success")
    arc_tools = _tool_names(holder.model)
    assert "create_entity" in arc_tools
    assert "create_unit" not in arc_tools
    chat_records = await app.state.call_log.alist(
        LOCAL_USER_ID, CallLogFilters(run_id=chat_row["run_id"])
    )
    assert {record.node_id for record in chat_records} == {"chat"}
    assert {record.workflow for record in chat_records} == {"chat"}
