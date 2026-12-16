"""SQLAlchemy engines for the local SQLite files."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast
from urllib.parse import quote

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from agentic_writing_system.settings import Settings

_BEGIN_OPTION = "sqlite_begin"
_DEFAULT_BUSY_TIMEOUT_MS = 5000


def create_sqlite_engine(
    path: Path,
    *,
    pooled: bool = True,
    busy_timeout_ms: int = _DEFAULT_BUSY_TIMEOUT_MS,
) -> AsyncEngine:
    """Open a SQLite file in WAL mode with a busy timeout.

    A transaction on this engine starts with `BEGIN IMMEDIATE`, so a store that
    reads rows and then writes them holds the write lock from its first read. A
    deferred transaction that read first would fail with a busy-snapshot error
    when a second writer got in between. Reads that never write use
    `read_only(engine)` and do not take the write lock.

    `pooled` is false for a file whose connections must not outlive one
    operation. The busy timeout is how long one attempt waits on a lock.
    """
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{path.as_posix()}",
        **({} if pooled else {"poolclass": NullPool}),
    )
    _configure_sqlite(engine.sync_engine, busy_timeout_ms)
    return engine


def create_sync_sqlite_engine(
    path: Path,
    *,
    pooled: bool = True,
    busy_timeout_ms: int = _DEFAULT_BUSY_TIMEOUT_MS,
) -> Engine:
    """Open the same SQLite file for a sync caller.

    The pragmas and the immediate transaction match `create_sqlite_engine`, so
    the sync and async engines can share one file. `pooled` and
    `busy_timeout_ms` mean the same thing as there.
    """
    engine = create_engine(
        f"sqlite:///{path.as_posix()}",
        **({} if pooled else {"poolclass": NullPool}),
    )
    _configure_sqlite(engine, busy_timeout_ms)
    return engine


def _configure_sqlite(engine: Engine, busy_timeout_ms: int) -> None:
    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection: Any, connection_record: object) -> None:
        del connection_record
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
        # The driver must not emit its own BEGIN; _on_begin does.
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _on_begin(conn: Connection) -> None:
        mode = conn.get_execution_options().get(_BEGIN_OPTION, "IMMEDIATE")
        conn.exec_driver_sql(f"BEGIN {mode}")


def create_readonly_sqlite_engine(path: Path) -> AsyncEngine:
    """Open a SQLite file for reading and do not write it.

    The URI is read-only. This engine does not set the WAL pragma, which would
    persist a journal mode on the file.
    """
    database = quote(path.resolve().as_posix(), safe="/:")
    return create_async_engine(
        f"sqlite+aiosqlite:///file:{database}?mode=ro&uri=true",
        poolclass=NullPool,
    )


def create_app_engine(settings: Settings) -> AsyncEngine:
    """Open the application database. See `create_sqlite_engine`."""
    return create_sqlite_engine(settings.app_db_path)


def read_only[E: Engine | AsyncEngine](engine: E) -> E:
    """The same engine, for transactions that only read.

    They start with `BEGIN DEFERRED`, so in WAL mode they read a consistent
    snapshot without waiting for a writer. A sync engine takes the same option
    as an async one.
    """
    return cast("E", engine.execution_options(**{_BEGIN_OPTION: "DEFERRED"}))
