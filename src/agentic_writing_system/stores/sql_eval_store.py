"""SQLite adapter for fixtures, sets, batches, and evaluation runs.

Rows live in the application database. They are not part of a story and they
are not in a story export. An existing fixture version is not overwritten.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import and_, delete, desc, insert, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from agentic_writing_system.evaluations.models import (
    Batch,
    Check,
    Fixture,
    FixtureDraft,
    FixtureSet,
    PriceEntry,
    ProbeResult,
    Run,
    RunFilters,
    RunStatus,
    Score,
    SetMember,
    ToolSummary,
    Usage,
)
from agentic_writing_system.stores.story_store import StoreBusyError
from agentic_writing_system.stores.tables import (
    eval_batches,
    eval_set_members,
    eval_sets,
    fixtures,
    runs,
)
from agentic_writing_system.story_bible.records import StoryDocument


class UnknownFixtureError(Exception):
    """The user has no fixture with this id."""


class MemberAlreadyPresentError(Exception):
    """That fixture is already a member of this set."""


class BatchAlreadyRunningError(Exception):
    """This user already has a batch whose process is still alive."""


@dataclass(frozen=True)
class BatchStep:
    """How far a batch moved, and the next fixture when one should start."""

    batch: Batch
    fixture_id: str | None = None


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

    async def create_set(self, user_id: str, title: str, note: str = "") -> FixtureSet:
        """Insert a named list. It starts with no members."""

        created = FixtureSet(
            set_id=str(uuid4()),
            user_id=user_id,
            title=title,
            note=note,
        )

        async def op() -> FixtureSet:
            async with self._engine.begin() as conn:
                await conn.execute(
                    insert(eval_sets).values(
                        set_id=created.set_id,
                        user_id=created.user_id,
                        title=created.title,
                        note=created.note,
                    )
                )
            return created

        return await self._run(op)

    async def rename_set(
        self, user_id: str, set_id: str, title: str, note: str
    ) -> FixtureSet | None:
        """Replace the title and the note. None when the user does not own it."""

        async def op() -> FixtureSet | None:
            async with self._engine.begin() as conn:
                result = await conn.execute(
                    update(eval_sets)
                    .where(eval_sets.c.set_id == set_id, eval_sets.c.user_id == user_id)
                    .values(title=title, note=note)
                )
            if result.rowcount == 0:
                return None
            return await self._set(user_id, set_id)

        return await self._run(op)

    async def delete_set(self, user_id: str, set_id: str) -> bool:
        """Drop the set and its membership. Fixtures and runs stay."""

        async def op() -> bool:
            async with self._engine.begin() as conn:
                result = await conn.execute(
                    delete(eval_sets).where(
                        eval_sets.c.set_id == set_id, eval_sets.c.user_id == user_id
                    )
                )
            return result.rowcount > 0

        return await self._run(op)

    async def get_set(self, user_id: str, set_id: str) -> FixtureSet | None:
        return await self._run(lambda: self._set(user_id, set_id))

    async def list_sets(self, user_id: str) -> list[FixtureSet]:
        """The user's sets, each with its members in position order."""

        async def op() -> list[FixtureSet]:
            async with self._engine.connect() as conn:
                rows = (
                    await conn.execute(
                        select(eval_sets)
                        .where(eval_sets.c.user_id == user_id)
                        .order_by(eval_sets.c.title, eval_sets.c.set_id)
                    )
                ).all()
            listed: list[FixtureSet] = []
            for row in rows:
                listed.append(await self._set_from_row(row))
            return listed

        return await self._run(op)

    async def add_member(
        self, user_id: str, set_id: str, fixture_id: str
    ) -> FixtureSet | None:
        """Append a fixture the user has. None when the set is not theirs.

        A fixture already in the set is refused. A fixture the user does not
        have is refused. The fixture is not copied.
        """

        async def op() -> FixtureSet | None:
            owned = await self._set(user_id, set_id)
            if owned is None:
                return None
            if await self._latest(user_id, fixture_id) is None:
                raise UnknownFixtureError
            if any(member.fixture_id == fixture_id for member in owned.members):
                raise MemberAlreadyPresentError
            position = len(owned.members)
            async with self._engine.begin() as conn:
                await conn.execute(
                    insert(eval_set_members).values(
                        set_id=set_id, fixture_id=fixture_id, position=position
                    )
                )
            stored = await self._set(user_id, set_id)
            return stored

        return await self._run(op)

    async def remove_member(
        self, user_id: str, set_id: str, fixture_id: str
    ) -> FixtureSet | None:
        """Drop one member and close the position gap. The fixture stays.

        None when the user does not own the set, or the fixture is not in it.
        """

        async def op() -> FixtureSet | None:
            owned = await self._set(user_id, set_id)
            if owned is None:
                return None
            if not any(member.fixture_id == fixture_id for member in owned.members):
                return None
            remaining = [
                member.fixture_id
                for member in owned.members
                if member.fixture_id != fixture_id
            ]
            async with self._engine.begin() as conn:
                await conn.execute(
                    delete(eval_set_members).where(
                        eval_set_members.c.set_id == set_id,
                        eval_set_members.c.fixture_id == fixture_id,
                    )
                )
                for position, member_id in enumerate(remaining):
                    await conn.execute(
                        update(eval_set_members)
                        .where(
                            eval_set_members.c.set_id == set_id,
                            eval_set_members.c.fixture_id == member_id,
                        )
                        .values(position=position)
                    )
            return await self._set(user_id, set_id)

        return await self._run(op)

    async def start_batch(
        self,
        user_id: str,
        *,
        fixture_ids: list[str],
        set_id: str,
        comment: str,
        base_commit: str,
        config_id: str,
        judge_config_ids: list[str],
        probe_config_ids: list[str],
        instance_id: str,
        live_instance_ids: frozenset[str],
        outline_config_id: str = "",
        critique_config_id: str = "",
        rewrite_config_id: str = "",
    ) -> Batch:
        """Insert a running batch. A live running batch for this user is refused."""

        if not fixture_ids:
            msg = "A batch needs at least one fixture."
            raise ValueError(msg)
        started = datetime.now(UTC)
        batch = Batch(
            batch_id=str(uuid4()),
            user_id=user_id,
            set_id=set_id,
            fixture_ids=list(fixture_ids),
            comment=comment,
            base_commit=base_commit,
            config_id=config_id,
            judge_config_ids=list(judge_config_ids),
            probe_config_ids=list(probe_config_ids),
            outline_config_id=outline_config_id,
            critique_config_id=critique_config_id,
            rewrite_config_id=rewrite_config_id,
            status="running",
            next_index=0,
            instance_id=instance_id,
            started_at=started,
        )

        async def op() -> Batch:
            async with self._engine.begin() as conn:
                rows = (
                    await conn.execute(
                        select(eval_batches).where(
                            eval_batches.c.user_id == user_id,
                            eval_batches.c.status == "running",
                        )
                    )
                ).all()
                if any(row.instance_id in live_instance_ids for row in rows):
                    raise BatchAlreadyRunningError
                await conn.execute(insert(eval_batches).values(**_batch_row(batch)))
            return batch

        return await self._run(op)

    async def insert_fixture_version(self, fixture: Fixture) -> bool:
        """Insert this exact version. False when that id and version exist.

        `put_fixture` would assign the next version. Import uses this so a
        copied run still finds the version it names.
        """

        async def op() -> bool:
            async with self._engine.connect() as conn:
                found = await conn.execute(
                    select(fixtures.c.fixture_id).where(
                        fixtures.c.fixture_id == fixture.fixture_id,
                        fixtures.c.version == fixture.version,
                    )
                )
                if found.first() is not None:
                    return False
            async with self._engine.begin() as conn:
                await conn.execute(insert(fixtures).values(**_fixture_row(fixture)))
            return True

        return await self._run(op)

    async def insert_run(self, run: Run) -> bool:
        """Insert this run. False when `eval_id` is already stored."""

        async def op() -> bool:
            async with self._engine.connect() as conn:
                found = await conn.execute(
                    select(runs.c.eval_id).where(runs.c.eval_id == run.eval_id)
                )
                if found.first() is not None:
                    return False
            async with self._engine.begin() as conn:
                await conn.execute(insert(runs).values(**_run_row(run)))
            return True

        return await self._run(op)

    async def list_every_run(self) -> list[Run]:
        """Every run in this database, any user. Import reads this."""

        async def op() -> list[Run]:
            async with self._engine.connect() as conn:
                rows = (
                    await conn.execute(select(runs).order_by(runs.c.started_at))
                ).all()
            return [_run_from_row(row) for row in rows]

        return await self._run(op)

    async def get_batch(self, user_id: str, batch_id: str) -> Batch | None:
        return await self._run(lambda: self._batch(user_id, batch_id))

    async def running_batch(
        self, user_id: str, live_instance_ids: frozenset[str]
    ) -> Batch | None:
        """The user's batch that is running on a live instance, or none.

        A batch left running because its process died is not this batch.
        """

        async def op() -> Batch | None:
            async with self._engine.connect() as conn:
                rows = (
                    await conn.execute(
                        select(eval_batches)
                        .where(
                            eval_batches.c.user_id == user_id,
                            eval_batches.c.status == "running",
                        )
                        .order_by(desc(eval_batches.c.started_at))
                    )
                ).all()
            for row in rows:
                if row.instance_id in live_instance_ids:
                    return _batch_from_row(row)
            return None

        return await self._run(op)

    async def advance_batch(
        self,
        user_id: str,
        batch_id: str,
        *,
        fixture_id: str,
        status: RunStatus,
    ) -> BatchStep | None:
        """Record a fixture that reached a terminal status.

        Success or error moves to the next fixture. Cancelled stops the batch
        and does not move. None when this fixture is not the one in progress.
        """

        async def op() -> BatchStep | None:
            async with self._engine.begin() as conn:
                row = (
                    await conn.execute(
                        select(eval_batches).where(
                            eval_batches.c.batch_id == batch_id,
                            eval_batches.c.user_id == user_id,
                        )
                    )
                ).one_or_none()
                if row is None:
                    return None
                batch = _batch_from_row(row)
                if batch.status != "running":
                    return None
                if batch.next_index >= len(batch.fixture_ids):
                    return None
                if batch.fixture_ids[batch.next_index] != fixture_id:
                    return None
                if status == "cancelled":
                    await conn.execute(
                        update(eval_batches)
                        .where(eval_batches.c.batch_id == batch_id)
                        .values(status="cancelled")
                    )
                    return BatchStep(batch.model_copy(update={"status": "cancelled"}))
                if status not in {"success", "error"}:
                    return None
                nxt = batch.next_index + 1
                if nxt >= len(batch.fixture_ids):
                    await conn.execute(
                        update(eval_batches)
                        .where(eval_batches.c.batch_id == batch_id)
                        .values(status="finished", next_index=nxt)
                    )
                    return BatchStep(
                        batch.model_copy(
                            update={"status": "finished", "next_index": nxt}
                        )
                    )
                await conn.execute(
                    update(eval_batches)
                    .where(eval_batches.c.batch_id == batch_id)
                    .values(next_index=nxt)
                )
                return BatchStep(
                    batch.model_copy(update={"next_index": nxt}),
                    batch.fixture_ids[nxt],
                )

        return await self._run(op)

    async def cancel_batch(self, user_id: str, batch_id: str) -> Batch | None:
        """Stop a running batch without starting another fixture.

        A batch that has already finished or been cancelled is left as it is.
        """

        async def op() -> Batch | None:
            current = await self._batch(user_id, batch_id)
            if current is None:
                return None
            if current.status != "running":
                return current
            async with self._engine.begin() as conn:
                await conn.execute(
                    update(eval_batches)
                    .where(
                        eval_batches.c.batch_id == batch_id,
                        eval_batches.c.user_id == user_id,
                        eval_batches.c.status == "running",
                    )
                    .values(status="cancelled")
                )
            return await self._batch(user_id, batch_id)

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

    async def _set(self, user_id: str, set_id: str) -> FixtureSet | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(eval_sets).where(
                        eval_sets.c.user_id == user_id, eval_sets.c.set_id == set_id
                    )
                )
            ).one_or_none()
        if row is None:
            return None
        return await self._set_from_row(row)

    async def _set_from_row(self, row: Any) -> FixtureSet:
        async with self._engine.connect() as conn:
            members = (
                await conn.execute(
                    select(eval_set_members)
                    .where(eval_set_members.c.set_id == row.set_id)
                    .order_by(eval_set_members.c.position)
                )
            ).all()
        return FixtureSet(
            set_id=row.set_id,
            user_id=row.user_id,
            title=row.title,
            note=row.note,
            members=[
                SetMember(fixture_id=member.fixture_id, position=member.position)
                for member in members
            ],
        )

    async def _batch(self, user_id: str, batch_id: str) -> Batch | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(eval_batches).where(
                        eval_batches.c.user_id == user_id,
                        eval_batches.c.batch_id == batch_id,
                    )
                )
            ).one_or_none()
        if row is None:
            return None
        return _batch_from_row(row)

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
        "comment": run.comment,
        "base_commit": run.base_commit,
        "batch_id": run.batch_id,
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
        comment=row.comment,
        base_commit=row.base_commit,
        batch_id=row.batch_id,
    )


def _batch_row(batch: Batch) -> dict[str, Any]:
    return {
        "batch_id": batch.batch_id,
        "user_id": batch.user_id,
        "set_id": batch.set_id,
        "fixture_ids": list(batch.fixture_ids),
        "comment": batch.comment,
        "base_commit": batch.base_commit,
        "config_id": batch.config_id,
        "judge_config_ids": list(batch.judge_config_ids),
        "probe_config_ids": list(batch.probe_config_ids),
        "outline_config_id": batch.outline_config_id,
        "critique_config_id": batch.critique_config_id,
        "rewrite_config_id": batch.rewrite_config_id,
        "status": batch.status,
        "next_index": batch.next_index,
        "instance_id": batch.instance_id,
        "started_at": batch.started_at,
    }


def _batch_from_row(row: Any) -> Batch:
    started = _as_utc(row.started_at)
    if started is None:
        msg = "a batch row has no started_at"
        raise RuntimeError(msg)
    return Batch(
        batch_id=row.batch_id,
        user_id=row.user_id,
        set_id=row.set_id,
        fixture_ids=_str_list(_json(row.fixture_ids)),
        comment=row.comment,
        base_commit=row.base_commit,
        config_id=row.config_id,
        judge_config_ids=_str_list(_json(row.judge_config_ids)),
        probe_config_ids=_str_list(_json(row.probe_config_ids)),
        outline_config_id=row.outline_config_id,
        critique_config_id=row.critique_config_id,
        rewrite_config_id=row.rewrite_config_id,
        status=row.status,
        next_index=row.next_index,
        instance_id=row.instance_id,
        started_at=started,
    )
