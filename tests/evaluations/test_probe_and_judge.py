"""The runner stores probe answers and one score row per judge config."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from sqlalchemy.ext.asyncio import AsyncEngine
from tests.evaluations.reading import ReadingModel

from agentic_writing_system.agents.binding import ModelBindings
from agentic_writing_system.agents.scene.run import SceneResult
from agentic_writing_system.evaluations.comparison import compare, spreads
from agentic_writing_system.evaluations.judge import (
    BIBLE_RUBRIC_VERSION,
    PROSE_RUBRIC_VERSION,
    fidelity_user_message,
    issues_note,
    prose_reading_prompt,
    prose_user_message,
    score_from_issues,
)
from agentic_writing_system.evaluations.models import (
    FixtureDraft,
    IssueSeverity,
    ProbeQuestion,
    Score,
    ScoreIssue,
)
from agentic_writing_system.evaluations.report import format_comparison
from agentic_writing_system.evaluations.runner import Runner
from agentic_writing_system.evaluations.suite import load_suite, load_suite_files
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.config_store import ConfigStore
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_conversation_store import SqlConversationStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import CommitSource
from agentic_writing_system.stores.turn_store import Turn
from agentic_writing_system.stores.users import EVAL_USER_ID
from agentic_writing_system.story_bible.commit import commit
from agentic_writing_system.story_bible.records import NarrativeUnitPatch
from agentic_writing_system.story_bible.rules import Refusal
from agentic_writing_system.story_bible.writes import UpdateUnit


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


def _issues(*severities: IssueSeverity) -> list[ScoreIssue]:
    return [
        ScoreIssue(quote=f"q{index}", problem=f"p{index}", severity=severity)
        for index, severity in enumerate(severities)
    ]


@pytest.mark.parametrize(
    ("severities", "expected"),
    [
        ((), 5),
        (("minor",), 5),
        (("minor", "minor"), 4),
        (("minor",) * 6, 4),
        (("major",), 4),
        (("major", "minor", "minor"), 4),
        (("major", "major"), 3),
        (("major",) * 5, 3),
        (("critical",), 2),
        (("critical", "major", "major"), 2),
        (("critical", "critical"), 1),
    ],
)
def test_the_prose_score_is_the_rule_on_the_issues(
    severities: tuple[IssueSeverity, ...], expected: int
) -> None:
    assert score_from_issues(_issues(*severities)) == expected


def test_the_note_lists_the_worst_issue_first() -> None:
    note = issues_note(
        [
            ScoreIssue(quote="", problem="A slip.", severity="minor"),
            ScoreIssue(quote="Owen said", problem="He names it.", severity="critical"),
        ]
    )
    assert note.startswith('critical: He names it. ("Owen said")')
    assert note.endswith("minor: A slip.")
    assert "no issues" in issues_note([])


def test_the_prose_rubric_is_version_six_and_reads_one_dimension() -> None:
    assert BIBLE_RUBRIC_VERSION == "1"
    assert PROSE_RUBRIC_VERSION == "6"
    prompt = prose_reading_prompt("coherence")
    assert "The dimension is coherence:" in prompt
    assert "You do not give a score." in prompt
    assert "It is not unresolved tension." in prompt
    assert "prose_quality" not in prompt
    assert "a reveal that happens a second time" in prompt
    assert "reread, or work out something, the issue is at least major" in prompt
    assert "a beat the brief names is major" in prompt
    assert "the scene's action centres on is major" in prompt
    assert "duplicated" not in prose_reading_prompt("scene_effectiveness")
    assert "writing style" not in prose_reading_prompt("prose_quality")
    fidelity = prose_reading_prompt("bible_fidelity")
    assert "The dimension is bible_fidelity:" in fidelity
    assert "the brief wins" in fidelity
    assert "A fact the scene does not bring into play is not an issue" in fidelity


def test_only_the_fidelity_reading_is_given_the_whole_bible() -> None:
    drafts = dict(load_suite_files())
    before = drafts["scene-records-dinner"].starting_document
    assert before is not None
    after = before.model_copy(
        update={
            "units": [
                unit.model_copy(update={"prose": "They ate."}) for unit in before.units
            ]
        }
    )
    reading = prose_user_message(before, after)
    assert "Writing style" not in reading
    assert "will not mention the money" not in reading
    assert "Entity Ruth" in reading
    assert reading.endswith("Prose:\nThey ate.")
    fidelity = fidelity_user_message(before, after)
    assert fidelity.startswith("Brief:\nThey eat dinner.")
    assert "Tone: Careful, domestic" in fidelity
    assert "Writing style: Close third" in fidelity
    assert "Property: Ruth will not mention the money Owen owes her." in fidelity
    assert "Assertion about Ruth, Owen\nOwen owes Ruth three months' rent" in fidelity
    assert "Event Owen moves in\nTakes part: Owen, Ruth" in fidelity
    assert "Entity Dora" in fidelity
    assert fidelity.endswith("Prose:\nThey ate.")


@pytest.mark.asyncio
async def test_each_prose_dimension_is_read_on_its_own_and_scored_by_the_rule(
    engine: AsyncEngine,
    user_id: str,
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    call_log_store: SqlCallLogStore,
) -> None:
    await secrets_store.set(user_id, "sk-test-not-a-real-key")
    evals = SqlEvalStore(engine)
    stories = SqlStoryStore(engine)
    stored = await load_suite(evals, user_id)
    fixture = next(item for item in stored if item.fixture_id == "scene-records-dinner")
    prose = "Ruth set the bowls down. She thought of the rent, and said it."

    async def write(**kwargs: object) -> SceneResult:
        story_id = str(kwargs["story_id"])
        loaded = await stories.load(EVAL_USER_ID, story_id)
        row = next(r for r in loaded.records if r.record_id == "unit_dinner")
        outcome = await commit(
            stories,
            EVAL_USER_ID,
            story_id,
            [
                UpdateUnit(
                    id="unit_dinner",
                    revision=row.revision,
                    fields=NarrativeUnitPatch(prose=prose),
                )
            ],
            CommitSource(source="eval", run_id=str(kwargs["workflow_run_id"])),
        )
        assert not isinstance(outcome, Refusal)
        return SceneResult(status="finished", prose=prose)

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
    runner = Runner(
        store=evals,
        stories=stories,
        conversations=SqlConversationStore(engine),
        call_log=call_log_store,
        bindings=bindings,
        send=write,  # type: ignore[arg-type]
        scene_run=write,
        instance_id="test-instance",
        user_id=user_id,
    )
    run = await runner.run(fixture)
    assert run.judge_error == ""
    reloaded = await evals.get_run(user_id, run.eval_id)
    assert reloaded is not None
    by_dimension = {score.dimension: score for score in reloaded.scores}
    assert set(by_dimension) == {
        "coherence",
        "prose_quality",
        "scene_effectiveness",
        "bible_fidelity",
    }
    assert {score.rubric_version for score in reloaded.scores} == {"6"}
    assert by_dimension["prose_quality"].value == 5
    assert by_dimension["prose_quality"].issues == []
    assert by_dimension["coherence"].value == 5
    assert by_dimension["coherence"].note == "minor: The bread is cut twice."
    effectiveness = by_dimension["scene_effectiveness"]
    assert effectiveness.value == 2
    assert effectiveness.issues[0].severity == "critical"
    assert effectiveness.issues[0].quote == "the rent"
    call_ids = [score.judge_call_ids for score in reloaded.scores]
    assert all(len(ids) == 1 for ids in call_ids)
    assert len({ids[0] for ids in call_ids}) == 4
    fidelity = by_dimension["bible_fidelity"]
    assert fidelity.value == 2
    assert fidelity.issues[0].problem.startswith("Ruth raises the rent")
