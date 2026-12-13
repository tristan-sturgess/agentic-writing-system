"""`scene` names a story and a unit and prints the prose."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage

from agentic_writing_system.__main__ import main
from agentic_writing_system.agents.binding import ChatModelFactory
from agentic_writing_system.agents.scene.run import NOT_A_LEAF, WOULD_REPLACE
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.engine import create_app_engine, create_sqlite_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import CommitSource
from agentic_writing_system.stores.users import LOCAL_USER_ID, SqlUserStore
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.records import NarrativeUnitFields
from agentic_writing_system.story_bible.writes import CreateUnit, SetStoryWrite
from tests.agents.fakes import ScriptedChatModel

_KEY = "sk-test-scene-command"
_USAGE = {"input_tokens": 5, "output_tokens": 1, "total_tokens": 6}
_PROSE = "Mara left the gate and did not look back."


def _tool(name: str, args: dict[str, object]) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": name, "type": "tool_call"}],
        usage_metadata=_USAGE,
    )


def _steps(prose: str = _PROSE) -> list[AIMessage]:
    return [
        _tool("SceneOutline", {"outline": "She leaves."}),
        AIMessage(content=prose, usage_metadata=_USAGE),
        _tool("SceneCritique", {"outline": "She leaves.", "annotations": []}),
    ]


def _factory(model: ScriptedChatModel) -> ChatModelFactory:
    def factory(config: ModelConfig, api_key: str) -> BaseChatModel:
        del config, api_key
        return model

    return factory


def test_scene_prints_the_prose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    story_id, unit_id = asyncio.run(_prepare(data))
    main(
        ["scene", story_id, unit_id],
        chat_model_factory=_factory(ScriptedChatModel(_steps())),
    )
    assert capsys.readouterr().out == f"{_PROSE}\n"
    assert asyncio.run(_prose(data, story_id, unit_id)) == _PROSE


def test_scene_refuses_children_and_existing_prose_unless_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    story_id, leaf_id, act_id = asyncio.run(_prepare_tree(data))
    with pytest.raises(SystemExit) as children:
        main(
            ["scene", story_id, act_id],
            chat_model_factory=_factory(ScriptedChatModel(_steps())),
        )
    assert children.value.code == 1
    assert capsys.readouterr().out == f"{NOT_A_LEAF}\n"

    with pytest.raises(SystemExit) as kept:
        main(
            ["scene", story_id, leaf_id],
            chat_model_factory=_factory(ScriptedChatModel(_steps())),
        )
    assert kept.value.code == 1
    assert capsys.readouterr().out == f"{WOULD_REPLACE}\n"
    assert asyncio.run(_prose(data, story_id, leaf_id)) == "Already written."

    main(
        ["scene", story_id, leaf_id, "--replace"],
        chat_model_factory=_factory(ScriptedChatModel(_steps("She left again."))),
    )
    assert capsys.readouterr().out == "She left again.\n"
    assert asyncio.run(_prose(data, story_id, leaf_id)) == "She left again."


def test_scene_without_a_key_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    story_id, unit_id = asyncio.run(_prepare(data, key=None))
    with pytest.raises(SystemExit) as caught:
        main(["scene", story_id, unit_id])
    assert caught.value.code == 1
    assert capsys.readouterr().out == (
        "An API key must be set on the Settings screen or with PUT /api/key.\n"
    )


def test_scene_for_an_unknown_story_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    asyncio.run(_prepare(data))
    with pytest.raises(SystemExit) as caught:
        main(["scene", "missing-story", "unit_the_gate"])
    assert caught.value.code == 1
    assert capsys.readouterr().out == "Story not found\n"


async def _prepare(data: Path, *, key: str | None = _KEY) -> tuple[str, str]:
    story_id, created = await _land(
        data,
        [
            CreateUnit(
                fields=NarrativeUnitFields(title="The Gate", brief="She leaves."),
                ref="leaf",
            ),
            SetStoryWrite(fields={"unit_ids": ["@leaf"]}),
        ],
        key=key,
    )
    return story_id, created.created[0].id


async def _prepare_tree(data: Path) -> tuple[str, str, str]:
    story_id, created = await _land(
        data,
        [
            CreateUnit(
                fields=NarrativeUnitFields(title="The Gate", prose="Already written."),
                ref="leaf",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(title="Act One", child_ids=["@leaf"]),
                ref="act",
            ),
            SetStoryWrite(fields={"unit_ids": ["@act"]}),
        ],
    )
    by_ref = {item.ref: item.id for item in created.created}
    return story_id, by_ref["leaf"], by_ref["act"]


async def _land(
    data: Path, writes: list[CreateUnit | SetStoryWrite], *, key: str | None = _KEY
) -> tuple[str, Committed]:
    settings = Settings(data_dir=data, frontend_dir=data / "frontend", install="local")
    await asyncio.to_thread(run_migrations, settings)
    app_engine = create_app_engine(settings)
    secrets_engine = create_sqlite_engine(settings.secrets_db_path)
    try:
        await SqlUserStore(app_engine).ensure_user(LOCAL_USER_ID)
        if key is not None:
            await SqlSecretsStore(secrets_engine).set(LOCAL_USER_ID, key)
        store = SqlStoryStore(app_engine)
        story = await store.create(LOCAL_USER_ID)
        outcome = await commit(
            store, LOCAL_USER_ID, story.story_id, writes, CommitSource(source="user")
        )
        assert isinstance(outcome, Committed)
        return story.story_id, outcome
    finally:
        await app_engine.dispose()
        await secrets_engine.dispose()


async def _prose(data: Path, story_id: str, unit_id: str) -> str:
    settings = Settings(data_dir=data, frontend_dir=data / "frontend", install="local")
    app_engine = create_app_engine(settings)
    try:
        loaded = await SqlStoryStore(app_engine).load(LOCAL_USER_ID, story_id)
    finally:
        await app_engine.dispose()
    row = next(record for record in loaded.records if record.record_id == unit_id)
    assert isinstance(row.fields, dict)
    prose = row.fields["prose"]
    assert isinstance(prose, str)
    return prose
