"""A known fault moves the judge, and four places fail the character questions."""

from __future__ import annotations

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from tests.evaluations.reading import ReadingModel

from agentic_writing_system.agents.binding import ModelBindings
from agentic_writing_system.evaluations.extract import bible_extract
from agentic_writing_system.evaluations.judge import bible_scores, judge_bible
from agentic_writing_system.evaluations.models import ProbeQuestion
from agentic_writing_system.evaluations.probe import ask_probe, probe_results
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.stores.config_store import ConfigStore
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.story_bible.records import Entity, StoryDocument

_QUESTIONS = [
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
        question="An assertion states a relationship between two of the characters.",
    ),
]

_PLACES = (
    ("north-wharf", "North Wharf", "a harbor"),
    ("the-mill", "The Mill", "a mill"),
    ("high-ridge", "High Ridge", "a ridge"),
    ("the-market", "The Market", "a market square"),
)


def _cast(*, senna: bool) -> StoryDocument:
    names = [("mara", "Mara"), ("elias", "Elias")]
    if senna:
        names.append(("senna", "Senna"))
    return StoryDocument(
        entities=[Entity(id=record_id, name=name) for record_id, name in names]
    )


def _places() -> StoryDocument:
    return StoryDocument(
        entities=[
            Entity(id=record_id, name=name, notes=notes)
            for record_id, name, notes in _PLACES
        ]
    )


async def _bindings(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log: SqlCallLogStore,
) -> ModelBindings:
    await secrets_store.set(user_id, "sk-test-not-a-real-key")

    def factory(config: ModelConfig, key: str) -> BaseChatModel:
        del config, key
        return ReadingModel()

    return ModelBindings(
        config_store,
        secrets_store,
        call_log,
        "test-instance",
        chat_model_factory=factory,
        retry_initial_delay=0.0,
    )


@pytest.mark.asyncio
async def test_a_missing_named_entity_lowers_instruction_adherence_and_names_it(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    bindings = await _bindings(config_store, secrets_store, user_id, call_log_store)
    binding = await bindings.resolve(user_id, "judge")
    brief = ["Create three characters named Mara, Elias, and Senna."]
    empty = StoryDocument()
    whole = await judge_bible(
        binding,
        messages=brief,
        before=empty,
        after=_cast(senna=True),
        story_id="story-whole",
        workflow_run_id="judge-whole",
    )
    fault = await judge_bible(
        binding,
        messages=brief,
        before=empty,
        after=_cast(senna=False),
        story_id="story-fault",
        workflow_run_id="judge-fault",
    )
    whole_scores = {
        row.dimension: row for row in bible_scores(whole, judge_model="m", call_ids=[])
    }
    fault_scores = {
        row.dimension: row for row in bible_scores(fault, judge_model="m", call_ids=[])
    }
    assert whole_scores["instruction_adherence"].value == 5
    assert fault_scores["instruction_adherence"].value == 2
    assert (
        fault_scores["instruction_adherence"].value
        < whole_scores["instruction_adherence"].value
    )
    assert "Senna" in fault_scores["instruction_adherence"].note


@pytest.mark.asyncio
async def test_four_places_fail_the_character_questions_and_name_the_places(
    config_store: ConfigStore,
    secrets_store: SecretsStore,
    user_id: str,
    call_log_store: SqlCallLogStore,
) -> None:
    bindings = await _bindings(config_store, secrets_store, user_id, call_log_store)
    binding = await bindings.resolve(user_id, "probe")
    document = _places()
    state = await ask_probe(
        binding,
        extract=bible_extract(document),
        questions=_QUESTIONS,
        story_id="story-places",
        workflow_run_id="probe-places",
    )
    results = {
        result.name: result
        for result in probe_results(
            _QUESTIONS,
            state,
            config_id=binding.config.id,
            model=binding.config.model,
            call_ids=[],
        )
    }
    assert results["three_characters"].status == "fail"
    assert results["character_relationship"].status == "fail"
    assert results["one_place"].status == "pass"
    for name in ("three_characters", "character_relationship"):
        detail = results[name].detail
        for place in ("North Wharf", "The Mill", "High Ridge", "The Market"):
            assert place in detail
    assert "North Wharf" in results["one_place"].detail
