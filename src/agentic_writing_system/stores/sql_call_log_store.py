"""SQLite adapter for the call-log store.

The log is `data/call_log.sqlite`, its own file, so a log that cannot be read
is replaced without touching the story or the API key. Sync and async methods
execute the same statements. A file that is not a database is renamed aside
and a new log is migrated to head; a locked database is not renamed.
"""

from __future__ import annotations

import asyncio
import builtins
import json
import logging
import threading
import time
from collections.abc import Awaitable, Callable, Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Column,
    MetaData,
    Table,
    Text,
    and_,
    bindparam,
    delete,
    func,
    insert,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql.dml import Insert, Update
from sqlalchemy.sql.selectable import Select

from agentic_writing_system.call_log.heartbeat import HeartbeatRow
from agentic_writing_system.call_log.records import (
    CallLogFilters,
    CallOutcome,
    CallRecord,
    CallRecords,
    ListCursor,
    ModelCallRecord,
    ToolCallRecord,
    apply_outcome,
    parse_record,
    record_from_outcome,
)
from agentic_writing_system.call_log.recovery import (
    is_busy,
    is_corrupt,
    quarantine_call_log,
)
from agentic_writing_system.stores.engine import (
    create_sqlite_engine,
    create_sync_sqlite_engine,
    read_only,
)
from agentic_writing_system.stores.migrate import upgrade_database
from agentic_writing_system.stores.story_store import StoreBusyError

logger = logging.getLogger(__name__)

_REVISION = "call_log@head"
# The busy timeout on the connection is five seconds. A few attempts after
# that cover a writer that outlasts one wait. The backoff is short so the
# event loop, which awaits it, is not held.
_BUSY_ATTEMPTS = 3
_BUSY_BACKOFF_S = 0.05

# Its own metadata: this table lives in call_log.sqlite, not app.sqlite.
metadata = MetaData()

calls = Table(
    "calls",
    metadata,
    Column("call_id", Text, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("user_id", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("started_at", Text, nullable=False),
    Column("run_id", Text, nullable=False),
    Column("thread_id", Text, nullable=False),
    Column("workflow_run_id", Text, nullable=False),
    Column("story_id", Text, nullable=False),
    Column("workflow", Text, nullable=False),
    Column("node_id", Text, nullable=False),
    Column("config_id", Text, nullable=False),
    Column("parent_call_id", Text, nullable=False),
    Column("record", Text, nullable=False),
)

heartbeats = Table(
    "heartbeats",
    metadata,
    Column("instance_id", Text, primary_key=True),
    Column("started_at", Text, nullable=False),
    Column("beat_at", Text, nullable=False),
)

# Built once. Sync and async connections both execute these.
_INSERT: Insert = insert(calls)
_UPDATE: Update = (
    update(calls)
    .where(calls.c.call_id == bindparam("b_call_id"))
    .values(
        kind=bindparam("kind"),
        user_id=bindparam("user_id"),
        status=bindparam("status"),
        started_at=bindparam("started_at"),
        run_id=bindparam("run_id"),
        thread_id=bindparam("thread_id"),
        workflow_run_id=bindparam("workflow_run_id"),
        story_id=bindparam("story_id"),
        workflow=bindparam("workflow"),
        node_id=bindparam("node_id"),
        config_id=bindparam("config_id"),
        parent_call_id=bindparam("parent_call_id"),
        record=bindparam("record"),
    )
)
_SELECT_BY_ID: Select[Any] = select(calls.c.record).where(
    calls.c.call_id == bindparam("b_call_id")
)
_SELECT_SCOPED: Select[Any] = select(calls.c.record).where(
    calls.c.call_id == bindparam("b_call_id"),
    calls.c.user_id == bindparam("b_user_id"),
)

_SELECT_HEARTBEATS: Select[Any] = select(
    heartbeats.c.instance_id,
    heartbeats.c.started_at,
    heartbeats.c.beat_at,
).order_by(heartbeats.c.instance_id)


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    else:
        value = value.astimezone(UTC)
    return value.isoformat()


def _parse_time(value: object) -> datetime:
    if not isinstance(value, str):
        raise TypeError
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _beat_statement(instance_id: str, started_at: datetime, beat_at: datetime) -> Any:
    """Insert the row, or move `beat_at` forward. `started_at` stays."""
    statement = sqlite_insert(heartbeats).values(
        instance_id=instance_id,
        started_at=_iso(started_at),
        beat_at=_iso(beat_at),
    )
    return statement.on_conflict_do_update(
        index_elements=[heartbeats.c.instance_id],
        set_={"beat_at": statement.excluded.beat_at},
    )


def _heartbeat_row(row: Any) -> HeartbeatRow | None:
    try:
        return HeartbeatRow(
            instance_id=str(row["instance_id"]),
            started_at=_parse_time(row["started_at"]),
            beat_at=_parse_time(row["beat_at"]),
        )
    except TypeError, ValueError, KeyError:
        logger.error(
            "skipping unreadable heartbeat row for %s", row.get("instance_id", "?")
        )
        return None


def _heartbeat_rows(rows: list[Any]) -> list[HeartbeatRow]:
    found: list[HeartbeatRow] = []
    for row in rows:
        parsed = _heartbeat_row(row)
        if parsed is not None:
            found.append(parsed)
    return found


_FILTER_COLUMNS = {
    "run_id": calls.c.run_id,
    "thread_id": calls.c.thread_id,
    "workflow_run_id": calls.c.workflow_run_id,
    "story_id": calls.c.story_id,
    "workflow": calls.c.workflow,
    "node_id": calls.c.node_id,
    "config_id": calls.c.config_id,
    "kind": calls.c.kind,
    "parent_call_id": calls.c.parent_call_id,
}


def _values(record: CallRecord) -> dict[str, Any]:
    parent = record.parent_call_id if isinstance(record, ToolCallRecord) else ""
    return {
        "call_id": record.call_id,
        "kind": record.kind,
        "user_id": record.user_id,
        "status": record.status,
        "started_at": record.started_at,
        "run_id": record.run_id,
        "thread_id": record.thread_id,
        "workflow_run_id": record.workflow_run_id,
        "story_id": record.story_id,
        "workflow": record.workflow,
        "node_id": record.node_id,
        "config_id": record.config_id,
        "parent_call_id": parent,
        "record": json.dumps(record.model_dump(mode="json"), ensure_ascii=False),
    }


def _update_params(record: CallRecord) -> dict[str, Any]:
    """The bind names of `_UPDATE`. `call_id` is the where-parameter, not a value."""
    values = _values(record)
    values["b_call_id"] = values.pop("call_id")
    return values


def _read_document(raw: object) -> CallRecord | None:
    if isinstance(raw, str):
        try:
            loaded = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return parse_record(loaded)
    return parse_record(raw)


def _list_statement(
    user_id: str,
    filters: CallLogFilters | None,
    limit: int | None,
    before: ListCursor | None,
) -> Select[Any]:
    statement = select(calls.c.record).where(calls.c.user_id == user_id)
    if filters is not None:
        for name, column in _FILTER_COLUMNS.items():
            value = getattr(filters, name)
            if value is not None:
                statement = statement.where(column == value)
    if before is not None:
        # Strictly older than the last row of the previous page. `call_id`
        # descending matches the order, so a tie in `started_at` continues.
        statement = statement.where(
            or_(
                calls.c.started_at < before.started_at,
                and_(
                    calls.c.started_at == before.started_at,
                    calls.c.call_id < before.call_id,
                ),
            )
        )
    statement = statement.order_by(calls.c.started_at.desc(), calls.c.call_id.desc())
    if limit is not None:
        statement = statement.limit(limit)
    return statement


def _delete_calls(
    user_id: str | None,
    excluding: Collection[str],
    live_instance_ids: Collection[str],
    older_than: datetime | None,
) -> Any:
    """Rows the retention routine removes.

    `instance_id` is not a column. It lives in the record document, which is
    why a live running call is recognized with `json_extract`. An empty
    exclusion set is not a `NOT IN ()`: that would keep every row.
    """
    conditions: list[Any] = []
    if user_id is not None:
        conditions.append(calls.c.user_id == user_id)
    if excluding:
        kept = list(excluding)
        conditions.append(calls.c.call_id.not_in(kept))
        conditions.append(calls.c.parent_call_id.not_in(kept))
    if live_instance_ids:
        instance = func.json_extract(calls.c.record, "$.instance_id")
        conditions.append(
            or_(
                calls.c.status != "running",
                instance.is_(None),
                instance.not_in(list(live_instance_ids)),
            )
        )
    if older_than is not None:
        conditions.append(calls.c.started_at < _iso(older_than))
    statement = delete(calls)
    if conditions:
        statement = statement.where(*conditions)
    return statement


def _delete_heartbeats(older_than: datetime) -> Any:
    return delete(heartbeats).where(heartbeats.c.beat_at < _iso(older_than))


def _removed(result: Any) -> int:
    count = result.rowcount
    if isinstance(count, int) and count >= 0:
        return count
    return 0


def _merged(raw: object, call_id: str, outcome: CallOutcome) -> CallRecord:
    parsed = _read_document(raw)
    if isinstance(parsed, ModelCallRecord):
        return apply_outcome(parsed, outcome)
    # A finish is a model-call outcome. An unreadable row, or a tool row,
    # is replaced by that outcome so the finish still lands.
    return record_from_outcome(call_id, outcome)


class SqlCallLogStore:
    """The call log on `call_log.sqlite`.

    The schema comes from the `call_log` migration. This store does not create
    it on open; startup migrates the file. Recovery migrates the replacement.
    """

    def __init__(self, path: Path, *, busy_timeout_ms: int = 5000) -> None:
        self._path = path
        self._lock = threading.Lock()
        # No pool: a connection lives for one operation, so recovery can rename
        # the file without waiting for a checked-in connection to let go.
        self._sync_engine = create_sync_sqlite_engine(
            path, pooled=False, busy_timeout_ms=busy_timeout_ms
        )
        self._async_engine = create_sqlite_engine(
            path, pooled=False, busy_timeout_ms=busy_timeout_ms
        )
        self._sync_reads = read_only(self._sync_engine)
        self._async_reads = read_only(self._async_engine)

    async def aclose(self) -> None:
        """Dispose both engines. The lifespan calls this on shutdown."""
        await self._async_engine.dispose()
        self._sync_engine.dispose()

    def start(self, record: ModelCallRecord) -> None:
        self._run(lambda conn: conn.execute(_INSERT, _values(record)))

    async def astart(self, record: ModelCallRecord) -> None:
        values = _values(record)
        await self._arun(lambda conn: conn.execute(_INSERT, values))

    def finish(self, call_id: str, outcome: CallOutcome) -> None:
        def op(conn: Connection) -> None:
            found = conn.execute(
                _SELECT_BY_ID, {"b_call_id": call_id}
            ).scalar_one_or_none()
            if found is None:
                conn.execute(_INSERT, _values(record_from_outcome(call_id, outcome)))
                return
            conn.execute(_UPDATE, _update_params(_merged(found, call_id, outcome)))

        self._run(op)

    async def afinish(self, call_id: str, outcome: CallOutcome) -> None:
        async def op(conn: Any) -> None:
            found = (
                await conn.execute(_SELECT_BY_ID, {"b_call_id": call_id})
            ).scalar_one_or_none()
            if found is None:
                await conn.execute(
                    _INSERT, _values(record_from_outcome(call_id, outcome))
                )
                return
            await conn.execute(
                _UPDATE, _update_params(_merged(found, call_id, outcome))
            )

        await self._arun(op)

    def add(self, record: ModelCallRecord | ToolCallRecord) -> None:
        self._run(lambda conn: conn.execute(_INSERT, _values(record)))

    async def aadd(self, record: ModelCallRecord | ToolCallRecord) -> None:
        values = _values(record)
        await self._arun(lambda conn: conn.execute(_INSERT, values))

    def get(self, user_id: str, call_id: str) -> CallRecord | None:
        def op(conn: Connection) -> object:
            return conn.execute(
                _SELECT_SCOPED, {"b_call_id": call_id, "b_user_id": user_id}
            ).scalar_one_or_none()

        return _read_document(self._run(op, reads=True))

    async def aget(self, user_id: str, call_id: str) -> CallRecord | None:
        async def op(conn: Any) -> object:
            return (
                await conn.execute(
                    _SELECT_SCOPED, {"b_call_id": call_id, "b_user_id": user_id}
                )
            ).scalar_one_or_none()

        return _read_document(await self._arun(op, reads=True))

    def list(
        self,
        user_id: str,
        filters: CallLogFilters | None = None,
        *,
        limit: int | None = None,
        before: ListCursor | None = None,
    ) -> CallRecords:
        statement = _list_statement(user_id, filters, limit, before)

        def op(conn: Connection) -> list[object]:
            return list(conn.execute(statement).scalars())

        return _records(self._run(op, reads=True))

    async def alist(
        self,
        user_id: str,
        filters: CallLogFilters | None = None,
        *,
        limit: int | None = None,
        before: ListCursor | None = None,
    ) -> CallRecords:
        statement = _list_statement(user_id, filters, limit, before)

        async def op(conn: Any) -> list[object]:
            return list((await conn.execute(statement)).scalars())

        return _records(await self._arun(op, reads=True))

    def delete(
        self,
        user_id: str | None,
        excluding: Collection[str],
        live_instance_ids: Collection[str],
        older_than: datetime | None = None,
    ) -> int:
        """Remove records and return how many were removed."""
        statement = _delete_calls(user_id, excluding, live_instance_ids, older_than)

        def op(conn: Connection) -> int:
            return _removed(conn.execute(statement))

        return int(self._run(op))

    async def adelete(
        self,
        user_id: str | None,
        excluding: Collection[str],
        live_instance_ids: Collection[str],
        older_than: datetime | None = None,
    ) -> int:
        """Remove records and return how many were removed."""
        statement = _delete_calls(user_id, excluding, live_instance_ids, older_than)

        async def op(conn: Any) -> int:
            return _removed(await conn.execute(statement))

        return int(await self._arun(op))

    def delete_heartbeats(self, *, older_than: datetime) -> int:
        """Remove heartbeat rows whose beat is strictly older than `older_than`."""
        statement = _delete_heartbeats(older_than)

        def op(conn: Connection) -> int:
            return _removed(conn.execute(statement))

        return int(self._run(op))

    async def adelete_heartbeats(self, *, older_than: datetime) -> int:
        """Remove heartbeat rows whose beat is strictly older than `older_than`."""
        statement = _delete_heartbeats(older_than)

        async def op(conn: Any) -> int:
            return _removed(await conn.execute(statement))

        return int(await self._arun(op))

    def beat(
        self, instance_id: str, *, started_at: datetime, beat_at: datetime
    ) -> None:
        """Insert this instance's heartbeat, or move its beat time forward."""
        statement = _beat_statement(instance_id, started_at, beat_at)
        self._run(lambda conn: conn.execute(statement))

    async def abeat(
        self, instance_id: str, *, started_at: datetime, beat_at: datetime
    ) -> None:
        """Insert this instance's heartbeat, or move its beat time forward."""
        statement = _beat_statement(instance_id, started_at, beat_at)
        await self._arun(lambda conn: conn.execute(statement))

    # `list` in this class is the call-listing method, so the annotation
    # names the builtin. Otherwise mypy reads `list` as that method.
    def heartbeats(self) -> builtins.list[HeartbeatRow]:
        """Every heartbeat row. A row that cannot be parsed is skipped."""

        def op(conn: Connection) -> list[Any]:
            return list(conn.execute(_SELECT_HEARTBEATS).mappings())

        return _heartbeat_rows(self._run(op, reads=True))

    async def aheartbeats(self) -> builtins.list[HeartbeatRow]:
        """Every heartbeat row. A row that cannot be parsed is skipped."""

        async def op(conn: Any) -> list[Any]:
            return list((await conn.execute(_SELECT_HEARTBEATS)).mappings())

        return _heartbeat_rows(await self._arun(op, reads=True))

    def _run(self, op: Callable[[Connection], Any], *, reads: bool = False) -> Any:
        try:
            return self._attempt(op, reads=reads)
        except SQLAlchemyError as exc:
            if is_corrupt(exc):
                self._recover(_reason(exc))
                return self._attempt(op, reads=reads)
            raise

    async def _arun(
        self, op: Callable[[Any], Awaitable[Any]], *, reads: bool = False
    ) -> Any:
        try:
            return await self._aattempt(op, reads=reads)
        except SQLAlchemyError as exc:
            if is_corrupt(exc):
                await self._arecover(_reason(exc))
                return await self._aattempt(op, reads=reads)
            raise

    def _attempt(self, op: Callable[[Connection], Any], *, reads: bool) -> Any:
        engine = self._sync_reads if reads else self._sync_engine
        for attempt in range(_BUSY_ATTEMPTS):
            try:
                with engine.begin() as conn:
                    return op(conn)
            except SQLAlchemyError as exc:
                if not is_busy(exc) or attempt + 1 == _BUSY_ATTEMPTS:
                    if is_busy(exc):
                        raise StoreBusyError("The call log is busy.") from exc
                    raise
                time.sleep(_BUSY_BACKOFF_S * (attempt + 1))
        msg = "the call log retry loop ended without a result"
        raise RuntimeError(msg)

    async def _aattempt(
        self, op: Callable[[Any], Awaitable[Any]], *, reads: bool
    ) -> Any:
        engine = self._async_reads if reads else self._async_engine
        for attempt in range(_BUSY_ATTEMPTS):
            try:
                async with engine.begin() as conn:
                    return await op(conn)
            except SQLAlchemyError as exc:
                if not is_busy(exc) or attempt + 1 == _BUSY_ATTEMPTS:
                    if is_busy(exc):
                        raise StoreBusyError("The call log is busy.") from exc
                    raise
                await asyncio.sleep(_BUSY_BACKOFF_S * (attempt + 1))
        msg = "the call log retry loop ended without a result"
        raise RuntimeError(msg)

    def _recover(self, reason: str) -> None:
        self._replace(reason)

    async def _arecover(self, reason: str) -> None:
        await asyncio.to_thread(self._replace, reason)

    def _replace(self, reason: str) -> None:
        """Rename the unreadable file aside and migrate a new log to head.

        One lock covers both steps. A rename that fails because another
        operation still holds the file is logged and raised: nothing here
        remembers the failure, and the next call tries again.
        """
        logger.error("call log database is unreadable (%s); starting a new log", reason)
        with self._lock:
            try:
                quarantine_call_log(self._path)
            except FileNotFoundError:
                # Another recovery renamed it first.
                pass
            except OSError as exc:
                logger.error(
                    "call log file could not be renamed (%s)", type(exc).__name__
                )
                raise
            upgrade_database(self._path, _REVISION)


def _records(raw_rows: list[object]) -> list[CallRecord]:
    found: list[CallRecord] = []
    for raw in raw_rows:
        record = _read_document(raw)
        if record is not None:
            found.append(record)
    return found


def _reason(exc: BaseException) -> str:
    text = str(getattr(exc, "orig", exc)).lower()
    for marker in (
        "file is not a database",
        "malformed",
        "unable to open database file",
        "disk i/o error",
    ):
        if marker in text:
            return marker
    return type(exc).__name__
