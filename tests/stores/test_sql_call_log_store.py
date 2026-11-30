"""The call log on a real SQLite file, including a file that cannot be read."""

from __future__ import annotations

import asyncio
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agentic_writing_system.call_log.records import (
    CallLogFilters,
    CallOutcome,
    ModelCallRecord,
    ToolCallRecord,
)
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.story_store import StoreBusyError

_COLUMNS = (
    "call_id",
    "kind",
    "user_id",
    "status",
    "started_at",
    "run_id",
    "thread_id",
    "workflow_run_id",
    "story_id",
    "workflow",
    "node_id",
    "config_id",
    "parent_call_id",
    "record",
)


def _model(call_id: str, **updates: object) -> ModelCallRecord:
    fields: dict[str, object] = {
        "call_id": call_id,
        "user_id": "local",
        "status": "running",
        "started_at": "2026-01-01T00:00:00+00:00",
    }
    fields.update(updates)
    return ModelCallRecord.model_validate(fields)


def _open(settings: Settings, *, busy_timeout_ms: int = 5000) -> SqlCallLogStore:
    run_migrations(settings)
    return SqlCallLogStore(settings.call_log_db_path, busy_timeout_ms=busy_timeout_ms)


def test_start_then_finish_is_one_record(settings: Settings) -> None:
    store = _open(settings)
    store.start(_model("call-1", run_id="run-1"))
    store.finish(
        "call-1",
        CallOutcome(
            status="success",
            finished_at="2026-01-01T00:00:02+00:00",
            duration_ms=15,
            response_text="hello",
        ),
    )
    got = store.get("local", "call-1")
    assert isinstance(got, ModelCallRecord)
    assert got.status == "success"
    assert got.response_text == "hello"
    assert got.duration_ms == 15
    assert got.finished_at == "2026-01-01T00:00:02+00:00"
    assert got.started_at == "2026-01-01T00:00:00+00:00"
    assert got.run_id == "run-1"
    assert got.error == ""


def test_add_lands_a_tool_record(settings: Settings) -> None:
    store = _open(settings)
    tool = ToolCallRecord(
        call_id="tool-1",
        user_id="local",
        parent_call_id="call-1",
        tool_call_id="call_1",
        started_at="2026-01-01T00:00:03+00:00",
        finished_at="2026-01-01T00:00:04+00:00",
        status="success",
        tool_name="echo",
        arguments={"text": "hi"},
        result="hi",
        duration_ms=4,
        run_id="run-1",
    )
    store.add(tool)
    got = store.get("local", "tool-1")
    assert got == tool


def test_finish_for_an_unknown_id_lands(settings: Settings) -> None:
    store = _open(settings)
    store.finish(
        "missing",
        CallOutcome(
            status="error",
            finished_at="2026-01-02T00:00:00+00:00",
            duration_ms=9,
            error="the provider refused",
        ),
    )
    got = store.get("", "missing")
    assert isinstance(got, ModelCallRecord)
    assert got.status == "error"
    assert got.error == "the provider refused"
    assert got.user_id == ""
    assert got.story_id == ""
    assert got.workflow == ""
    assert got.node_id == ""
    assert got.config_id == ""
    assert got.run_id == ""
    assert got.instance_id == ""


def test_two_users_do_not_see_each_others_records(settings: Settings) -> None:
    store = _open(settings)
    store.add(_model("alice-1", user_id="alice", status="success"))
    store.add(_model("bob-1", user_id="bob", status="success"))
    assert store.get("alice", "bob-1") is None
    assert store.get("bob", "alice-1") is None
    assert [record.call_id for record in store.list("alice")] == ["alice-1"]
    assert [record.call_id for record in store.list("bob")] == ["bob-1"]


def test_list_is_newest_first_and_each_filter_narrows(settings: Settings) -> None:
    store = _open(settings)
    older = _model(
        "older",
        started_at="2026-01-01T00:00:01+00:00",
        status="success",
        run_id="run-old",
        thread_id="thread-old",
        workflow_run_id="wf-old",
        story_id="story-old",
        workflow="chat",
        node_id="chat",
        config_id="orchestration",
    )
    newer = _model(
        "newer",
        started_at="2026-01-01T00:00:02+00:00",
        status="success",
        run_id="run-new",
        thread_id="thread-new",
        workflow_run_id="wf-new",
        story_id="story-new",
        workflow="command",
        node_id="judge",
        config_id="judgment",
    )
    tool = ToolCallRecord(
        call_id="tool",
        user_id="local",
        parent_call_id="older",
        tool_call_id="call_9",
        started_at="2026-01-01T00:00:03+00:00",
        finished_at="2026-01-01T00:00:03+00:00",
        status="success",
        tool_name="echo",
        run_id="run-old",
        result="ok",
    )
    store.add(older)
    store.add(newer)
    store.add(tool)
    assert [record.call_id for record in store.list("local")] == [
        "tool",
        "newer",
        "older",
    ]
    assert _ids(store, CallLogFilters(run_id="run-old")) == ["tool", "older"]
    assert _ids(store, CallLogFilters(thread_id="thread-new")) == ["newer"]
    assert _ids(store, CallLogFilters(workflow_run_id="wf-old")) == ["older"]
    assert _ids(store, CallLogFilters(story_id="story-new")) == ["newer"]
    assert _ids(store, CallLogFilters(workflow="command")) == ["newer"]
    assert _ids(store, CallLogFilters(node_id="chat")) == ["older"]
    assert _ids(store, CallLogFilters(config_id="judgment")) == ["newer"]
    assert _ids(store, CallLogFilters(kind="model_call")) == ["newer", "older"]
    assert _ids(store, CallLogFilters(kind="tool_call")) == ["tool"]
    assert _ids(store, CallLogFilters(parent_call_id="older")) == ["tool"]
    assert _ids(store, CallLogFilters(run_id="run-new"), limit=1) == ["newer"]


def test_many_sync_writes_from_threads_all_land(settings: Settings) -> None:
    store = _open(settings)

    def write(index: int) -> None:
        store.add(
            _model(
                f"sync-{index}",
                status="success",
                started_at=f"2026-01-01T00:00:{index:02d}+00:00",
            )
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(24)))
    found = store.list("local")
    assert {record.call_id for record in found} == {
        f"sync-{index}" for index in range(24)
    }


async def test_many_async_writes_all_land(settings: Settings) -> None:
    await asyncio.to_thread(run_migrations, settings)
    store = SqlCallLogStore(settings.call_log_db_path)

    async def write(index: int) -> None:
        await store.aadd(
            _model(
                f"async-{index}",
                status="success",
                started_at=f"2026-02-01T00:00:{index:02d}+00:00",
            )
        )

    await asyncio.gather(*(write(index) for index in range(24)))
    found = await store.alist("local")
    assert {record.call_id for record in found} == {
        f"async-{index}" for index in range(24)
    }


async def test_a_sync_write_is_read_through_the_async_form(settings: Settings) -> None:
    await asyncio.to_thread(run_migrations, settings)
    store = SqlCallLogStore(settings.call_log_db_path)
    store.start(_model("crossed", run_id="run-x"))
    store.finish(
        "crossed",
        CallOutcome(
            status="success",
            finished_at="2026-01-01T00:00:09+00:00",
            duration_ms=2,
            response_text="from sync",
        ),
    )
    got = await store.aget("local", "crossed")
    assert isinstance(got, ModelCallRecord)
    assert got.response_text == "from sync"
    assert got.status == "success"


def test_an_unreadable_record_is_skipped(settings: Settings) -> None:
    store = _open(settings)
    store.add(_model("good", status="success"))
    _insert_raw(settings.call_log_db_path, "bad", "not json at all")
    _insert_raw(
        settings.call_log_db_path,
        "incomplete",
        '{"kind": "model_call", "call_id": "incomplete"}',
    )
    assert [record.call_id for record in store.list("local")] == ["good"]
    assert store.get("local", "bad") is None
    assert store.get("local", "incomplete") is None
    assert store.get("local", "good") is not None


def test_a_garbage_log_at_startup_is_replaced(settings: Settings) -> None:
    run_migrations(settings)
    with sqlite3.connect(settings.app_db_path) as conn:
        conn.execute(
            "INSERT INTO users (user_id, created_at) VALUES (?, ?)",
            ("local", "2026-01-01 00:00:00"),
        )
        conn.commit()
    settings.call_log_db_path.write_bytes(b"this is not a database")

    run_migrations(settings)

    renamed = list(settings.data_dir.glob("call_log.sqlite.unreadable-*"))
    assert len(renamed) == 1
    assert not list(settings.data_dir.glob("app.sqlite.unreadable-*"))
    assert not list(settings.data_dir.glob("secrets.sqlite.unreadable-*"))
    with sqlite3.connect(settings.app_db_path) as conn:
        assert conn.execute("SELECT user_id FROM users").fetchone() == ("local",)
    with sqlite3.connect(settings.secrets_db_path) as conn:
        assert "api_keys" in {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    store = SqlCallLogStore(settings.call_log_db_path)
    store.add(_model("after", status="success"))
    assert store.get("local", "after") is not None


def test_a_running_store_recovers_a_garbage_file(settings: Settings) -> None:
    store = _open(settings)
    store.add(_model("before", status="success"))
    _trash(settings.call_log_db_path)
    store.add(_model("after", status="success", response_text="landed"))
    assert store.get("local", "before") is None
    got = store.get("local", "after")
    assert isinstance(got, ModelCallRecord)
    assert got.response_text == "landed"
    assert list(settings.data_dir.glob("call_log.sqlite.unreadable-*"))


async def test_a_running_async_store_recovers_a_garbage_file(
    settings: Settings,
) -> None:
    await asyncio.to_thread(run_migrations, settings)
    store = SqlCallLogStore(settings.call_log_db_path)
    await store.aadd(_model("before", status="success"))
    _trash(settings.call_log_db_path)
    await store.aadd(_model("after", status="success", response_text="landed"))
    assert await store.aget("local", "before") is None
    got = await store.aget("local", "after")
    assert isinstance(got, ModelCallRecord)
    assert got.response_text == "landed"
    assert list(settings.data_dir.glob("call_log.sqlite.unreadable-*"))


def test_a_read_returns_while_another_connection_holds_the_write_lock(
    settings: Settings,
) -> None:
    store = _open(settings, busy_timeout_ms=50)
    store.add(_model("visible", status="success", response_text="there"))
    holder = sqlite3.connect(settings.call_log_db_path)
    holder.execute("BEGIN IMMEDIATE")
    try:
        got = store.get("local", "visible")
    finally:
        holder.rollback()
        holder.close()
    assert isinstance(got, ModelCallRecord)
    assert got.response_text == "there"


def test_a_locked_database_is_not_renamed(settings: Settings) -> None:
    store = _open(settings, busy_timeout_ms=50)
    holder = sqlite3.connect(settings.call_log_db_path)
    try:
        store.add(_model("before", status="success"))
        holder.execute("BEGIN IMMEDIATE")
        with pytest.raises(StoreBusyError):
            store.add(_model("blocked", status="success"))
        assert not list(settings.data_dir.glob("call_log.sqlite.unreadable-*"))
        holder.rollback()
        store.add(_model("after", status="success"))
        assert store.get("local", "after") is not None
        assert store.get("local", "before") is not None
    finally:
        holder.close()


def _ids(
    store: SqlCallLogStore, filters: CallLogFilters, limit: int | None = None
) -> list[str]:
    return [record.call_id for record in store.list("local", filters, limit=limit)]


def _insert_raw(path: Path, call_id: str, document: str) -> None:
    placeholders = ", ".join("?" for _ in _COLUMNS)
    names = ", ".join(_COLUMNS)
    values = [
        call_id,
        "model_call",
        "local",
        "success",
        "2026-01-01T00:00:00+00:00",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        document,
    ]
    with sqlite3.connect(path) as conn:
        conn.execute(f"INSERT INTO calls ({names}) VALUES ({placeholders})", values)
        conn.commit()


def test_a_heartbeat_is_one_row_and_a_later_beat_keeps_the_start(
    settings: Settings,
) -> None:
    store = _open(settings)
    started = datetime(2026, 1, 1, tzinfo=UTC)
    first = datetime(2026, 1, 1, 0, 0, 30, tzinfo=UTC)
    second = datetime(2026, 1, 1, 0, 1, tzinfo=UTC)
    store.beat("inst-a", started_at=started, beat_at=first)
    store.beat("inst-a", started_at=datetime(2026, 6, 1, tzinfo=UTC), beat_at=second)
    store.beat("inst-b", started_at=started, beat_at=first)
    rows = {row.instance_id: row for row in store.heartbeats()}
    assert rows["inst-a"].started_at == started
    assert rows["inst-a"].beat_at == second
    assert rows["inst-b"].beat_at == first
    assert len(rows) == 2


def test_an_unreadable_heartbeat_row_is_skipped(settings: Settings) -> None:
    store = _open(settings)
    when = datetime(2026, 1, 1, tzinfo=UTC)
    store.beat("good", started_at=when, beat_at=when)
    with sqlite3.connect(settings.call_log_db_path) as conn:
        conn.execute(
            "INSERT INTO heartbeats (instance_id, started_at, beat_at) "
            "VALUES (?, ?, ?)",
            ("bad", "not-a-time", "also-not"),
        )
        conn.commit()
    assert [row.instance_id for row in store.heartbeats()] == ["good"]


def _trash(path: Path) -> None:
    payload = b"GARBAGE-NOT-SQLITE" * 400
    for candidate in (path, Path(f"{path}-wal")):
        if not candidate.exists():
            continue
        with candidate.open("r+b") as handle:
            handle.seek(0)
            handle.write(payload)
            handle.truncate()
