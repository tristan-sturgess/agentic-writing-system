"""SQLite adapter for fixtures and evaluation runs.

Rows live in the application database. They are not part of a story and they
are not in a story export. An existing fixture version is not overwritten.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import and_, desc, insert, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.evaluations.models import (
    Check,
    Fixture,
    FixtureDraft,
    PriceEntry,
    ProbeResult,
    Run,
    RunFilters,
    RunStatus,
    Score,
    ToolSummary,
    Usage,
)
from agentic_writing_system.stores.story_store import StoreBusyError
from agentic_writing_system.stores.tables import fixtures, runs
from agentic_writing_system.story_bible.records import StoryDocument


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _busy(exc: OperationalError) -> bool:
    return "database is locked" in str(exc.orig).lower()


def _json(value: object) -> Any:
    if isinstance(value, str):
        loaded = json.loads(value)
        return loaded
    return value


def _document(value: object) -> StoryDocument | None:
    raw = _json(value)
    if raw is None:
        return None
    if not isinstance(raw, dict):
        msg = "a story document column is not an object"
        raise TypeError(msg)
    return StoryDocument.model_validate(raw)


def _dump_document(document: StoryDocument | None) -> dict[str, Any] | None:
    if document is None:
        return None
    return document.model_dump(mode="json")


class SqlEvalStore:
    """Fixtures and runs for one application database."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def put_fixture(
        self, user_id: str, fixture_id: str, draft: FixtureDraft
    ) -> Fixture:
        """Insert a version when the task changed. Return the version stored.

        The latest version is returned unchanged when the draft is that task.
        """

        async def op() -> Fixture:
            latest = await self._latest(user_id, fixture_id)
            if latest is not None and draft.same_task(latest):
                return latest
            version = 1 if latest is None else latest.version + 1
            fixture = Fixture(
                fixture_id=fixture_id,
                version=version,
                user_id=user_id,
                **draft.model_dump(),
            )
            async with self._engine.begin() as conn:
                await conn.execute(insert(fixtures).values(**_fixture_row(fixture)))
            return fixture

        return await self._run(op)

    async def get_fixture(
        self, user_id: str, fixture_id: str, version: int | None = None
    ) -> Fixture | None:
        """One version, or the latest when `version` is omitted."""

        async def op() -> Fixture | None:
            if version is None:
                return await self._latest(user_id, fixture_id)
            async with self._engine.connect() as conn:
                row = (
                    await conn.execute(
                        select(fixtures).where(
                            fixtures.c.user_id == user_id,
                            fixtures.c.fixture_id == fixture_id,
                            fixtures.c.version == version,
                        )
                    )
                ).one_or_none()
            if row is None:
                return None
            return _fixture_from_row(row)

        return await self._run(op)

    async def list_fixtures(self, user_id: str) -> list[Fixture]:
        """Every version the user owns, newest version first within an id."""

        async def op() -> list[Fixture]:
            async with self._engine.connect() as conn:
                rows = (
                    await conn.execute(
                        select(fixtures)
                        .where(fixtures.c.user_id == user_id)
                        .order_by(fixtures.c.fixture_id, desc(fixtures.c.version))
                    )
                ).all()
            return [_fixture_from_row(row) for row in rows]

        return await self._run(op)

    async def start_run(self, run: Run) -> Run:
        """Insert a run at `running`. The caller has already created the story."""

        async def op() -> Run:
            async with self._engine.begin() as conn:
                await conn.execute(insert(runs).values(**_run_row(run)))
            return run

        return await self._run(op)

    async def finish_run(
        self,
        user_id: str,
        eval_id: str,
        *,
        status: RunStatus,
        bible_after: StoryDocument | None,
        workflow_call_ids: list[str],
        usage: Usage | None,
        price_snapshot: list[PriceEntry],
        tool_summary: ToolSummary | None,
        checks: list[Check],
        error: str = "",
    ) -> Run | None:
        """Write the outcome. Returns None when the user does not own the run."""

        async def op() -> Run | None:
            current = await self._get(user_id, eval_id)
            if current is None:
                return None
            finished = _utc_now()
            duration = int((finished - current.started_at).total_seconds() * 1000)
            async with self._engine.begin() as conn:
                await conn.execute(
                    update(runs)
                    .where(runs.c.eval_id == eval_id, runs.c.user_id == user_id)
                    .values(
                        status=status,
                        bible_after=_dump_document(bible_after),
                        workflow_call_ids=workflow_call_ids,
                        usage=None if usage is None else usage.model_dump(mode="json"),
                        price_snapshot=[
                            item.model_dump(mode="json") for item in price_snapshot
                        ],
                        tool_summary=(
                            None
                            if tool_summary is None
                            else tool_summary.model_dump(mode="json")
                        ),
                        checks=[item.model_dump(mode="json") for item in checks],
                        error=error,
                        finished_at=finished,
                        duration_ms=duration,
                    )
                )
            stored = await self._get(user_id, eval_id)
            return stored

        return await self._run(op)

    async def add_probes(
        self, user_id: str, eval_id: str, probes: list[ProbeResult]
    ) -> Run | None:
        """Append probe results. Their call ids join the cited set."""

        async def op() -> Run | None:
            current = await self._get(user_id, eval_id)
            if current is None:
                return None
            merged = [*current.probes, *probes]
            async with self._engine.begin() as conn:
                await conn.execute(
                    update(runs)
                    .where(runs.c.eval_id == eval_id, runs.c.user_id == user_id)
                    .values(probes=[item.model_dump(mode="json") for item in merged])
                )
            return await self._get(user_id, eval_id)

        return await self._run(op)

    async def add_score(self, user_id: str, eval_id: str, score: Score) -> Run | None:
        """Append a score. A judge score's call ids join the cited set."""

        async def op() -> Run | None:
            current = await self._get(user_id, eval_id)
            if current is None:
                return None
            merged = [*current.scores, score]
            async with self._engine.begin() as conn:
                await conn.execute(
                    update(runs)
                    .where(runs.c.eval_id == eval_id, runs.c.user_id == user_id)
                    .values(scores=[item.model_dump(mode="json") for item in merged])
                )
            return await self._get(user_id, eval_id)

        return await self._run(op)

    async def set_judge_error(
        self, user_id: str, eval_id: str, message: str
    ) -> Run | None:
        """Record that a judge call failed. The workflow status stays as it was."""

        async def op() -> Run | None:
            current = await self._get(user_id, eval_id)
            if current is None:
                return None
            async with self._engine.begin() as conn:
                await conn.execute(
                    update(runs)
                    .where(runs.c.eval_id == eval_id, runs.c.user_id == user_id)
                    .values(judge_error=message)
                )
            return await self._get(user_id, eval_id)

        return await self._run(op)

    async def request_stop(self, user_id: str, eval_id: str) -> Run | None:
        """Ask the run to stop after the current turn. No further message is sent."""

        async def op() -> Run | None:
            current = await self._get(user_id, eval_id)
            if current is None:
                return None
            async with self._engine.begin() as conn:
                await conn.execute(
                    update(runs)
                    .where(runs.c.eval_id == eval_id, runs.c.user_id == user_id)
                    .values(stop_requested=1)
                )
            return await self._get(user_id, eval_id)

        return await self._run(op)

    async def get_run(self, user_id: str, eval_id: str) -> Run | None:
        return await self._run(lambda: self._get(user_id, eval_id))

    async def list_runs(
        self, user_id: str, filters: RunFilters | None = None
    ) -> list[Run]:
        """Newest first. A filter that is set matches by equality."""

        async def op() -> list[Run]:
            clause = [runs.c.user_id == user_id]
            if filters is not None:
                if filters.fixture_id is not None:
                    clause.append(runs.c.fixture_id == filters.fixture_id)
                if filters.fixture_version is not None:
                    clause.append(runs.c.fixture_version == filters.fixture_version)
                if filters.workflow_version is not None:
                    clause.append(runs.c.workflow_version == filters.workflow_version)
                if filters.model is not None:
                    clause.append(runs.c.model == filters.model)
            async with self._engine.connect() as conn:
                rows = (
                    await conn.execute(
                        select(runs)
                        .where(and_(*clause))
                        .order_by(desc(runs.c.started_at))
                    )
                ).all()
            return [_run_from_row(row) for row in rows]

        return await self._run(op)

    async def cited_call_ids(self, user_id: str | None) -> frozenset[str]:
        """Model-call ids a run cites. None means every user's runs."""

        async def op() -> frozenset[str]:
            clause = [] if user_id is None else [runs.c.user_id == user_id]
            statement = select(runs.c.workflow_call_ids, runs.c.probes, runs.c.scores)
            if clause:
                statement = statement.where(and_(*clause))
            async with self._engine.connect() as conn:
                rows = (await conn.execute(statement)).all()
            cited: set[str] = set()
            for row in rows:
                cited.update(_str_list(_json(row.workflow_call_ids)))
                for probe in _obj_list(_json(row.probes)):
                    cited.update(_str_list(probe.get("call_ids")))
                for score in _obj_list(_json(row.scores)):
                    cited.update(_str_list(score.get("judge_call_ids")))
            return frozenset(cited)

        return await self._run(op)

    async def _latest(self, user_id: str, fixture_id: str) -> Fixture | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(fixtures)
                    .where(
                        fixtures.c.user_id == user_id,
                        fixtures.c.fixture_id == fixture_id,
                    )
                    .order_by(desc(fixtures.c.version))
                    .limit(1)
                )
            ).one_or_none()
        if row is None:
            return None
        return _fixture_from_row(row)

    async def _get(self, user_id: str, eval_id: str) -> Run | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(runs).where(
                        runs.c.user_id == user_id, runs.c.eval_id == eval_id
                    )
                )
            ).one_or_none()
        if row is None:
            return None
        return _run_from_row(row)

    async def _run[T](self, op: Any) -> T:
        try:
            return cast("T", await op())
        except OperationalError as exc:
            if _busy(exc):
                raise StoreBusyError from exc
            raise


def _str_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _obj_list(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _fixture_row(fixture: Fixture) -> dict[str, Any]:
    return {
        "fixture_id": fixture.fixture_id,
        "version": fixture.version,
        "user_id": fixture.user_id,
        "title": fixture.title,
        "note": fixture.note,
        "workflow": fixture.workflow,
        "judge_targets": list(fixture.judge_targets),
        "starting_document": _dump_document(fixture.starting_document),
        "messages": list(fixture.messages),
        "expectations": [item.model_dump(mode="json") for item in fixture.expectations],
        "probes": [item.model_dump(mode="json") for item in fixture.probes],
    }


def _fixture_from_row(row: Any) -> Fixture:
    return Fixture(
        fixture_id=row.fixture_id,
        version=row.version,
        user_id=row.user_id,
        title=row.title,
        note=row.note,
        workflow=row.workflow,
        judge_targets=_json(row.judge_targets),
        starting_document=_document(row.starting_document),
        messages=_json(row.messages),
        expectations=_json(row.expectations),
        probes=_json(row.probes),
    )


def _run_row(run: Run) -> dict[str, Any]:
    return {
        "eval_id": run.eval_id,
        "user_id": run.user_id,
        "status": run.status,
        "fixture_id": run.fixture_id,
        "fixture_version": run.fixture_version,
        "fixture_messages": list(run.fixture_messages),
        "starting_document": _dump_document(run.starting_document),
        "workflow": run.workflow,
        "workflow_version": run.workflow_version,
        "base_prompt_hash": run.base_prompt_hash,
        "config_id": run.config_id,
        "model": run.model,
        "temperature": run.temperature,
        "max_tokens": run.max_tokens,
        "reasoning_effort": run.reasoning_effort,
        "prefix_hash": run.prefix_hash,
        "story_id": run.story_id,
        "thread_id": run.thread_id,
        "workflow_run_id": run.workflow_run_id,
        "bible_before": run.bible_before.model_dump(mode="json"),
        "bible_after": _dump_document(run.bible_after),
        "workflow_call_ids": list(run.workflow_call_ids),
        "usage": None if run.usage is None else run.usage.model_dump(mode="json"),
        "price_snapshot": [item.model_dump(mode="json") for item in run.price_snapshot],
        "tool_summary": (
            None
            if run.tool_summary is None
            else run.tool_summary.model_dump(mode="json")
        ),
        "checks": [item.model_dump(mode="json") for item in run.checks],
        "probes": [item.model_dump(mode="json") for item in run.probes],
        "scores": [item.model_dump(mode="json") for item in run.scores],
        "instance_id": run.instance_id,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "duration_ms": run.duration_ms,
        "error": run.error,
        "judge_error": run.judge_error,
        "stop_requested": 1 if run.stop_requested else 0,
    }


def _run_from_row(row: Any) -> Run:
    usage_raw = _json(row.usage)
    summary_raw = _json(row.tool_summary)
    bible_after = _document(row.bible_after)
    started = _as_utc(row.started_at)
    if started is None:
        msg = "a run row has no started_at"
        raise RuntimeError(msg)
    return Run(
        eval_id=row.eval_id,
        user_id=row.user_id,
        status=row.status,
        fixture_id=row.fixture_id,
        fixture_version=row.fixture_version,
        fixture_messages=_json(row.fixture_messages),
        starting_document=_document(row.starting_document),
        workflow=row.workflow,
        workflow_version=row.workflow_version,
        base_prompt_hash=row.base_prompt_hash,
        config_id=row.config_id,
        model=row.model,
        temperature=row.temperature,
        max_tokens=row.max_tokens,
        reasoning_effort=row.reasoning_effort,
        prefix_hash=row.prefix_hash,
        story_id=row.story_id,
        thread_id=row.thread_id,
        workflow_run_id=row.workflow_run_id,
        bible_before=_document(row.bible_before) or StoryDocument(),
        bible_after=bible_after,
        workflow_call_ids=_json(row.workflow_call_ids),
        usage=None if usage_raw is None else Usage.model_validate(usage_raw),
        price_snapshot=[
            PriceEntry.model_validate(item)
            for item in _obj_list(_json(row.price_snapshot))
        ],
        tool_summary=None
        if summary_raw is None
        else ToolSummary.model_validate(summary_raw),
        checks=[Check.model_validate(item) for item in _obj_list(_json(row.checks))],
        probes=[
            ProbeResult.model_validate(item) for item in _obj_list(_json(row.probes))
        ],
        scores=[Score.model_validate(item) for item in _obj_list(_json(row.scores))],
        instance_id=row.instance_id,
        started_at=started,
        finished_at=_as_utc(row.finished_at),
        duration_ms=row.duration_ms,
        error=row.error,
        judge_error=row.judge_error,
        stop_requested=bool(row.stop_requested),
    )
