"""`chat` sends one prompt to a story and prints what the agent did."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from agentic_writing_system.__main__ import main
from agentic_writing_system.agents.arc_chat.prompt import ARC_CHAT_PROMPT
from agentic_writing_system.agents.binding import ChatModelFactory
from agentic_writing_system.call_log.records import (
    CallLogFilters,
    CallRecords,
    ModelCallRecord,
)
from agentic_writing_system.model_configuration.configs import ModelConfig, seed_for
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.checkpointer import open_checkpointer
from agentic_writing_system.stores.engine import create_app_engine, create_sqlite_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import CommitRecord
from agentic_writing_system.stores.users import LOCAL_USER_ID, SqlUserStore
from tests.agents.fakes import ScriptedChatModel

_KEY = "sk-test-command-key"
_PREFIX = "Stand in this story."
_USAGE = {"input_tokens": 5, "output_tokens": 1, "total_tokens": 6}


def _call(name: str, args: dict[str, object], call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
        usage_metadata=_USAGE,
    )


def _reply(text: str) -> AIMessage:
    return AIMessage(content=text, usage_metadata=_USAGE)


def _factory(model: ScriptedChatModel) -> ChatModelFactory:
    def factory(config: ModelConfig, api_key: str) -> BaseChatModel:
        del config, api_key
        return model

    return factory


def test_chat_runs_a_scripted_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    story_id = asyncio.run(_prepare(data, prefix=_PREFIX))
    model = ScriptedChatModel(
        [
            _call("read_framing", {}, "call-framing"),
            _call("create_entity", {"name": "Mara"}, "call-entity"),
            _call(
                "create_event",
                {"title": "Mara leaves", "entity_ids": ["entity_mara"]},
                "call-event",
            ),
            _call(
                "create_arc",
                {"title": "The road", "event_ids": ["event_mara_leaves"]},
                "call-arc",
            ),
            _reply("Mara leaves, on the road. café"),
        ]
    )
    main(["chat", story_id, "Mara leaves."], chat_model_factory=_factory(model))
    captured = capsys.readouterr()
    output = captured.out
    assert "Traceback" not in captured.err
    assert _KEY not in output
    assert "read_framing {}" in output
    assert 'create_entity {"name":"Mara"}' in output
    assert 'create_event {"title":"Mara leaves","entity_ids":["entity_mara"]}' in output
    assert 'create_arc {"title":"The road","event_ids":["event_mara_leaves"]}' in output
    assert output.count("\nsuccess ") == 4
    assert "Mara leaves, on the road. café" in output
    assert "create entity entity_mara Mara" in output
    assert "create event event_mara_leaves Mara leaves" in output
    assert "create arc arc_the_road The road" in output
    conversation_id = _labeled(output, "conversation")
    run_id = _labeled(output, "run")
    assert "5 model calls, 4 tool calls, 25 input tokens, 5 output tokens" in output

    expected_system = [
        {"type": "text", "text": _PREFIX},
        {"type": "text", "text": ARC_CHAT_PROMPT},
    ]
    assert model.calls
    for recorded in model.calls:
        system = recorded.messages[0]
        assert isinstance(system, SystemMessage)
        assert system.content == expected_system

    records, commits, names = asyncio.run(_saved(data, story_id, run_id))
    assert names == {
        "entity_mara": "Mara",
        "event_mara_leaves": "Mara leaves",
        "arc_the_road": "The road",
    }
    assert commits
    assert {commit.thread_id for commit in commits} == {conversation_id}
    assert {commit.run_id for commit in commits} == {run_id}
    assert [record.kind for record in records].count("model_call") == 5
    assert [record.kind for record in records].count("tool_call") == 4
    for record in records:
        assert record.story_id == story_id
        assert record.node_id == "chat"
        assert record.workflow == "chat"
        assert record.config_id == "orchestration"
        assert record.thread_id == conversation_id
        assert record.workflow_run_id == ""
    first = next(
        record for record in reversed(records) if isinstance(record, ModelCallRecord)
    )
    assert first.prompt_messages[0].content == expected_system


def test_chat_continues_the_latest_conversation_and_new_starts_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    story_id = asyncio.run(_prepare(data))
    first = ScriptedChatModel(
        [_call("read_framing", {}, "call-1"), _reply("First turn.")]
    )
    second = ScriptedChatModel([_reply("Second turn.")])
    third = ScriptedChatModel([_reply("Third turn.")])
    models = [first, second, third]

    def factory(config: ModelConfig, api_key: str) -> BaseChatModel:
        del config, api_key
        return models.pop(0)

    main(["chat", story_id, "Describe Mara."], chat_model_factory=factory)
    first_out = capsys.readouterr().out
    main(["chat", story_id, "She leaves."], chat_model_factory=factory)
    second_out = capsys.readouterr().out
    main(["chat", story_id, "A different story.", "--new"], chat_model_factory=factory)
    third_out = capsys.readouterr().out

    first_id = _labeled(first_out, "conversation")
    assert _labeled(second_out, "conversation") == first_id
    assert _labeled(third_out, "conversation") != first_id
    humans = [
        message.content
        for message in second.calls[0].messages
        if isinstance(message, HumanMessage)
    ]
    assert humans == ["Describe Mara.", "She leaves."]
    assert any(
        isinstance(message, AIMessage) and message.text == "First turn."
        for message in second.calls[0].messages
    )
    fresh = [
        message.content
        for message in third.calls[0].messages
        if isinstance(message, HumanMessage)
    ]
    assert fresh == ["A different story."]
    assert "Describe Mara." not in [message.text for message in third.calls[0].messages]


def test_chat_prints_a_refusal_and_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    story_id = asyncio.run(_prepare(data))
    model = ScriptedChatModel(
        [
            _call("update_entity", {"id": "missing", "name": "Nope"}, "call-missing"),
            _reply("That record is not in the story."),
        ]
    )
    main(
        ["chat", story_id, "Rename the missing one."],
        chat_model_factory=_factory(model),
    )
    captured = capsys.readouterr()
    assert "error " in captured.out
    assert "does not exist" in captured.out
    assert "That record is not in the story." in captured.out
    assert "Traceback" not in captured.err
    names = asyncio.run(_names(data, story_id))
    assert names == {}


def test_chat_without_a_key_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("WRITING_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(SystemExit) as caught:
        main(["chat", "story", "hello"])
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == (
        "An API key must be set on the Settings screen or with PUT /api/key.\n"
    )
    assert "Traceback" not in captured.out
    assert "Traceback" not in captured.err


def test_chat_for_an_unknown_story_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    asyncio.run(_prepare(data))
    with pytest.raises(SystemExit) as caught:
        main(["chat", "missing-story", "hello"])
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == "Story not found\n"
    assert "Traceback" not in captured.out
    assert "Traceback" not in captured.err


def test_a_model_failure_lists_the_commits_already_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    story_id = asyncio.run(_prepare(data))
    model = ScriptedChatModel(
        [
            _call("create_entity", {"name": "Mara"}, "call-entity"),
            ValueError("provider refused the model"),
        ]
    )
    with pytest.raises(SystemExit) as caught:
        main(["chat", story_id, "Add Mara."], chat_model_factory=_factory(model))
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out
    assert "Traceback" not in captured.err
    assert (
        "The turn failed. ValueError: provider refused the model"
        in captured.out.splitlines()
    )
    assert "create entity entity_mara Mara" in captured.out
    names = asyncio.run(_names(data, story_id))
    assert names == {"entity_mara": "Mara"}


def test_the_recursion_limit_ends_a_turn_that_never_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    story_id = asyncio.run(_prepare(data))
    steps: list[AIMessage | Exception] = [
        _call("create_entity", {"name": "Mara"}, "call-entity")
    ]
    steps.extend(_call("read_framing", {}, f"call-{index}") for index in range(1, 30))
    model = ScriptedChatModel(steps)
    with pytest.raises(SystemExit) as caught:
        main(
            ["chat", story_id, "Keep reading."],
            chat_model_factory=_factory(model),
            recursion_limit=8,
        )
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out
    assert "Traceback" not in captured.err
    assert "GraphRecursionError" not in captured.out
    assert "GraphRecursionError" not in captured.err
    assert "The recursion limit ended the turn." in captured.out.splitlines()
    assert "create entity entity_mara Mara" in captured.out
    messages = asyncio.run(_thread(data, _labeled(captured.out, "conversation")))
    assert _unanswered(messages) == []


def _unanswered(messages: list[BaseMessage]) -> list[str]:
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


async def _thread(data: Path, conversation_id: str) -> list[BaseMessage]:
    settings = Settings(data_dir=data, frontend_dir=data / "frontend", install="local")
    async with open_checkpointer(settings.checkpoints_db_path) as checkpointer:
        saved = await checkpointer.aget_tuple(
            {"configurable": {"thread_id": conversation_id}}
        )
    assert saved is not None
    values = saved.checkpoint.get("channel_values", {})
    messages = values.get("messages") if isinstance(values, dict) else None
    assert isinstance(messages, list)
    return [message for message in messages if isinstance(message, BaseMessage)]


def _labeled(output: str, label: str) -> str:
    found = [
        line.removeprefix(f"{label} ")
        for line in output.splitlines()
        if line.startswith(f"{label} ")
    ]
    assert len(found) == 1
    assert found[0]
    return found[0]


async def _prepare(data: Path, *, prefix: str = "") -> str:
    settings = Settings(data_dir=data, frontend_dir=data / "frontend", install="local")
    await asyncio.to_thread(run_migrations, settings)
    app_engine = create_app_engine(settings)
    secrets_engine = create_sqlite_engine(settings.secrets_db_path)
    try:
        await SqlUserStore(app_engine).ensure_user(LOCAL_USER_ID)
        await SqlSecretsStore(secrets_engine).set(LOCAL_USER_ID, _KEY)
        if prefix:
            config = seed_for("orchestration").model_copy(
                update={"system_prompt_prefix": prefix}
            )
            await SqlConfigStore(app_engine).save(LOCAL_USER_ID, config)
        story = await SqlStoryStore(app_engine).create(LOCAL_USER_ID)
        return story.story_id
    finally:
        await app_engine.dispose()
        await secrets_engine.dispose()


async def _saved(
    data: Path, story_id: str, run_id: str
) -> tuple[CallRecords, list[CommitRecord], dict[str, str]]:
    settings = Settings(data_dir=data, frontend_dir=data / "frontend", install="local")
    app_engine = create_app_engine(settings)
    try:
        store = SqlStoryStore(app_engine)
        loaded = await store.load(LOCAL_USER_ID, story_id)
        history = await store.history(LOCAL_USER_ID, story_id)
    finally:
        await app_engine.dispose()
    log = SqlCallLogStore(settings.call_log_db_path)
    records = await log.alist(LOCAL_USER_ID, CallLogFilters(run_id=run_id))
    names = {row.record_id: _primary(row.kind, row.fields) for row in loaded.records}
    turn = [commit for commit in history if commit.run_id == run_id]
    return records, turn, names


async def _names(data: Path, story_id: str) -> dict[str, str]:
    _records, _commits, names = await _saved(data, story_id, run_id="unused")
    return names


def _primary(kind: str, fields: dict[str, object]) -> str:
    key = {"entity": "name", "event": "title", "arc": "title"}.get(kind, "")
    value = fields.get(key, "")
    return value if isinstance(value, str) else ""
