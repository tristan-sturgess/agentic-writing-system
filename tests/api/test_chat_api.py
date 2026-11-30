"""Conversation and turn endpoints, against the fake model, in process."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage

from agentic_writing_system.api.app import create_app
from agentic_writing_system.call_log.records import CallLogFilters
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.users import LOCAL_USER_ID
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
        buffer_grace_seconds=0.2,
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
async def test_a_gone_buffer_yields_the_terminal_event_from_the_row(
    client: AsyncClient, holder: Holder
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
    await asyncio.sleep(0.4)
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
