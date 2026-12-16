"""The runner stores probe answers and one score row per judge config."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from sqlalchemy.ext.asyncio import AsyncEngine
from tests.evaluations.reading import ReadingModel

from agentic_writing_system.agents.binding import ModelBindings
from agentic_writing_system.evaluations.comparison import compare, spreads
from agentic_writing_system.evaluations.judge import (
    BIBLE_RUBRIC_VERSION,
    PROSE_JUDGE_PROMPT,
    PROSE_RUBRIC_VERSION,
)
from agentic_writing_system.evaluations.models import (
    FixtureDraft,
    ProbeQuestion,
    Score,
)
from agentic_writing_system.evaluations.report import format_comparison
from agentic_writing_system.evaluations.runner import Runner
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.config_store import ConfigStore
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_conversation_store import SqlConversationStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.turn_store import Turn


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
async def test_probe_results_and_two_judges_are_stored_and_printed(
    engine: AsyncEngine,
    user_id: str,
    settings: Settings,
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    call_log_store: SqlCallLogStore,
) -> None:
    await secrets_store.set(user_id, "sk-test-not-a-real-key")
    await config_store.save(
        user_id,
        ModelConfig(id="second-judge", name="Second judge", model="m/second"),
    )
    evals = SqlEvalStore(engine)
    fixture = await evals.put_fixture(
        user_id,
        "unnamed-cast",
        FixtureDraft(
            title="Unnamed cast",
            workflow="chat",
            judge_targets=["bible"],
            messages=["Three characters and a place."],
            expectations=[],
            probes=[
                ProbeQuestion(
                    name="three_characters",
                    question="At least three of the entities are characters.",
                ),
                ProbeQuestion(
                    name="one_place",
                    question="At least one of the entities is a place.",
                ),
                ProbeQuestion(
                    name="character_relationship",
                    question="An assertion relates two of the characters.",
                ),
            ],
        ),
    )

    def factory(config: ModelConfig, key: str) -> BaseChatModel:
        del config, key
        return ReadingModel()

    bindings = ModelBindings(
        config_store,
        secrets_store,
        call_log_store,
        "test-instance",
        chat_model_factory=factory,
        retry_initial_delay=0.0,
    )

    async def send(**kwargs: object) -> Turn:
        return _turn(story_id=str(kwargs["story_id"]))

    runner = Runner(
        store=evals,
        stories=SqlStoryStore(engine),
        conversations=SqlConversationStore(engine),
        call_log=call_log_store,
        bindings=bindings,
        send=send,
        instance_id="test-instance",
        user_id=user_id,
    )
    run = await runner.run(
        fixture,
        judge_config_ids=["judgment", "second-judge"],
    )
    by_name = {probe.name: probe for probe in run.probes}
    assert set(by_name) == {"three_characters", "one_place", "character_relationship"}
    assert by_name["three_characters"].status == "fail"
    assert by_name["three_characters"].call_ids
    models = {score.judge_model for score in run.scores}
    assert "m/second" in models
    assert len(models) == 2
    assert len(run.scores) == 6
    text = format_comparison(compare([run]))
    assert "median" in text
    assert "three_characters" in text
    assert run.judge_error == ""


def test_a_range_wider_than_one_is_marked() -> None:
    rows = [
        Score(
            score_id="a",
            target="bible",
            dimension="instruction_adherence",
            rubric_id="bible",
            rubric_version="1",
            value=2,
            source="judge",
            note="Senna is missing.",
            judge_model="m/a",
        ),
        Score(
            score_id="b",
            target="bible",
            dimension="instruction_adherence",
            rubric_id="bible",
            rubric_version="1",
            value=5,
            source="judge",
            note="The cast is present.",
            judge_model="m/b",
        ),
    ]
    found = spreads(rows)
    assert len(found) == 1
    assert found[0].median == 3.5
    assert found[0].low == 2
    assert found[0].high == 5
    assert found[0].spread is True


def test_the_prose_rubric_anchors_the_scale_at_version_two() -> None:
    assert BIBLE_RUBRIC_VERSION == "1"
    assert PROSE_RUBRIC_VERSION == "2"
    assert "A 5 names no weakness on that dimension." in PROSE_JUDGE_PROMPT
    assert "coherence 3: a repeated or contradictory beat" in PROSE_JUDGE_PROMPT
    assert "It is not unresolved tension." in PROSE_JUDGE_PROMPT
