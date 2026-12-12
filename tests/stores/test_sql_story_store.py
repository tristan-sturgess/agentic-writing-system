"""Tests for the SQLite story store adapter."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.engine import create_app_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import (
    Change,
    CommitSource,
    Conflict,
    CreateRow,
    DeleteRow,
    GuardRow,
    RowOp,
    Saved,
    SourceKind,
    StoryNotFoundError,
    UpdateRow,
)
from agentic_writing_system.stores.tables import commits
from agentic_writing_system.stores.users import SqlUserStore


@pytest.mark.asyncio
async def test_reload_after_engine_dispose(
    settings: Settings,
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    await story_store.save(
        user_id,
        story.story_id,
        [
            CreateRow(record_id="e1", kind="entity", fields={"name": "A"}, names=[]),
            CreateRow(
                record_id="e2", kind="entity", fields={"name": "B"}, names=["e1"]
            ),
        ],
        CommitSource(source="user"),
    )
    loaded = await story_store.load(user_id, story.story_id)
    assert len(loaded.records) == 2
    assert loaded.records[0].record_id == "e1"
    assert loaded.records[1].revision == 1

    engine = story_store._engine
    await engine.dispose()
    await asyncio.to_thread(run_migrations, settings)
    new_engine = create_app_engine(settings)
    reloaded_store = SqlStoryStore(new_engine)
    again = await reloaded_store.load(user_id, story.story_id)
    await new_engine.dispose()

    assert again.story.story_id == loaded.story.story_id
    assert again.story.revision == loaded.story.revision
    assert [r.record_id for r in again.records] == [r.record_id for r in loaded.records]
    assert [r.revision for r in again.records] == [r.revision for r in loaded.records]


@pytest.mark.asyncio
async def test_ownership(
    engine: AsyncEngine,
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    other = SqlUserStore(engine)
    await other.ensure_user("other")
    other_store = SqlStoryStore(engine)

    with pytest.raises(StoryNotFoundError):
        await other_store.load("other", story.story_id)
    listed = await other_store.list_stories("other")
    assert story.story_id not in {s.story_id for s in listed}


@pytest.mark.asyncio
async def test_create_update_delete_revisions(
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    r1 = await story_store.save(
        user_id,
        story.story_id,
        [CreateRow(record_id="p1", kind="property", fields={"v": 1}, names=[])],
        CommitSource(source="user"),
    )
    assert isinstance(r1, Saved)
    assert r1.revisions["p1"] == 1

    loaded = await story_store.load(user_id, story.story_id)
    rec = loaded.records[0]
    r2 = await story_store.save(
        user_id,
        story.story_id,
        [
            UpdateRow(
                record_id="p1",
                expected_revision=rec.revision,
                fields={"v": 2},
                names=[],
            )
        ],
        CommitSource(source="user"),
    )
    assert isinstance(r2, Saved)
    assert r2.revisions["p1"] == 2

    loaded = await story_store.load(user_id, story.story_id)
    rec = loaded.records[0]
    r3 = await story_store.save(
        user_id,
        story.story_id,
        [DeleteRow(record_id="p1", expected_revision=rec.revision)],
        CommitSource(source="user"),
    )
    assert isinstance(r3, Saved)
    final = await story_store.load(user_id, story.story_id)
    assert final.records == []


@pytest.mark.asyncio
async def test_concurrent_save_conflict_all_or_nothing(
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    await story_store.save(
        user_id,
        story.story_id,
        [CreateRow(record_id="a", kind="entity", fields={}, names=[])],
        CommitSource(source="user"),
    )
    snap = await story_store.load(user_id, story.story_id)
    rev = snap.records[0].revision

    cs1 = [
        UpdateRow(record_id="a", expected_revision=rev, fields={"n": 1}, names=[]),
    ]
    cs2: list[RowOp] = [
        UpdateRow(record_id="a", expected_revision=rev, fields={"n": 2}, names=[]),
        CreateRow(record_id="b", kind="entity", fields={}, names=[]),
    ]
    src = CommitSource(source="user")
    first = await story_store.save(user_id, story.story_id, cs1, src)
    second = await story_store.save(user_id, story.story_id, cs2, src)
    assert isinstance(first, Saved)
    assert isinstance(second, Conflict)
    assert second.rows[0].reason == "revision_mismatch"
    assert second.rows[0].current is not None

    after = await story_store.load(user_id, story.story_id)
    assert len(after.records) == 1
    assert after.records[0].fields == {"n": 1}
    assert after.records[0].revision == 2


@pytest.mark.asyncio
async def test_duplicate_create_already_exists(
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    await story_store.save(
        user_id,
        story.story_id,
        [CreateRow(record_id="x", kind="entity", fields={}, names=[])],
        CommitSource(source="user"),
    )
    again = await story_store.save(
        user_id,
        story.story_id,
        [CreateRow(record_id="x", kind="entity", fields={}, names=[])],
        CommitSource(source="user"),
    )
    assert isinstance(again, Conflict)
    assert again.rows[0].reason == "already_exists"


@pytest.mark.asyncio
async def test_dangling_name_both_directions(
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    missing = await story_store.save(
        user_id,
        story.story_id,
        [CreateRow(record_id="a", kind="entity", fields={}, names=["ghost"])],
        CommitSource(source="user"),
    )
    assert isinstance(missing, Conflict)
    assert missing.rows[0].reason == "dangling_name"
    assert missing.rows[0].missing_names == ["ghost"]

    await story_store.save(
        user_id,
        story.story_id,
        [
            CreateRow(record_id="a", kind="entity", fields={}, names=[]),
            CreateRow(record_id="b", kind="entity", fields={}, names=["a"]),
        ],
        CommitSource(source="user"),
    )
    loaded = await story_store.load(user_id, story.story_id)
    by_id = {r.record_id: r for r in loaded.records}
    blocked = await story_store.save(
        user_id,
        story.story_id,
        [DeleteRow(record_id="a", expected_revision=by_id["a"].revision)],
        CommitSource(source="user"),
    )
    assert isinstance(blocked, Conflict)
    assert blocked.rows[0].reason == "dangling_name"
    assert "a" in blocked.rows[0].missing_names


@pytest.mark.asyncio
async def test_guard_revision_and_conflict(
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    await story_store.save(
        user_id,
        story.story_id,
        [CreateRow(record_id="u", kind="entity", fields={}, names=[])],
        CommitSource(source="user"),
    )
    loaded = await story_store.load(user_id, story.story_id)
    rev = loaded.records[0].revision
    g1 = await story_store.save(
        user_id,
        story.story_id,
        [GuardRow(record_id="u", expected_revision=rev)],
        CommitSource(source="user"),
    )
    assert isinstance(g1, Saved)
    assert g1.revisions["u"] == 2

    g2 = await story_store.save(
        user_id,
        story.story_id,
        [GuardRow(record_id="u", expected_revision=rev)],
        CommitSource(source="user"),
    )
    assert isinstance(g2, Conflict)
    assert g2.rows[0].reason == "revision_mismatch"


@pytest.mark.asyncio
async def test_commit_record_and_history(
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    source = CommitSource(
        source="tool",
        thread_id="t1",
        run_id="r1",
        tool_call_id="tc1",
    )
    s1 = await story_store.save(
        user_id,
        story.story_id,
        [CreateRow(record_id="c", kind="entity", fields={"x": 1}, names=[])],
        source,
    )
    assert isinstance(s1, Saved)
    loaded = await story_store.load(user_id, story.story_id)
    rec = loaded.records[0]
    await story_store.save(
        user_id,
        story.story_id,
        [
            UpdateRow(
                record_id="c",
                expected_revision=rec.revision,
                fields={"x": 2},
                names=[],
            )
        ],
        CommitSource(source="user"),
    )
    loaded = await story_store.load(user_id, story.story_id)
    rec = loaded.records[0]
    s3 = await story_store.save(
        user_id,
        story.story_id,
        [DeleteRow(record_id="c", expected_revision=rec.revision)],
        CommitSource(source="user"),
    )
    await story_store.save(
        user_id,
        story.story_id,
        [
            UpdateRow(
                record_id=None,
                expected_revision=1,
                fields={"title": "T"},
                names=[],
            )
        ],
        CommitSource(source="user"),
    )

    hist = await story_store.history(user_id, story.story_id)
    assert len(hist) == 4
    assert hist[0].committed_at >= hist[1].committed_at

    create_commit = next(h for h in hist if any(c.op == "create" for c in h.changes))
    assert create_commit.source == "tool"
    assert create_commit.thread_id == "t1"
    assert create_commit.run_id == "r1"
    assert create_commit.tool_call_id == "tc1"
    ch = create_commit.changes[0]
    assert ch.before is None
    assert ch.after == {"x": 1}

    def is_c_update(c: Change) -> bool:
        return c.op == "update" and c.record_id == "c"

    update_commit = next(h for h in hist if any(is_c_update(c) for c in h.changes))
    uch = update_commit.changes[0]
    assert uch.before == {"x": 1}
    assert uch.after == {"x": 2}

    delete_commit = next(h for h in hist if any(c.op == "delete" for c in h.changes))
    assert delete_commit.changes[0].before == {"x": 2}
    assert delete_commit.changes[0].after is None

    story_commit = next(h for h in hist if any(c.kind == "story" for c in h.changes))
    assert story_commit.changes[0].record_id is None
    assert story_commit.changes[0].after == {"title": "T"}
    assert isinstance(s3, Saved)


@pytest.mark.asyncio
async def test_parallel_save_same_row(
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    await story_store.save(
        user_id,
        story.story_id,
        [CreateRow(record_id="z", kind="entity", fields={"v": 0}, names=[])],
        CommitSource(source="user"),
    )
    snap = await story_store.load(user_id, story.story_id)
    rev = snap.records[0].revision
    cs_a = [
        UpdateRow(record_id="z", expected_revision=rev, fields={"v": 1}, names=[]),
    ]
    cs_b = [
        UpdateRow(record_id="z", expected_revision=rev, fields={"v": 2}, names=[]),
    ]

    r_a, r_b = await asyncio.gather(
        story_store.save(user_id, story.story_id, cs_a, CommitSource(source="user")),
        story_store.save(user_id, story.story_id, cs_b, CommitSource(source="user")),
    )
    outcomes = {type(r) for r in (r_a, r_b)}
    assert Saved in outcomes
    assert Conflict in outcomes


@pytest.mark.asyncio
async def test_parallel_save_different_rows(
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    await story_store.save(
        user_id,
        story.story_id,
        [
            CreateRow(record_id="r1", kind="entity", fields={"v": 1}, names=[]),
            CreateRow(record_id="r2", kind="entity", fields={"v": 1}, names=[]),
        ],
        CommitSource(source="user"),
    )
    snap = await story_store.load(user_id, story.story_id)
    by_id = {r.record_id: r for r in snap.records}

    r_a, r_b = await asyncio.gather(
        story_store.save(
            user_id,
            story.story_id,
            [
                UpdateRow(
                    record_id="r1",
                    expected_revision=by_id["r1"].revision,
                    fields={"v": 10},
                    names=[],
                )
            ],
            CommitSource(source="user"),
        ),
        story_store.save(
            user_id,
            story.story_id,
            [
                UpdateRow(
                    record_id="r2",
                    expected_revision=by_id["r2"].revision,
                    fields={"v": 20},
                    names=[],
                )
            ],
            CommitSource(source="user"),
        ),
    )
    assert isinstance(r_a, Saved)
    assert isinstance(r_b, Saved)
    final = await story_store.load(user_id, story.story_id)
    vals = {r.record_id: r.fields["v"] for r in final.records}
    assert vals == {"r1": 10, "r2": 20}


@pytest.mark.asyncio
async def test_delete_removes_story_and_history(
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    await story_store.save(
        user_id,
        story.story_id,
        [CreateRow(record_id="d", kind="entity", fields={}, names=[])],
        CommitSource(source="user"),
    )
    assert await story_store.history(user_id, story.story_id)
    await story_store.delete(user_id, story.story_id)
    with pytest.raises(StoryNotFoundError):
        await story_store.load(user_id, story.story_id)


async def _save(
    story_store: SqlStoryStore,
    user_id: str,
    story_id: str,
    record_id: str,
    source: CommitSource,
) -> str:
    saved = await story_store.save(
        user_id,
        story_id,
        [
            CreateRow(
                record_id=record_id, kind="entity", fields={"name": record_id}, names=[]
            )
        ],
        source,
    )
    assert isinstance(saved, Saved)
    return saved.commit_id


@pytest.mark.asyncio
async def test_history_filters_by_source_thread_and_run(
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    user_commit = await _save(
        story_store, user_id, story_id, "e-user", CommitSource(source="user")
    )
    tool_a = await _save(
        story_store,
        user_id,
        story_id,
        "e-tool-a",
        CommitSource(
            source="tool", thread_id="thread-a", run_id="run-a", tool_call_id="c1"
        ),
    )
    client = await _save(
        story_store,
        user_id,
        story_id,
        "e-client",
        CommitSource(source="api", run_id="run-client"),
    )
    tool_b = await _save(
        story_store,
        user_id,
        story_id,
        "e-tool-b",
        CommitSource(
            source="tool", thread_id="thread-a", run_id="run-b", tool_call_id="c2"
        ),
    )

    async def ids(
        *,
        sources: list[SourceKind] | None = None,
        thread_id: str | None = None,
        run_id: str | None = None,
    ) -> list[str]:
        rows = await story_store.history(
            user_id,
            story_id,
            sources=sources,
            thread_id=thread_id,
            run_id=run_id,
        )
        return [row.commit_id for row in rows]

    assert await ids(sources=["tool"]) == [tool_b, tool_a]
    assert await ids(sources=["user", "api"]) == [client, user_commit]
    assert await ids(thread_id="thread-a") == [tool_b, tool_a]
    assert await ids(thread_id="") == [client, user_commit]
    assert await ids(run_id="run-a") == [tool_a]
    assert await ids(thread_id="thread-a", run_id="run-b") == [tool_b]
    assert await ids(thread_id="", run_id="run-client") == [client]
    assert await ids(sources=["import"]) == []
    with pytest.raises(StoryNotFoundError):
        await story_store.history(user_id, "missing", sources=["user"])


@pytest.mark.asyncio
async def test_history_time_range_includes_from_and_excludes_to(
    engine: AsyncEngine,
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    story_id = story.story_id
    commit_ids = [
        await _save(
            story_store, user_id, story_id, f"e{index}", CommitSource(source="user")
        )
        for index in range(4)
    ]
    moments = [
        datetime(2026, 3, 1, 12, 0, tzinfo=UTC),
        datetime(2026, 3, 2, 12, 0, tzinfo=UTC),
        datetime(2026, 3, 3, 12, 0, tzinfo=UTC),
        datetime(2026, 3, 4, 12, 0, tzinfo=UTC),
    ]
    async with engine.begin() as conn:
        for commit_id, moment in zip(commit_ids, moments, strict=True):
            await conn.execute(
                update(commits)
                .where(commits.c.commit_id == commit_id)
                .values(committed_at=moment)
            )

    start, end = moments[1], moments[2]

    async def ids(
        committed_from: datetime | None = None,
        committed_to: datetime | None = None,
    ) -> list[str]:
        rows = await story_store.history(
            user_id,
            story_id,
            committed_from=committed_from,
            committed_to=committed_to,
        )
        return [row.commit_id for row in rows]

    # from is inclusive: the commit at March 2 stays, and March 1 is out.
    assert await ids(committed_from=start) == list(reversed(commit_ids[1:]))
    # to is exclusive: the commit at March 3 is out, and March 2 stays.
    assert await ids(committed_to=end) == list(reversed(commit_ids[:2]))
    assert await ids(committed_from=start, committed_to=end) == [commit_ids[1]]
    assert await ids(committed_from=start, committed_to=start) == []
    # 13:00 at UTC+1 is 12:00 UTC, the March 2 commit. The zone is not the wall clock.
    same_instant = datetime(2026, 3, 2, 13, 0, tzinfo=timezone(timedelta(hours=1)))
    assert await ids(committed_from=same_instant, committed_to=end) == [commit_ids[1]]


async def test_load_does_not_wait_for_a_writer(
    engine: AsyncEngine,
    user_id: str,
    story_store: SqlStoryStore,
) -> None:
    story = await story_store.create(user_id)
    # An open write transaction holds SQLite's write lock.
    async with engine.begin():
        loaded = await asyncio.wait_for(
            story_store.load(user_id, story.story_id), timeout=2
        )
    assert loaded.story.story_id == story.story_id
