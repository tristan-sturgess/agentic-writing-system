"""Import copies finished runs and the calls they cite. No model is called."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agentic_writing_system.call_log.records import ModelCallRecord, ToolCallRecord
from agentic_writing_system.evaluations.models import Fixture, Run, RunStatus, Score
from agentic_writing_system.evaluations.transfer import import_runs
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.engine import create_app_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.stores.users import LOCAL_USER_ID, SqlUserStore
from agentic_writing_system.story_bible.records import StoryDocument

_SOURCE_USER = "scratch"


def _settings(path: Path) -> Settings:
    return Settings(data_dir=path, frontend_dir=path / "frontend", install="local")


def _finished(
    *,
    eval_id: str,
    fixture_id: str,
    version: int,
    status: RunStatus = "success",
    workflow_call_ids: list[str] | None = None,
    judge_call_ids: list[str] | None = None,
) -> Run:
    scores = []
    if judge_call_ids:
        scores.append(
            Score(
                score_id=f"{eval_id}-score",
                target="bible",
                dimension="coherence",
                rubric_id="bible",
                rubric_version="1",
                value=3,
                source="judge",
                judge_call_ids=judge_call_ids,
                judge_model="m/judge",
            )
        )
    return Run(
        eval_id=eval_id,
        user_id=_SOURCE_USER,
        status=status,
        fixture_id=fixture_id,
        fixture_version=version,
        fixture_messages=["Create Mara."],
        workflow="chat",
        workflow_version="1",
        base_prompt_hash="abc",
        config_id="orchestration",
        model="anthropic/claude-sonnet-5.5",
        prefix_hash="def",
        story_id="story-1",
        thread_id="thread-1",
        workflow_run_id="wf-1",
        bible_before=StoryDocument(),
        workflow_call_ids=workflow_call_ids or [],
        scores=scores,
        instance_id="instance-1",
        started_at=datetime(2026, 12, 12, tzinfo=UTC),
        finished_at=datetime(2026, 12, 12, 1, tzinfo=UTC),
    )


def _fixture(fixture_id: str, version: int, title: str, user_id: str) -> Fixture:
    return Fixture(
        fixture_id=fixture_id,
        version=version,
        user_id=user_id,
        title=title,
        workflow="chat",
        messages=["Create Mara."],
    )


def _model(call_id: str) -> ModelCallRecord:
    return ModelCallRecord(
        call_id=call_id,
        user_id=_SOURCE_USER,
        status="success",
        started_at="2026-12-12T00:00:00+00:00",
        finished_at="2026-12-12T00:00:01+00:00",
    )


@pytest.mark.asyncio
async def test_import_copies_finished_runs_and_cited_calls(tmp_path: Path) -> None:
    source_settings = _settings(tmp_path / "scratch")
    dest_settings = _settings(tmp_path / "app")
    await asyncio.to_thread(run_migrations, source_settings)
    await asyncio.to_thread(run_migrations, dest_settings)
    source_engine = create_app_engine(source_settings)
    dest_engine = create_app_engine(dest_settings)
    source_log = SqlCallLogStore(source_settings.call_log_db_path)
    try:
        await SqlUserStore(source_engine).ensure_user(_SOURCE_USER)
        await SqlUserStore(dest_engine).ensure_user(LOCAL_USER_ID)
        source = SqlEvalStore(source_engine)
        dest = SqlEvalStore(dest_engine)
        await source.insert_fixture_version(
            _fixture("named-cast", 3, "From scratch", _SOURCE_USER)
        )
        await source.insert_fixture_version(_fixture("beta", 2, "Beta", _SOURCE_USER))
        await dest.insert_fixture_version(
            _fixture("named-cast", 3, "Kept", LOCAL_USER_ID)
        )
        await source.insert_run(
            _finished(
                eval_id="run-kept",
                fixture_id="named-cast",
                version=3,
                workflow_call_ids=["call-1"],
                judge_call_ids=["judge-1"],
            )
        )
        await source.insert_run(
            _finished(eval_id="run-beta", fixture_id="beta", version=2)
        )
        await source.insert_run(
            _finished(
                eval_id="run-live",
                fixture_id="beta",
                version=2,
                status="running",
            )
        )
        await source_log.aadd(_model("call-1"))
        await source_log.aadd(_model("judge-1"))
        await source_log.aadd(_model("uncited"))
        await source_log.aadd(
            ToolCallRecord(
                call_id="tool-1",
                parent_call_id="call-1",
                user_id=_SOURCE_USER,
                status="success",
                started_at="2026-12-12T00:00:02+00:00",
                tool_name="create_entity",
            )
        )
    finally:
        await source_log.aclose()
        await source_engine.dispose()
        await dest_engine.dispose()

    first = await import_runs(source_settings, dest_settings)
    assert first.copied == 2
    assert first.already == 0

    dest_engine = create_app_engine(dest_settings)
    dest_log = SqlCallLogStore(dest_settings.call_log_db_path)
    try:
        dest = SqlEvalStore(dest_engine)
        kept = await dest.get_run(LOCAL_USER_ID, "run-kept")
        assert kept is not None
        assert kept.user_id == LOCAL_USER_ID
        assert kept.fixture_version == 3
        assert await dest.get_run(LOCAL_USER_ID, "run-beta") is not None
        assert await dest.get_run(LOCAL_USER_ID, "run-live") is None
        stored = await dest.get_fixture(LOCAL_USER_ID, "named-cast", 3)
        assert stored is not None
        assert stored.title == "Kept"
        assert await dest.get_fixture(LOCAL_USER_ID, "named-cast", 1) is None
        beta = await dest.get_fixture(LOCAL_USER_ID, "beta", 2)
        assert beta is not None
        assert beta.title == "Beta"
        assert await dest_log.aget(LOCAL_USER_ID, "call-1") is not None
        assert await dest_log.aget(LOCAL_USER_ID, "judge-1") is not None
        tool = await dest_log.aget(LOCAL_USER_ID, "tool-1")
        assert tool is not None
        assert tool.user_id == LOCAL_USER_ID
        assert await dest_log.aget(LOCAL_USER_ID, "uncited") is None
    finally:
        await dest_log.aclose()
        await dest_engine.dispose()

    second = await import_runs(source_settings, dest_settings)
    assert second.copied == 0
    assert second.already == 2
