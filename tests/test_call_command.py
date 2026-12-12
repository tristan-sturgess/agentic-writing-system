"""`call` prints the record of one tool-less model call."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage

from agentic_writing_system.__main__ import main
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.engine import create_app_engine, create_sqlite_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.users import LOCAL_USER_ID, SqlUserStore
from tests.agents.fakes import ScriptedChatModel

_KEY = "sk-test-command-key"


def test_call_prints_the_record_and_the_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    asyncio.run(_store_key(data))
    model = ScriptedChatModel([AIMessage(content="café reply 你好")])

    def factory(config: ModelConfig, api_key: str) -> BaseChatModel:
        del config, api_key
        return model

    main(["call", "Say café", "--node", "chat"], chat_model_factory=factory)
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
    assert _KEY not in captured.out
    records, end = json.JSONDecoder().raw_decode(captured.out)
    reply = captured.out[end:].strip()
    assert isinstance(records, list)
    assert len(records) == 1
    record = records[0]
    assert record["status"] == "success"
    assert record["node_id"] == "chat"
    assert record["workflow"] == "command"
    assert record["kind"] == "model_call"
    assert reply == "café reply 你好"
    assert "Say café" in captured.out


def test_call_prints_the_record_of_a_call_that_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv("WRITING_DATA_DIR", str(data))
    asyncio.run(_store_key(data))
    model = ScriptedChatModel([ValueError("not a valid model ID")])

    def factory(config: ModelConfig, api_key: str) -> BaseChatModel:
        del config, api_key
        return model

    with pytest.raises(SystemExit) as caught:
        main(["call", "hello"], chat_model_factory=factory)
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out
    assert "Traceback" not in captured.err
    records, end = json.JSONDecoder().raw_decode(captured.out)
    assert [record["status"] for record in records] == ["error"]
    assert records[0]["error"] == "ValueError: not a valid model ID"
    assert captured.out[end:].strip() == (
        "The call failed. ValueError: not a valid model ID"
    )


def test_call_without_a_key_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("WRITING_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(SystemExit) as caught:
        main(["call", "hello"])
    assert caught.value.code == 1
    captured = capsys.readouterr()
    assert "Settings screen" in captured.out
    assert "PUT /api/key" in captured.out
    assert "Traceback" not in captured.out
    assert "Traceback" not in captured.err


async def _store_key(data: Path) -> None:
    settings = Settings(data_dir=data, frontend_dir=data / "frontend", install="local")
    await asyncio.to_thread(run_migrations, settings)
    app_engine = create_app_engine(settings)
    secrets_engine = create_sqlite_engine(settings.secrets_db_path)
    try:
        await SqlUserStore(app_engine).ensure_user(LOCAL_USER_ID)
        await SqlSecretsStore(secrets_engine).set(LOCAL_USER_ID, _KEY)
    finally:
        await app_engine.dispose()
        await secrets_engine.dispose()
