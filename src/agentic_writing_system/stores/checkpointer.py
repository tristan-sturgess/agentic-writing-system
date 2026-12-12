"""The async SQLite checkpointer for conversation threads.

The library owns the tables in ``checkpoints.sqlite``. There is no Alembic
line for them. This helper opens the saver, runs its setup, and closes the
connection.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver


@asynccontextmanager
async def open_checkpointer(path: Path) -> AsyncIterator[AsyncSqliteSaver]:
    """Open the async saver on ``path`` and close it when the block ends.

    ``from_conn_string`` is the library's async context manager: it connects
    and it closes. ``setup`` creates the library's tables when the file is new
    and leaves an existing file's threads in place.
    """
    async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
        await saver.setup()
        yield saver
