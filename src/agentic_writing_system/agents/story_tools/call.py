"""How one tool call becomes a commit, a refusal, or a conflict.

The write path loads a snapshot, stamps the revisions that snapshot holds, and
commits once. A later retry loop can wrap ``commit_once``. It is not built here:
the first conflict is the result the model sees.
"""

from __future__ import annotations

from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolRuntime
from pydantic import BaseModel

from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.agents.story_tools.markup import (
    MarkupRefusal,
    markup_refusal,
)
from agentic_writing_system.api.schemas import conflict_response
from agentic_writing_system.stores.story_store import (
    CommitSource,
    Conflict,
    StoredStory,
    StoryStore,
)
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.story_bible.records import StoryDocument
from agentic_writing_system.story_bible.rules import Problem, Refusal
from agentic_writing_system.story_bible.writes import Write

_SKIP_ID = frozenset({"runtime", "id"})


def story_of(runtime: ToolRuntime[AgentContext, object]) -> tuple[str, str]:
    """The story and the user from the agent context.

    A missing context, or a context with no story, is a programming error. The
    model has no argument that could supply either.
    """
    context = runtime.context
    if not isinstance(context, AgentContext):
        msg = "agent context is missing"
        raise RuntimeError(msg)
    if context.story_id == "":
        msg = "story_id is required"
        raise RuntimeError(msg)
    return context.user_id, context.story_id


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


async def commit_once(
    store: StoryStore,
    runtime: ToolRuntime[AgentContext, object],
    write: Write,
) -> tuple[StoredStory, Committed | Refusal | Conflict]:
    """One load, one commit, guarded by the revisions just loaded.

    This is the attempt a retry loop would repeat. The loop is not here.
    """
    user_id, story_id = story_of(runtime)
    stored = await store.load(user_id, story_id)
    outcome = await commit(
        store, user_id, story_id, [stamp(stored, write)], _source(runtime)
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
    """Check markup, commit once, and turn the outcome into the tool result.

    Markup is refused before the load. A refusal or a conflict is an error
    result. A commit that changes nothing is an ordinary result with a null
    ``commit_id``.
    """
    runtime = getattr(payload, "runtime", None)
    if not isinstance(runtime, ToolRuntime):
        msg = "tool runtime is missing"
        raise RuntimeError(msg)
    leaked: MarkupRefusal | None = markup_refusal(payload)
    if leaked is not None:
        return error_result(runtime, leaked)
    _stored, outcome = await commit_once(store, runtime, write)
    if isinstance(outcome, Refusal):
        user_id, story_id = story_of(runtime)
        # The story did not change. Read it again so the note names units that
        # are there now, including one saved while this call was in flight.
        current = await store.load(user_id, story_id)
        outcome = with_unit_notes(document_from_stored(current), outcome)
        return error_result(runtime, outcome)
    if isinstance(outcome, Conflict):
        return error_result(runtime, conflict_response(outcome))
    return outcome.model_dump_json()
