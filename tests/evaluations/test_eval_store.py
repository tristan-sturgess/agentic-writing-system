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
from agentic_writing_system.evaluations.suite import load_suite, load_suite_set_files
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.story_bible.records import StoryDocument

NOTES_SET = "Scenes: facts on the notes"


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
        "scene-dinner",
        "scene-envelope",
        "scene-fence",
        "scene-last-boat",
        "scene-locked-gate",
        "scene-long-contract",
        "scene-records-ashes",
        "scene-records-chapel",
        "scene-records-crossing",
        "scene-records-dinner",
        "scene-records-drying-floor",
        "scene-records-envelope",
        "scene-records-lease",
        "scene-records-lift",
        "scene-records-seven",
        "scene-records-unopened-letter",
        "scene-refusal",
        "scene-silent-room",
        "scene-station-kitchen",
        "scene-the-name",
        "scene-three-at-table",
        "scene-two-lives",
        "scene-unopened-letter",
        "scene-wrong-clock",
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
    sets = {item.title: item for item in await SqlEvalStore(engine).list_sets(user_id)}
    for spec in load_suite_set_files():
        found = sets[spec.title]
        assert found.note == spec.note
        assert [member.fixture_id for member in found.members] == spec.fixture_ids


@pytest.mark.asyncio
async def test_loading_again_restores_a_suite_set_without_a_second_copy(
    engine: AsyncEngine, user_id: str
) -> None:
    store = SqlEvalStore(engine)
    await load_suite(store, user_id)
    first = {item.title: item.set_id for item in await store.list_sets(user_id)}
    clean = next(
        item for item in await store.list_sets(user_id) if item.title == NOTES_SET
    )
    await store.add_member(user_id, clean.set_id, "named-cast")
    await store.rename_set(user_id, clean.set_id, clean.title, "edited")
    await load_suite(store, user_id)
    again = await store.list_sets(user_id)
    assert {item.title: item.set_id for item in again} == first
    restored = next(item for item in again if item.title == NOTES_SET)
    assert restored.note == next(
        spec.note for spec in load_suite_set_files() if spec.title == NOTES_SET
    )
    assert [member.fixture_id for member in restored.members] == next(
        spec.fixture_ids for spec in load_suite_set_files() if spec.title == NOTES_SET
    )
    kept = await store.create_set(user_id, "Morning notes", "mine")
    await load_suite(store, user_id)
    titles = {item.title: item for item in await store.list_sets(user_id)}
    assert titles["Morning notes"].set_id == kept.set_id
    assert titles["Morning notes"].note == "mine"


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


@pytest.mark.asyncio
async def test_membership_leaves_the_fixture_and_delete_leaves_runs(
    engine: AsyncEngine, user_id: str
) -> None:
    from agentic_writing_system.stores.sql_eval_store import (
        MemberAlreadyPresentError,
        UnknownFixtureError,
    )
    from agentic_writing_system.stores.users import SqlUserStore

    store = SqlEvalStore(engine)
    await store.put_fixture(user_id, "alpha", _draft("Alpha"))
    await store.put_fixture(user_id, "beta", _draft("Beta"))
    await store.put_fixture(user_id, "gamma", _draft("Gamma"))
    await SqlUserStore(engine).ensure_user("other")
    await store.put_fixture("other", "theirs", _draft("Theirs"))

    first = await store.create_set(user_id, "Morning", "the short list")
    second = await store.create_set(user_id, "Evening", "")
    await store.add_member(user_id, first.set_id, "alpha")
    await store.add_member(user_id, first.set_id, "beta")
    await store.add_member(user_id, first.set_id, "gamma")
    await store.add_member(user_id, second.set_id, "beta")
    with pytest.raises(MemberAlreadyPresentError):
        await store.add_member(user_id, first.set_id, "beta")
    with pytest.raises(UnknownFixtureError):
        await store.add_member(user_id, first.set_id, "theirs")
    with pytest.raises(UnknownFixtureError):
        await store.add_member(user_id, first.set_id, "missing")
    assert await store.add_member("other", first.set_id, "theirs") is None

    removed = await store.remove_member(user_id, first.set_id, "beta")
    assert removed is not None
    assert [(member.fixture_id, member.position) for member in removed.members] == [
        ("alpha", 0),
        ("gamma", 1),
    ]
    assert await store.get_fixture(user_id, "beta") is not None
    assert await store.remove_member(user_id, first.set_id, "beta") is None
    again = await store.add_member(user_id, first.set_id, "beta")
    assert again is not None
    assert [member.fixture_id for member in again.members] == ["alpha", "gamma", "beta"]

    run = _run(user_id)
    await store.start_run(run)
    assert await store.delete_set(user_id, first.set_id) is True
    assert await store.get_set(user_id, first.set_id) is None
    from sqlalchemy import select

    from agentic_writing_system.stores.tables import eval_set_members

    async with engine.connect() as conn:
        left = (
            await conn.execute(
                select(eval_set_members).where(
                    eval_set_members.c.set_id == first.set_id
                )
            )
        ).all()
    assert left == []
    assert await store.get_fixture(user_id, "alpha") is not None
    assert await store.get_run(user_id, run.eval_id) is not None
    evening = await store.get_set(user_id, second.set_id)
    assert evening is not None
    assert [member.fixture_id for member in evening.members] == ["beta"]
    assert await store.delete_set("other", second.set_id) is False
    renamed = await store.rename_set(user_id, second.set_id, "Night", "later")
    assert renamed is not None
    assert renamed.title == "Night"
    assert renamed.note == "later"
    assert await store.rename_set("other", second.set_id, "Nope", "") is None


@pytest.mark.asyncio
async def test_a_batch_advances_on_success_or_error_and_stops_on_cancel(
    engine: AsyncEngine, user_id: str
) -> None:
    from agentic_writing_system.stores.sql_eval_store import BatchAlreadyRunningError

    store = SqlEvalStore(engine)
    batch = await store.start_batch(
        user_id,
        fixture_ids=["alpha", "beta", "gamma"],
        set_id="set-1",
        comment="wip",
        base_commit="abc",
        config_id="",
        judge_config_ids=[],
        probe_config_ids=[],
        instance_id="alive",
        live_instance_ids=frozenset({"alive"}),
    )
    with pytest.raises(BatchAlreadyRunningError):
        await store.start_batch(
            user_id,
            fixture_ids=["alpha"],
            set_id="",
            comment="",
            base_commit="",
            config_id="",
            judge_config_ids=[],
            probe_config_ids=[],
            instance_id="alive",
            live_instance_ids=frozenset({"alive"}),
        )
    # A batch whose process is gone does not count as the running batch.
    waiting = await store.start_batch(
        user_id,
        fixture_ids=["alpha"],
        set_id="",
        comment="",
        base_commit="",
        config_id="",
        judge_config_ids=[],
        probe_config_ids=[],
        instance_id="other",
        live_instance_ids=frozenset(),
    )
    assert waiting.batch_id != batch.batch_id
    assert await store.running_batch(user_id, frozenset({"alive"})) is not None
    # The new row is also running, on an instance that is not alive, so the
    # live read is still the first batch. Drop the extra row's claim by
    # cancelling it so the advance assertions stay on one batch.
    await store.cancel_batch(user_id, waiting.batch_id)

    moved = await store.advance_batch(
        user_id, batch.batch_id, fixture_id="alpha", status="success"
    )
    assert moved is not None
    assert moved.fixture_id == "beta"
    assert moved.batch.next_index == 1
    assert moved.batch.status == "running"
    again = await store.advance_batch(
        user_id, batch.batch_id, fixture_id="alpha", status="success"
    )
    assert again is None
    erred = await store.advance_batch(
        user_id, batch.batch_id, fixture_id="beta", status="error"
    )
    assert erred is not None
    assert erred.fixture_id == "gamma"
    stopped = await store.advance_batch(
        user_id, batch.batch_id, fixture_id="gamma", status="cancelled"
    )
    assert stopped is not None
    assert stopped.fixture_id is None
    assert stopped.batch.status == "cancelled"
    assert stopped.batch.next_index == 2
    stored = await store.get_batch(user_id, batch.batch_id)
    assert stored is not None
    assert stored.status == "cancelled"
    assert await store.running_batch(user_id, frozenset({"alive"})) is None
    assert await store.get_batch("other", batch.batch_id) is None


@pytest.mark.asyncio
async def test_the_last_fixture_finishes_the_batch(
    engine: AsyncEngine, user_id: str
) -> None:
    store = SqlEvalStore(engine)
    batch = await store.start_batch(
        user_id,
        fixture_ids=["alpha", "beta"],
        set_id="",
        comment="",
        base_commit="",
        config_id="writer",
        judge_config_ids=["judge"],
        probe_config_ids=[],
        instance_id="alive",
        live_instance_ids=frozenset({"alive"}),
    )
    await store.advance_batch(
        user_id, batch.batch_id, fixture_id="alpha", status="error"
    )
    done = await store.advance_batch(
        user_id, batch.batch_id, fixture_id="beta", status="success"
    )
    assert done is not None
    assert done.fixture_id is None
    assert done.batch.status == "finished"
    assert done.batch.next_index == 2
    assert done.batch.config_id == "writer"
    assert done.batch.judge_config_ids == ["judge"]
    assert done.batch.set_id == ""


@pytest.mark.asyncio
async def test_a_run_stores_the_comment_the_base_commit_and_the_batch(
    engine: AsyncEngine, user_id: str
) -> None:
    store = SqlEvalStore(engine)
    run = _run(user_id).model_copy(
        update={"comment": "uncommitted", "base_commit": "abc123", "batch_id": ""}
    )
    await store.start_run(run)
    stored = await store.get_run(user_id, run.eval_id)
    assert stored is not None
    assert stored.comment == "uncommitted"
    assert stored.base_commit == "abc123"
    assert stored.batch_id == ""
