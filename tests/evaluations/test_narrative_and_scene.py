"""Narrative and scene fixtures, their checks, and how the runner starts them."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine
from tests.evaluations.test_runner import _Bindings

from agentic_writing_system.agents.narrative.prompt import NARRATIVE_PROMPT
from agentic_writing_system.agents.scene.prompts import (
    CRITIQUE_PROMPT,
    DRAFT_PROMPT,
    OUTLINE_PROMPT,
    REWRITE_PROMPT,
)
from agentic_writing_system.agents.scene.run import SceneResult
from agentic_writing_system.evaluations.checks import no_prose_check, prose_only_check
from agentic_writing_system.evaluations.expectations import evaluate_expectations
from agentic_writing_system.evaluations.models import Expectation, FixtureDraft
from agentic_writing_system.evaluations.runner import Runner, text_hash
from agentic_writing_system.evaluations.suite import (
    load_suite_files,
    load_suite_set_files,
)
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_conversation_store import SqlConversationStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import CommitSource
from agentic_writing_system.stores.turn_store import Turn
from agentic_writing_system.stores.users import EVAL_USER_ID
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.story_bible.records import (
    Entity,
    Event,
    NarrativeUnit,
    NarrativeUnitPatch,
    StoryDocument,
)
from agentic_writing_system.story_bible.rules import check_document
from agentic_writing_system.story_bible.writes import UpdateUnit


def test_a_chat_fixture_sends_a_message_and_a_scene_fixture_sends_none() -> None:
    with pytest.raises(ValidationError):
        FixtureDraft(title="Empty", workflow="chat", messages=[])
    with pytest.raises(ValidationError):
        FixtureDraft(title="Spoken", workflow="scene", messages=["Write it."])
    scene = FixtureDraft(
        title="Quiet",
        workflow="scene",
        messages=[],
        judge_targets=["prose"],
    )
    assert scene.messages == []


def test_the_suite_loads_two_narrative_fixtures_and_two_scene_fixtures() -> None:
    drafts = dict(load_suite_files())
    narrative = {
        name for name, draft in drafts.items() if draft.workflow == "narrative"
    }
    scene = {name for name, draft in drafts.items() if draft.workflow == "scene"}
    assert narrative == {"narrative-events", "narrative-brief-change"}
    assert {"scene-conversation", "scene-conflict"} <= scene
    assert drafts["narrative-events"].judge_targets == []
    assert drafts["scene-conversation"].judge_targets == ["prose"]
    assert drafts["scene-conversation"].messages == []
    assert drafts["narrative-brief-change"].expectations[0].after_message == 2


def test_the_writing_sets_name_scene_fixtures_the_bible_accepts() -> None:
    drafts = dict(load_suite_files())
    by_title = {spec.title: spec.fixture_ids for spec in load_suite_set_files()}
    notes = by_title["Scenes: facts on the notes"]
    records = by_title["Scenes: facts in the records"]
    assert len(notes) == 14
    assert not set(notes) & set(records)
    for fixture_id in notes + records:
        draft = drafts[fixture_id]
        assert draft.workflow == "scene"
        assert draft.messages == []
        assert draft.judge_targets == ["prose"]
        document = draft.starting_document
        assert document is not None
        assert check_document(document) == []
        leaves = [unit for unit in document.units if not unit.child_ids]
        assert len(leaves) == 1
        assert leaves[0].type == "scene"
        assert leaves[0].brief


def test_a_records_fixture_keeps_its_facts_off_the_notes() -> None:
    drafts = dict(load_suite_files())
    by_title = {spec.title: spec.fixture_ids for spec in load_suite_set_files()}
    for fixture_id in by_title["Scenes: facts in the records"]:
        document = drafts[fixture_id].starting_document
        assert document is not None
        assert all(len(entity.notes) <= 60 for entity in document.entities)
        assert document.properties
        subjects = set(document.units[0].subject_ids)
        assert any(entity.id not in subjects for entity in document.entities)


def test_a_leaf_depicts_a_subject_by_its_title() -> None:
    document = StoryDocument(
        events=[Event(id="event_the_leaving", title="The leaving")],
        units=[
            NarrativeUnit(
                id="unit_the_road",
                title="The road",
                subject_ids=["event_the_leaving"],
            )
        ],
        unit_ids=["unit_the_road"],
    )
    checks = evaluate_expectations(
        [Expectation(leaf_depicts="The leaving.")],
        document,
        after_message=None,
    )
    assert checks[0].status == "pass"
    missed = evaluate_expectations(
        [Expectation(leaf_depicts="The leaving")],
        StoryDocument(
            events=document.events,
            units=[
                NarrativeUnit(
                    id="unit_act",
                    title="Act",
                    child_ids=["unit_the_road"],
                    subject_ids=["event_the_leaving"],
                )
            ],
        ),
        after_message=None,
    )
    assert missed[0].status == "fail"


def test_a_brief_matches_a_phrase_after_normalization() -> None:
    document = StoryDocument(
        units=[
            NarrativeUnit(
                id="unit_the_gate",
                title="The gate",
                brief="The lamp must not break.",
            )
        ]
    )
    checks = evaluate_expectations(
        [
            Expectation(
                after_message=2,
                unit_brief_containing="the lamp must not break",
            )
        ],
        document,
        after_message=2,
    )
    assert checks[0].name == "unit_brief_containing:the lamp must not break"
    assert checks[0].status == "pass"
    assert checks[0].after_message == 2


def test_no_prose_fails_when_a_unit_has_text() -> None:
    empty = no_prose_check(StoryDocument())
    assert empty.status == "pass"
    filled = no_prose_check(
        StoryDocument(
            units=[
                NarrativeUnit(id="unit_the_gate", title="The gate", prose="She left.")
            ]
        )
    )
    assert filled.status == "fail"
    assert "unit_the_gate" in filled.detail


def test_prose_only_accepts_the_leaf_prose_and_nothing_else() -> None:
    before = StoryDocument(
        writing_style="Plain.",
        entities=[Entity(id="entity_mara", name="Mara")],
        units=[
            NarrativeUnit(
                id="unit_the_gate",
                title="The gate",
                brief="Mara leaves.",
                subject_ids=["entity_mara"],
            )
        ],
        unit_ids=["unit_the_gate"],
    )
    after = before.model_copy(
        update={
            "units": [
                before.units[0].model_copy(update={"prose": "She opened the gate."})
            ]
        }
    )
    assert prose_only_check(before, after).status == "pass"
    tagged = before.model_copy(
        update={
            "units": [
                before.units[0].model_copy(update={"prose": "She left. <tool_call>"})
            ]
        }
    )
    assert prose_only_check(before, tagged).status == "fail"
    retitled = before.model_copy(
        update={
            "units": [
                before.units[0].model_copy(
                    update={"prose": "She left.", "title": "After"}
                )
            ]
        }
    )
    assert prose_only_check(before, retitled).status == "fail"
    assert prose_only_check(before, before).status == "fail"


def _turn(story_id: str) -> Turn:
    return Turn(
        turn_id="turn-1",
        conversation_id="c",
        story_id=story_id,
        user_id=EVAL_USER_ID,
        run_id="r",
        workflow_run_id="w",
        instance_id="i",
        status="success",
        stop_requested_at=None,
        ended_by=None,
        started_at=datetime(2026, 12, 13, tzinfo=UTC),
        finished_at=datetime(2026, 12, 13, tzinfo=UTC),
        error=None,
    )


@pytest.mark.asyncio
async def test_a_narrative_run_uses_the_narrative_conversation(
    engine: AsyncEngine, user_id: str, settings: Settings
) -> None:
    drafts = dict(load_suite_files())
    evals = SqlEvalStore(engine)
    fixture = await evals.put_fixture(
        user_id, "narrative-events", drafts["narrative-events"]
    )
    conversations = SqlConversationStore(engine)
    sent: list[str] = []

    async def send_narrative(**kwargs: object) -> Turn:
        sent.append(str(kwargs["text"]))
        return _turn(str(kwargs["story_id"]))

    call_log = SqlCallLogStore(settings.call_log_db_path)
    try:
        runner = Runner(
            store=evals,
            stories=SqlStoryStore(engine),
            conversations=conversations,
            call_log=call_log,
            bindings=_Bindings(),  # type: ignore[arg-type]
            send=send_narrative,
            send_narrative=send_narrative,
            instance_id="instance",
            user_id=user_id,
        )
        started = await runner.begin(fixture)
        conversation = await conversations.get(EVAL_USER_ID, started.thread_id)
        finished = await runner.complete(started, fixture)
        await runner.discard(started.story_id, started.thread_id)
    finally:
        await call_log.aclose()
    assert conversation is not None
    assert conversation.workflow == "narrative"
    assert started.base_prompt_hash == text_hash(NARRATIVE_PROMPT)
    assert sent == drafts["narrative-events"].messages
    names = {check.name for check in finished.checks}
    assert "no_prose" in names
    assert "tool_calls" in names
    assert "leaf_depicts:The departure" in names


@pytest.mark.asyncio
async def test_a_scene_run_has_no_conversation_and_records_prose_only(
    engine: AsyncEngine,
    user_id: str,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drafts = dict(load_suite_files())
    evals = SqlEvalStore(engine)
    fixture = await evals.put_fixture(
        user_id, "scene-conversation", drafts["scene-conversation"]
    )
    stories = SqlStoryStore(engine)

    async def write_prose(*_args: object, **kwargs: object) -> SceneResult:
        story_id = str(kwargs["story_id"])
        stored = await stories.load(EVAL_USER_ID, story_id)
        document = document_from_stored(stored)
        outcome = await commit(
            stories,
            EVAL_USER_ID,
            story_id,
            [
                UpdateUnit(
                    id=document.units[0].id,
                    fields=NarrativeUnitPatch(prose="Mara said she was leaving."),
                )
            ],
            CommitSource(source="workflow", run_id=str(kwargs["workflow_run_id"])),
        )
        assert isinstance(outcome, Committed)
        return SceneResult(status="finished", prose="Mara said she was leaving.")

    monkeypatch.setattr(
        "agentic_writing_system.evaluations.runner.run_fixture_scene", write_prose
    )
    conversations = SqlConversationStore(engine)
    call_log = SqlCallLogStore(settings.call_log_db_path)
    try:
        runner = Runner(
            store=evals,
            stories=stories,
            conversations=conversations,
            call_log=call_log,
            bindings=_Bindings(),  # type: ignore[arg-type]
            send=write_prose,  # type: ignore[arg-type]
            instance_id="instance",
            user_id=user_id,
        )
        started = await runner.begin(fixture)
        assert started.thread_id == ""
        assert await conversations.latest(EVAL_USER_ID, started.story_id) is None
        assert started.base_prompt_hash == text_hash(
            "\n\n".join([OUTLINE_PROMPT, DRAFT_PROMPT, CRITIQUE_PROMPT, REWRITE_PROMPT])
        )
        finished = await runner.complete(started, fixture)
        await runner.discard(started.story_id, started.thread_id)
    finally:
        await call_log.aclose()
    assert finished.status == "success"
    prose = next(check for check in finished.checks if check.name == "prose_only")
    assert prose.status == "pass"
    assert "tool_calls" not in {check.name for check in finished.checks}
    assert finished.bible_after is not None
    assert finished.bible_after.units[0].prose == "Mara said she was leaving."
    assert finished.judge_error


@pytest.mark.asyncio
async def test_an_unfinished_scene_leaves_the_unit_unchanged(
    engine: AsyncEngine,
    user_id: str,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drafts = dict(load_suite_files())
    evals = SqlEvalStore(engine)
    fixture = await evals.put_fixture(
        user_id, "scene-conflict", drafts["scene-conflict"]
    )

    async def cut_off(*_args: object, **_kwargs: object) -> SceneResult:
        return SceneResult(
            status="error",
            prose="",
            message="The reply was cut off by the length limit.",
        )

    monkeypatch.setattr(
        "agentic_writing_system.evaluations.runner.run_fixture_scene", cut_off
    )
    call_log = SqlCallLogStore(settings.call_log_db_path)
    try:
        runner = Runner(
            store=evals,
            stories=SqlStoryStore(engine),
            conversations=SqlConversationStore(engine),
            call_log=call_log,
            bindings=_Bindings(),  # type: ignore[arg-type]
            send=cut_off,  # type: ignore[arg-type]
            instance_id="instance",
            user_id=user_id,
        )
        started = await runner.begin(fixture)
        finished = await runner.complete(started, fixture)
        await runner.discard(started.story_id, started.thread_id)
    finally:
        await call_log.aclose()
    assert finished.status == "error"
    assert finished.error == "The reply was cut off by the length limit."
    assert finished.bible_after is not None
    assert finished.bible_after.units[0].prose == ""
    prose = next(check for check in finished.checks if check.name == "prose_only")
    assert prose.status == "fail"
