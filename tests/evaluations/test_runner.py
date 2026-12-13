"""The runner stores a run from a fake turn. The model is not called."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.evaluations.comparison import compare
from agentic_writing_system.evaluations.models import Expectation, FixtureDraft
from agentic_writing_system.evaluations.report import format_comparison
from agentic_writing_system.evaluations.runner import Runner
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_conversation_store import SqlConversationStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import StoryNotFoundError
from agentic_writing_system.stores.turn_store import Turn
from agentic_writing_system.stores.users import EVAL_USER_ID


def _binding() -> SimpleNamespace:
    return SimpleNamespace(
        config=ModelConfig(id="orchestration", name="Orchestration", model="m/writer")
    )


class _Bindings:
    async def resolve(self, user_id: str, node_id: str) -> SimpleNamespace:
        del user_id, node_id
        return _binding()

    async def resolve_config(
        self, user_id: str, node_id: str, config_id: str
    ) -> SimpleNamespace:
        del user_id, node_id, config_id
        return _binding()


def _turn(story_id: str = "s") -> Turn:
    return Turn(
        turn_id="turn-1",
        conversation_id="c",
        story_id=story_id,
        user_id="u",
        run_id="r",
        workflow_run_id="w",
        instance_id="i",
        status="success",
        stop_requested_at=None,
        ended_by=None,
        started_at=datetime(2026, 12, 12, tzinfo=UTC),
        finished_at=datetime(2026, 12, 12, tzinfo=UTC),
        error=None,
    )


@pytest.mark.asyncio
async def test_a_run_stores_the_failed_expectation_and_stays_success(
    engine: AsyncEngine, user_id: str, settings: Settings
) -> None:
    evals = SqlEvalStore(engine)
    fixture = await evals.put_fixture(
        user_id,
        "named-cast",
        FixtureDraft(
            title="Named cast",
            workflow="chat",
            judge_targets=[],
            messages=["Create Mara."],
            expectations=[Expectation(entity_named="Mara")],
        ),
    )
    sent: list[str] = []

    async def send(**kwargs: object) -> Turn:
        sent.append(str(kwargs["text"]))
        return _turn(story_id=str(kwargs["story_id"]))

    call_log = SqlCallLogStore(settings.call_log_db_path)
    try:
        runner = Runner(
            store=evals,
            stories=SqlStoryStore(engine),
            conversations=SqlConversationStore(engine),
            call_log=call_log,
            bindings=_Bindings(),  # type: ignore[arg-type]
            send=send,
            instance_id="instance",
            user_id=user_id,
        )
        run = await runner.run(fixture)
    finally:
        await call_log.aclose()
    assert sent == ["Create Mara."]
    assert run.status == "success"
    assert run.bible_before.title == ""
    assert run.bible_after is not None
    named = next(check for check in run.checks if check.name == "entity_named:Mara")
    assert named.status == "fail"
    assert any(
        check.name == "tool_calls" and check.status == "pass" for check in run.checks
    )
    assert run.tool_summary is not None
    assert run.tool_summary.messages_without_tool_calls == 1


@pytest.mark.asyncio
async def test_two_writer_configs_print_side_by_side(
    engine: AsyncEngine, user_id: str, settings: Settings
) -> None:
    evals = SqlEvalStore(engine)
    fixture = await evals.put_fixture(
        user_id,
        "named-cast",
        FixtureDraft(
            title="Named cast",
            workflow="chat",
            judge_targets=[],
            messages=["Create Mara."],
            expectations=[Expectation(entity_named="Mara")],
        ),
    )

    class _ByConfig:
        async def resolve(self, user_id: str, node_id: str) -> SimpleNamespace:
            del user_id, node_id
            return _binding()

        async def resolve_config(
            self, user_id: str, node_id: str, config_id: str
        ) -> SimpleNamespace:
            del user_id, node_id
            return SimpleNamespace(
                config=ModelConfig(
                    id=config_id, name=config_id, model=f"writer/{config_id}"
                )
            )

    async def send(**kwargs: object) -> Turn:
        return _turn(story_id=str(kwargs["story_id"]))

    call_log = SqlCallLogStore(settings.call_log_db_path)
    try:
        runner = Runner(
            store=evals,
            stories=SqlStoryStore(engine),
            conversations=SqlConversationStore(engine),
            call_log=call_log,
            bindings=_ByConfig(),  # type: ignore[arg-type]
            send=send,
            instance_id="instance",
            user_id=user_id,
        )
        first = await runner.run(fixture, config_id="alpha")
        second = await runner.run(fixture, config_id="beta")
    finally:
        await call_log.aclose()
    text = format_comparison(compare([first, second]))
    assert "writer/alpha" in text
    assert "writer/beta" in text
    assert "entity_named:Mara" in text


@pytest.mark.asyncio
async def test_cleanup_deletes_only_the_story_that_run_created(
    engine: AsyncEngine, user_id: str, settings: Settings
) -> None:
    evals = SqlEvalStore(engine)
    stories = SqlStoryStore(engine)
    kept = await stories.create(user_id)
    fixture = await evals.put_fixture(
        user_id,
        "named-cast",
        FixtureDraft(
            title="Named cast",
            workflow="chat",
            judge_targets=[],
            messages=["Create Mara."],
            expectations=[Expectation(entity_named="Mara")],
        ),
    )

    async def send(**kwargs: object) -> Turn:
        return _turn(story_id=str(kwargs["story_id"]))

    call_log = SqlCallLogStore(settings.call_log_db_path)
    try:
        runner = Runner(
            store=evals,
            stories=stories,
            conversations=SqlConversationStore(engine),
            call_log=call_log,
            bindings=_Bindings(),  # type: ignore[arg-type]
            send=send,
            instance_id="instance",
            user_id=user_id,
        )
        await runner.discard(kept.story_id, "a-writer-thread")
        first = await runner.begin(fixture)
        second = await runner.begin(fixture)
        finished = await runner.complete(first, fixture)
        await runner.discard(first.story_id, first.thread_id)
        await stories.load(EVAL_USER_ID, second.story_id)
        with pytest.raises(StoryNotFoundError):
            await stories.load(EVAL_USER_ID, first.story_id)
        await runner.discard(second.story_id, second.thread_id)
    finally:
        await call_log.aclose()
    assert finished.bible_after is not None
    assert [row.story_id for row in await stories.list_stories(user_id)] == [
        kept.story_id
    ]
    assert await stories.list_stories(EVAL_USER_ID) == []
    await stories.load(user_id, kept.story_id)
