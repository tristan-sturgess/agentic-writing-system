"""`narrative` sends one prompt to a story and prints the units it wrote."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from agentic_writing_system.__main__ import main
from agentic_writing_system.agents.binding import ChatModelFactory
from agentic_writing_system.agents.narrative.prompt import NARRATIVE_PROMPT
from agentic_writing_system.call_log.records import (
    CallLogFilters,
    CallRecords,
    ModelCallRecord,
)
from agentic_writing_system.model_configuration.configs import ModelConfig, seed_for
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.engine import create_app_engine, create_sqlite_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import CommitSource
from agentic_writing_system.stores.users import LOCAL_USER_ID, SqlUserStore
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.records import EventFields
from agentic_writing_system.story_bible.writes import CreateEvent
from tests.agents.fakes import ScriptedChatModel

_KEY = "sk-test-command-key"
_PREFIX = "Stand in this telling."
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


def test_narrative_turns_a_description_into_units(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    story_id = asyncio.run(_prepare(data, prefix=_PREFIX))
    model = ScriptedChatModel(
        [
            _call("read_records", {"kind": "event"}, "call-events"),
            _call("create_unit", {"title": "Act One"}, "call-act"),
            _call(
                "create_unit",
                {
                    "title": "The Gate",
                    "parent_id": "unit_act_one",
                    "brief": "Mara leaves. She does not stay.",
                    "subject_ids": ["event_the_leaving"],
                },
                "call-scene",
            ),
            _reply("An act, and the gate."),
        ]
    )
    main(
        ["narrative", story_id, "Acts and scenes for the leaving."],
        chat_model_factory=_factory(model),
    )
    output = capsys.readouterr().out
    assert "create_unit " in output
    assert "create unit unit_act_one Act One" in output
    assert "create unit unit_the_gate The Gate" in output
    assert "An act, and the gate." in output
    conversation_id = _labeled(output, "conversation")
    run_id = _labeled(output, "run")
    assert "4 model calls, 3 tool calls" in output

    expected_system = [
        {"type": "text", "text": _PREFIX},
        {"type": "text", "text": NARRATIVE_PROMPT},
    ]
    for recorded in model.calls:
        system = recorded.messages[0]
        assert isinstance(system, SystemMessage)
        assert system.content == expected_system

    records, units = asyncio.run(_saved(data, story_id, run_id))
    by_title = {unit["title"]: unit for unit in units}
    assert by_title["Act One"]["child_ids"] == ["unit_the_gate"]
    assert by_title["The Gate"]["brief"] == "Mara leaves. She does not stay."
    assert by_title["The Gate"]["subject_ids"] == ["event_the_leaving"]
    assert by_title["The Gate"]["prose"] == ""
    assert [record.kind for record in records].count("model_call") == 4
    assert [record.kind for record in records].count("tool_call") == 3
    for record in records:
        assert record.story_id == story_id
        assert record.node_id == "narrative"
        assert record.workflow == "narrative"
        assert record.config_id == "orchestration"
        assert record.thread_id == conversation_id
        assert record.workflow_run_id == ""
    first = next(
        record for record in reversed(records) if isinstance(record, ModelCallRecord)
    )
    assert first.prompt_messages[0].content == expected_system


def test_the_two_workflows_keep_their_own_threads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    story_id = asyncio.run(_prepare(data))
    arc = ScriptedChatModel([_reply("Arc turn.")])
    narrative = ScriptedChatModel([_reply("Narrative turn.")])
    narrative_again = ScriptedChatModel([_reply("Narrative again.")])
    arc_again = ScriptedChatModel([_reply("Arc again.")])
    models = [arc, narrative, narrative_again, arc_again]

    def factory(config: ModelConfig, api_key: str) -> BaseChatModel:
        del config, api_key
        return models.pop(0)

    main(["chat", story_id, "Plan the arcs."], chat_model_factory=factory)
    arc_id = _labeled(capsys.readouterr().out, "conversation")
    main(["narrative", story_id, "Plan the acts."], chat_model_factory=factory)
    narrative_id = _labeled(capsys.readouterr().out, "conversation")
    main(["narrative", story_id, "Revise the gate."], chat_model_factory=factory)
    assert _labeled(capsys.readouterr().out, "conversation") == narrative_id
    main(["chat", story_id, "Revise the arcs."], chat_model_factory=factory)
    assert _labeled(capsys.readouterr().out, "conversation") == arc_id

    assert narrative_id != arc_id
    narrative_humans = [
        message.content
        for message in narrative_again.calls[0].messages
        if isinstance(message, HumanMessage)
    ]
    assert narrative_humans == ["Plan the acts.", "Revise the gate."]
    assert not any(
        isinstance(message, AIMessage) and message.text == "Arc turn."
        for message in narrative_again.calls[0].messages
    )
    arc_humans = [
        message.content
        for message in arc_again.calls[0].messages
        if isinstance(message, HumanMessage)
    ]
    assert arc_humans == ["Plan the arcs.", "Revise the arcs."]
    assert not any(
        isinstance(message, AIMessage) and message.text == "Narrative turn."
        for message in arc_again.calls[0].messages
    )


def test_narrative_without_a_key_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("WRITING_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(SystemExit) as caught:
        main(["narrative", "story", "hello"])
    assert caught.value.code == 1
    assert capsys.readouterr().out == (
        "An API key must be set on the Settings screen or with PUT /api/key.\n"
    )


def test_narrative_for_an_unknown_story_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    asyncio.run(_prepare(data))
    with pytest.raises(SystemExit) as caught:
        main(["narrative", "missing-story", "hello"])
    assert caught.value.code == 1
    assert capsys.readouterr().out == "Story not found\n"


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
        store = SqlStoryStore(app_engine)
        story = await store.create(LOCAL_USER_ID)
        outcome = await commit(
            store,
            LOCAL_USER_ID,
            story.story_id,
            [CreateEvent(fields=EventFields(title="The leaving"))],
            CommitSource(source="user"),
        )
        assert isinstance(outcome, Committed)
        assert outcome.created[0].id == "event_the_leaving"
        return story.story_id
    finally:
        await app_engine.dispose()
        await secrets_engine.dispose()


async def _saved(
    data: Path, story_id: str, run_id: str
) -> tuple[CallRecords, list[dict[str, object]]]:
    settings = Settings(data_dir=data, frontend_dir=data / "frontend", install="local")
    app_engine = create_app_engine(settings)
    try:
        loaded = await SqlStoryStore(app_engine).load(LOCAL_USER_ID, story_id)
    finally:
        await app_engine.dispose()
    records = await SqlCallLogStore(settings.call_log_db_path).alist(
        LOCAL_USER_ID, CallLogFilters(run_id=run_id)
    )
    units = [
        row.fields
        for row in loaded.records
        if row.kind == "unit" and isinstance(row.fields, dict)
    ]
    return records, units
