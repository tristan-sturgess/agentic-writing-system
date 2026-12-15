"""How one tool call becomes a commit, a refusal, or a conflict.

The write path loads a snapshot, stamps the revisions that snapshot holds, and
commits. A conflict reloads and may run that commit again, up to
``WRITE_ATTEMPTS`` in total. A refusal is returned as it is.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolRuntime
from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.agents.story_tools.markup import (
    MarkupRefusal,
    markup_refusal,
)
from agentic_writing_system.agents.story_tools.units import (
    UnitPlan,
    UnitToolRefusal,
    written_list_fields,
)
from agentic_writing_system.api.schemas import ConflictRowView, conflict_response
from agentic_writing_system.stores.story_store import (
    CommitSource,
    Conflict,
    StoredStory,
    StoryStore,
)
from agentic_writing_system.story_bible.commit import Committed, commit_stored
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.story_bible.reapply import may_reapply
from agentic_writing_system.story_bible.records import StoryDocument
from agentic_writing_system.story_bible.rules import Problem, Refusal
from agentic_writing_system.story_bible.writes import Write

# The first try and two retries. The same bound as a model call. Past that,
# something is writing the record on every attempt, and the model should read
# it before writing again.
WRITE_ATTEMPTS = 3

# One lock per story. create_unit, move_unit, and delete_unit acquire it
# before they load, and hold it until the call returns. asyncio.gather starts
# the calls in the order the message listed them, so the first holds the lock
# through its commit and the next reads the list that commit wrote. The order
# of a list is then the order of those calls. Other tools do not take it.
# A lock stays for the process. It is not bound to one event loop.
_placement_locks: dict[tuple[str, str], asyncio.Lock] = {}


def _placement_lock(user_id: str, story_id: str) -> asyncio.Lock:
    key = (user_id, story_id)
    lock = _placement_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _placement_locks[key] = lock
    return lock


_FORBID = ConfigDict(extra="forbid")

_SKIP_ID = frozenset({"runtime", "id"})


def story_of(runtime: ToolRuntime[AgentContext, object]) -> tuple[str, str]:
    """The story and its owner from the agent context.

    A missing context, or a context with no story, is a programming error. The
    model has no argument that could supply either. The owner is the context's
    ``owner_id`` when one is set, and the logging user otherwise.
    """
    context = runtime.context
    if not isinstance(context, AgentContext):
        msg = "agent context is missing"
        raise RuntimeError(msg)
    if context.story_id == "":
        msg = "story_id is required"
        raise RuntimeError(msg)
    owner = context.owner_id or context.user_id
    return owner, context.story_id


def error_result(
    runtime: ToolRuntime[AgentContext, object], body: BaseModel
) -> ToolMessage:
    """A tool message the model reads as a failure. Nothing was stored."""
    return ToolMessage(
        content=body.model_dump_json(),
        status="error",
        tool_call_id=runtime.tool_call_id or "",
    )


def _source(runtime: ToolRuntime[AgentContext, object]) -> CommitSource:
    info = runtime.execution_info
    return CommitSource(
        source="tool",
        thread_id=info.thread_id if info is not None else None,
        run_id=info.run_id if info is not None else None,
        tool_call_id=runtime.tool_call_id,
    )


def set_fields[ModelT: BaseModel](payload: BaseModel, model: type[ModelT]) -> ModelT:
    """The patch fields the model actually sent.

    A field left out of the call is not in ``model_fields_set``, so the patch
    does not carry it and the stored value stays. An explicit value, including
    null where the field allows it, is in the set.
    """
    data = {
        name: getattr(payload, name)
        for name in payload.model_fields_set
        if name not in _SKIP_ID
    }
    return model.model_validate(data)


def stamp(stored: StoredStory, write: Write) -> Write:
    """Guard the write with the revisions of the snapshot this call loaded.

    An id that is not in the snapshot keeps an empty revision, and the commit
    then refuses it with the ids that do exist. A create has no revision.
    """
    if write.op == "create":
        return write
    if write.op == "set_story":
        return write.model_copy(update={"revision": stored.story.revision})
    revision = next(
        (row.revision for row in stored.records if row.record_id == write.id),
        None,
    )
    if revision is None:
        return write
    return write.model_copy(update={"revision": revision})


class _ConflictReport(BaseModel):
    """A conflict the model can read, plus the current rows.

    ``rows`` is the story endpoint's ``409`` body. ``message`` says what
    happened and what to do next. The endpoint itself is unchanged.
    """

    model_config = _FORBID

    message: str = Field(description="What happened, and what to do next.")
    rows: list[ConflictRowView] = Field(
        description="The rows that are in the way, each with its current fields."
    )


def _report(conflict: Conflict, message: str) -> _ConflictReport:
    return _ConflictReport(message=message, rows=conflict_response(conflict).rows)


def _changed_message(conflict: Conflict) -> str:
    names = [
        row.record_id if row.record_id is not None else "the story"
        for row in conflict.rows
    ]
    if len(names) == 1:
        return (
            f"This write was not applied. {names[0]} changed since this write "
            f"read it. The current record is below. Read the record before "
            f"writing again. Nothing was written."
        )
    listed = ", ".join(names)
    return (
        f"This write was not applied. {listed} changed since this write read "
        f"them. The current records are below. Read the records before "
        f"writing again. Nothing was written."
    )


def _exhausted_message() -> str:
    return (
        f"This write conflicted on {WRITE_ATTEMPTS} attempts and was not "
        f"applied. Something is writing the same record repeatedly. Read the "
        f"record before writing again. Nothing was written."
    )


async def commit_once(
    store: StoryStore,
    runtime: ToolRuntime[AgentContext, object],
    write: Write,
    *,
    stored: StoredStory | None = None,
) -> tuple[StoredStory, Committed | Refusal | Conflict]:
    """One snapshot, one commit, guarded by the revisions that snapshot holds.

    The caller passes ``stored`` when it has already loaded the snapshot this
    attempt should use. Otherwise this loads one. The plan and the save both
    use that snapshot, so a create mints against it.
    """
    user_id, story_id = story_of(runtime)
    if stored is None:
        stored = await store.load(user_id, story_id)
    outcome = await commit_stored(
        store, user_id, story_id, [stamp(stored, write)], _source(runtime), stored
    )
    return stored, outcome


def with_unit_notes(document: StoryDocument, refusal: Refusal) -> Refusal:
    """Add the note for each Narrative Unit that still names the record.

    The note is part of the refusal message. The problem list is otherwise the
    commit's. No tool can edit the unit.
    """
    titles = {unit.id: unit.title for unit in document.units}
    notes: list[str] = []
    problems: list[Problem] = []
    for problem in refusal.problems:
        extra: list[str] = []
        if problem.code == "delete_still_named":
            for ref in problem.referring:
                title = titles.get(ref)
                if title is None:
                    continue
                extra.append(
                    f"{ref} ({title}) depicts this record. No tool changes a "
                    "Narrative Unit. Tell the writer which unit depicts the "
                    "record, and do not retry the delete."
                )
        if extra:
            notes.extend(extra)
            problems.append(
                problem.model_copy(
                    update={"message": f"{problem.message} {' '.join(extra)}"}
                )
            )
        else:
            problems.append(problem)
    if not notes:
        return refusal
    return refusal.model_copy(
        update={"message": f"{refusal.message} {' '.join(notes)}", "problems": problems}
    )


async def finish_write(
    store: StoryStore, payload: BaseModel, write: Write
) -> str | ToolMessage:
    """Check markup, commit, and turn the outcome into the tool result.

    Markup is refused before the load. A refusal is an error result and is
    not tried again. A conflict reloads. When the record an update or a delete
    is about has fields other than the ones the first snapshot held, the error
    carries the current record and nothing is written. Otherwise the same write runs
    again against the reloaded snapshot. The comparison stays against that
    first snapshot, so a record that changes between later attempts is still
    caught. After ``WRITE_ATTEMPTS`` conflicts the error says to read the
    record before writing again. The revert tool does not use this loop.
    """
    runtime = getattr(payload, "runtime", None)
    if not isinstance(runtime, ToolRuntime):
        msg = "tool runtime is missing"
        raise RuntimeError(msg)
    leaked: MarkupRefusal | None = markup_refusal(payload)
    if leaked is not None:
        return error_result(runtime, leaked)

    user_id, story_id = story_of(runtime)
    first: StoredStory | None = None
    last_conflict: Conflict | None = None
    for attempt in range(WRITE_ATTEMPTS):
        if attempt == 0:
            stored, outcome = await commit_once(store, runtime, write)
            first = stored
        else:
            assert first is not None
            reloaded = await store.load(user_id, story_id)
            blocked = may_reapply([write], first, reloaded)
            if blocked is not None:
                return error_result(
                    runtime, _report(blocked, _changed_message(blocked))
                )
            _stored, outcome = await commit_once(store, runtime, write, stored=reloaded)
        if isinstance(outcome, Refusal):
            # The story did not change. Read it again so the note names units
            # that are there now, including one saved while this call was in flight.
            current = await store.load(user_id, story_id)
            noted = with_unit_notes(document_from_stored(current), outcome)
            return error_result(runtime, noted)
        if isinstance(outcome, Conflict):
            last_conflict = outcome
            continue
        return outcome.model_dump_json()
    assert last_conflict is not None
    return error_result(runtime, _report(last_conflict, _exhausted_message()))


async def commit_writes(
    store: StoryStore,
    runtime: ToolRuntime[AgentContext, object],
    writes: list[Write],
    *,
    stored: StoredStory,
) -> Committed | Refusal | Conflict:
    """One commit of every write, guarded by the revisions ``stored`` holds."""
    user_id, story_id = story_of(runtime)
    stamped = [stamp(stored, write) for write in writes]
    return await commit_stored(
        store, user_id, story_id, stamped, _source(runtime), stored
    )


async def finish_planned(
    store: StoryStore, payload: BaseModel, plan: Callable[[StoryDocument], UnitPlan]
) -> str | ToolMessage:
    """Check markup, plan the writes from a snapshot, and commit them as one.

    A unit create, move, or delete plans its writes from the snapshot, because
    the list it edits has to be the list that snapshot holds. On one story
    these calls hold a lock from before the load until they return, and a
    batch acquires it in message order, so each call plans against the list
    the earlier call wrote. A refusal from the plan, including a unit that has
    prose, still has units inside it, or an index past the end of the list, is
    returned and is not tried again. A conflict reloads. When a record the
    writes update or delete changed in a field other than the list being
    edited, the error carries the current record and nothing is written.
    Otherwise the plan runs again against the reloaded snapshot, so a unit the
    writer inserted into that list is kept and this unit is placed into the
    list as it is now. After ``WRITE_ATTEMPTS`` conflicts the error says to
    read the record before writing again.
    """
    runtime = getattr(payload, "runtime", None)
    if not isinstance(runtime, ToolRuntime):
        msg = "tool runtime is missing"
        raise RuntimeError(msg)
    leaked: MarkupRefusal | None = markup_refusal(payload)
    if leaked is not None:
        return error_result(runtime, leaked)

    user_id, story_id = story_of(runtime)
    async with _placement_lock(user_id, story_id):
        return await _finish_planned_holding(store, runtime, plan, user_id, story_id)


async def _finish_planned_holding(
    store: StoryStore,
    runtime: ToolRuntime[AgentContext, object],
    plan: Callable[[StoryDocument], UnitPlan],
    user_id: str,
    story_id: str,
) -> str | ToolMessage:
    """Plan and commit while this story's placement lock is held."""
    first: StoredStory | None = None
    first_writes: list[Write] | None = None
    ignored: dict[str | None, frozenset[str]] = {}
    last_conflict: Conflict | None = None
    for attempt in range(WRITE_ATTEMPTS):
        stored = await store.load(user_id, story_id)
        if attempt > 0:
            assert first is not None and first_writes is not None
            blocked = may_reapply(first_writes, first, stored, ignore_fields=ignored)
            if blocked is not None:
                return error_result(
                    runtime, _report(blocked, _changed_message(blocked))
                )
        planned = plan(document_from_stored(stored))
        if isinstance(planned, Refusal):
            noted = with_unit_notes(document_from_stored(stored), planned)
            return error_result(runtime, noted)
        if isinstance(planned, UnitToolRefusal):
            return error_result(runtime, planned)
        if attempt == 0:
            first = stored
            first_writes = planned
            ignored = written_list_fields(planned)
        outcome = await commit_writes(store, runtime, planned, stored=stored)
        if isinstance(outcome, Refusal):
            current = await store.load(user_id, story_id)
            noted = with_unit_notes(document_from_stored(current), outcome)
            return error_result(runtime, noted)
        if isinstance(outcome, Conflict):
            last_conflict = outcome
            continue
        return outcome.model_dump_json()
    assert last_conflict is not None
    return error_result(runtime, _report(last_conflict, _exhausted_message()))
