"""Fixture versions and run citations on a real SQLite file."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.evaluations.models import (
    Check,
    FixtureDraft,
    ProbeResult,
    Run,
    Score,
    Usage,
    UsageStep,
)
from agentic_writing_system.evaluations.suite import load_suite
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.story_bible.records import StoryDocument


def _draft(title: str = "Named") -> FixtureDraft:
    return FixtureDraft(
        title=title,
        workflow="chat",
        judge_targets=["bible"],
        messages=["Create Mara."],
    )


def _run(user_id: str, eval_id: str = "run-1") -> Run:
    empty = StoryDocument()
    return Run(
        eval_id=eval_id,
        user_id=user_id,
        status="running",
        fixture_id="named-cast",
        fixture_version=1,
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
        bible_before=empty,
        instance_id="instance-1",
        started_at=datetime(2026, 12, 12, tzinfo=UTC),
    )


@pytest.mark.asyncio
async def test_a_changed_task_is_a_new_version_and_the_same_task_is_not(
    engine: AsyncEngine, user_id: str
) -> None:
    store = SqlEvalStore(engine)
    first = await store.put_fixture(user_id, "named-cast", _draft())
    again = await store.put_fixture(user_id, "named-cast", _draft())
    changed = await store.put_fixture(user_id, "named-cast", _draft("Renamed"))
    assert first.version == 1
    assert again.version == 1
    assert changed.version == 2
    assert await store.get_fixture(user_id, "named-cast") == changed
    assert await store.get_fixture(user_id, "named-cast", 1) == first
    assert await store.get_fixture("someone-else", "named-cast") is None


@pytest.mark.asyncio
async def test_the_suite_loads_the_fixture_files(
    engine: AsyncEngine, user_id: str
) -> None:
    stored = await load_suite(SqlEvalStore(engine), user_id)
    assert {item.fixture_id for item in stored} == {
        "named-cast",
        "named-cast-change",
        "narrative-brief-change",
        "narrative-events",
        "scene-conflict",
        "scene-conversation",
        "unnamed-cast",
    }
    narrative = next(item for item in stored if item.fixture_id == "narrative-events")
    assert narrative.workflow == "narrative"
    assert narrative.judge_targets == []
    scene = next(item for item in stored if item.fixture_id == "scene-conversation")
    assert scene.workflow == "scene"
    assert scene.messages == []
    assert scene.judge_targets == ["prose"]
    unnamed = next(item for item in stored if item.fixture_id == "unnamed-cast")
    assert [probe.name for probe in unnamed.probes] == [
        "three_characters",
        "one_place",
        "character_relationship",
    ]


@pytest.mark.asyncio
async def test_cited_ids_cover_the_writer_the_probe_and_the_judge(
    engine: AsyncEngine, user_id: str
) -> None:
    store = SqlEvalStore(engine)
    await store.start_run(_run(user_id))
    finished = await store.finish_run(
        user_id,
        "run-1",
        status="success",
        bible_after=StoryDocument(),
        workflow_call_ids=["writer-call"],
        usage=Usage(total=UsageStep(node_id="total", call_count=1)),
        price_snapshot=[],
        tool_summary=None,
        checks=[
            Check(check_id="c1", name="tool_calls", status="pass"),
        ],
    )
    assert finished is not None
    assert finished.status == "success"
    assert finished.workflow_call_ids == ["writer-call"]
    await store.add_probes(
        user_id,
        "run-1",
        [
            ProbeResult(
                probe_id="p1",
                name="three_characters",
                status="pass",
                config_id="structure",
                model="google/gemini-3.5-flash-lite",
                call_ids=["probe-call"],
            )
        ],
    )
    await store.add_score(
        user_id,
        "run-1",
        Score(
            score_id="s1",
            target="bible",
            dimension="instruction_adherence",
            rubric_id="bible",
            rubric_version="1",
            value=4,
            source="judge",
            note="Mara is present.",
            judge_call_ids=["judge-call"],
            judge_model="anthropic/claude-opus-5.5",
        ),
    )
    assert await store.cited_call_ids(user_id) == {
        "writer-call",
        "probe-call",
        "judge-call",
    }
    assert await store.cited_call_ids("someone-else") == frozenset()
