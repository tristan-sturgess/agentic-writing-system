"""Copy finished evaluation runs from one data directory into another.

Stories, sets, and batches stay behind. A fixture version is inserted only
when the destination does not already have that id and version, and it keeps
the version the run names. Cited model calls and their tool calls keep their
ids. The destination user is the local user.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from agentic_writing_system.call_log.records import (
    CallLogFilters,
    CallRecord,
    ModelCallRecord,
    ToolCallRecord,
)
from agentic_writing_system.evaluations.models import Run
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.engine import create_app_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.stores.users import LOCAL_USER_ID, SqlUserStore

_FINISHED = frozenset({"success", "error", "cancelled"})


@dataclass(frozen=True)
class ImportCounts:
    """How many finished runs were new, and how many were already stored."""

    copied: int
    already: int


def format_import(counts: ImportCounts) -> str:
    """The line the import command prints."""
    return f"Copied {counts.copied} runs. {counts.already} already there."


async def import_runs(source: Settings, destination: Settings) -> ImportCounts:
    """Copy finished runs from `source` into `destination`.

    A running run is skipped. An eval id already in the destination is not
    copied again. The second call copies nothing new.
    """
    await asyncio.to_thread(run_migrations, source)
    await asyncio.to_thread(run_migrations, destination)
    source_engine = create_app_engine(source)
    dest_engine = create_app_engine(destination)
    source_log = SqlCallLogStore(source.call_log_db_path)
    dest_log = SqlCallLogStore(destination.call_log_db_path)
    try:
        await SqlUserStore(dest_engine).ensure_user(LOCAL_USER_ID)
        source_store = SqlEvalStore(source_engine)
        dest_store = SqlEvalStore(dest_engine)
        copied = 0
        already = 0
        for run in await source_store.list_every_run():
            if run.status not in _FINISHED:
                continue
            stored = run.model_copy(update={"user_id": LOCAL_USER_ID})
            if not await dest_store.insert_run(stored):
                already += 1
                continue
            copied += 1
            fixture = await source_store.get_fixture(
                run.user_id, run.fixture_id, run.fixture_version
            )
            if fixture is not None:
                await dest_store.insert_fixture_version(
                    fixture.model_copy(update={"user_id": LOCAL_USER_ID})
                )
            await _copy_calls(source_log, dest_log, run)
        return ImportCounts(copied=copied, already=already)
    finally:
        await source_log.aclose()
        await dest_log.aclose()
        await source_engine.dispose()
        await dest_engine.dispose()


def _cited(run: Run) -> list[str]:
    ids = list(run.workflow_call_ids)
    for probe in run.probes:
        ids.extend(probe.call_ids)
    for score in run.scores:
        ids.extend(score.judge_call_ids)
    return list(dict.fromkeys(ids))


async def _copy_calls(
    source: SqlCallLogStore, destination: SqlCallLogStore, run: Run
) -> None:
    for call_id in _cited(run):
        record = await source.aget(run.user_id, call_id)
        if isinstance(record, ModelCallRecord):
            await _add_if_absent(destination, record)
        children = await source.alist(
            run.user_id, CallLogFilters(parent_call_id=call_id)
        )
        for child in children:
            if isinstance(child, ToolCallRecord):
                await _add_if_absent(destination, child)


async def _add_if_absent(destination: SqlCallLogStore, record: CallRecord) -> None:
    copied = record.model_copy(update={"user_id": LOCAL_USER_ID})
    if await destination.aget(LOCAL_USER_ID, copied.call_id) is not None:
        return
    await destination.aadd(copied)
