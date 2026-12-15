"""The story tools, one per kind and action.

A read calls the same function as the matching story endpoint. A write builds
one write and runs the same commit the story endpoint runs. The model never
supplies the story, the user, or a revision.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, cast

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langchain_core.tools.structured import StructuredTool
from pydantic import BaseModel, ConfigDict, PrivateAttr

from agentic_writing_system.agents.story_tools.arguments import (
    CreateArcArgs,
    CreateAssertionArgs,
    CreateEntityArgs,
    CreateEventArgs,
    CreatePropertyArgs,
    CreateUnitArgs,
    DeleteRecordArgs,
    DeleteUnitArgs,
    MoveUnitArgs,
    ReadCommitArgs,
    ReadEventTimesArgs,
    ReadFramingArgs,
    ReadHistoryArgs,
    ReadInForceArgs,
    ReadNamedByArgs,
    ReadRecordArgs,
    ReadRecordsArgs,
    ReadStatementTimesArgs,
    RevertCommitsArgs,
    SetFramingArgs,
    UpdateArcArgs,
    UpdateAssertionArgs,
    UpdateEntityArgs,
    UpdateEventArgs,
    UpdatePropertyArgs,
    UpdateUnitArgs,
    lean_json_schema,
)
from agentic_writing_system.agents.story_tools.call import (
    error_result,
    finish_planned,
    finish_write,
    set_fields,
    story_of,
    with_unit_notes,
)
from agentic_writing_system.agents.story_tools.history import history_summary
from agentic_writing_system.agents.story_tools.markup import markup_refusal
from agentic_writing_system.agents.story_tools.units import (
    plan_create,
    plan_delete,
    plan_move,
)
from agentic_writing_system.api.errors import ErrorDetail
from agentic_writing_system.api.schemas import commit_view, conflict_response
from agentic_writing_system.stores.story_store import Conflict, StoryStore
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.story_bible.in_force import in_force
from agentic_writing_system.story_bible.reads import (
    framing_of,
    named_by,
    read_record,
    records_of_kind,
)
from agentic_writing_system.story_bible.records import (
    ArcFields,
    ArcPatch,
    AssertionFields,
    AssertionPatch,
    EntityFields,
    EntityPatch,
    EventFields,
    EventPatch,
    EventPoint,
    NarrativeUnitPatch,
    PropertyFields,
    PropertyPatch,
    StoryPatch,
    TimestampPoint,
)
from agentic_writing_system.story_bible.revert import revert
from agentic_writing_system.story_bible.rules import Problem, Refusal
from agentic_writing_system.story_bible.story_time import event_times, statement_times
from agentic_writing_system.story_bible.writes import (
    CreateArc,
    CreateAssertion,
    CreateEntity,
    CreateEvent,
    CreateProperty,
    DeleteWrite,
    SetStoryWrite,
    UpdateArc,
    UpdateAssertion,
    UpdateEntity,
    UpdateEvent,
    UpdateProperty,
    UpdateUnit,
)

_Result = str | ToolMessage

_RETURNS = " Returns the commit result."


def _lean_call_model(base: type[BaseModel]) -> type[BaseModel]:
    """A subset model whose JSON schema is the lean one.

    LangChain builds that subset itself and does not keep the args model's
    ``model_json_schema``, so the post-processing has to wrap the subset.
    """

    def _schema(cls: type[BaseModel], *args: Any, **kwargs: Any) -> dict[str, Any]:
        del cls
        return cast(
            "dict[str, Any]",
            lean_json_schema(base.model_json_schema(*args, **kwargs)),
        )

    leaned = type(base.__name__, (base,), {"model_json_schema": classmethod(_schema)})
    return cast("type[BaseModel]", leaned)


class _StoryTool(StructuredTool):
    """Validates the model's arguments and passes that model to the coroutine.

    The tool node injects ``runtime`` before this runs. Keeping the validated
    model, instead of the loose values, is what tells an omitted field from one
    the model set. The model-facing schema is the args schema with ``runtime``
    removed and the null branches stripped.
    """

    _lean_call_schema: type[BaseModel] | dict[str, Any] | None = PrivateAttr(
        default=None
    )

    @property
    def tool_call_schema(self) -> type[BaseModel] | dict[str, Any]:
        cached = self._lean_call_schema
        if cached is not None:
            return cached
        base = super().tool_call_schema
        if isinstance(base, dict):
            leaned: type[BaseModel] | dict[str, Any] = lean_json_schema(base)
        elif isinstance(base, type) and issubclass(base, BaseModel):
            leaned = _lean_call_model(base)
        else:
            msg = "story tool schema is not a model"
            raise TypeError(msg)
        self._lean_call_schema = leaned
        return leaned

    def __setattr__(self, name: str, value: Any) -> None:
        super().__setattr__(name, value)
        if (
            name in {"name", "description", "args_schema"}
            and self.__pydantic_private__ is not None
        ):
            self._lean_call_schema = None

    def __getstate__(self) -> dict[Any, Any]:
        # The leaned schema is a class built at runtime, so it cannot be pickled.
        state = super().__getstate__()
        private = state.get("__pydantic_private__")
        if isinstance(private, dict) and private.get("_lean_call_schema") is not None:
            state = dict(state)
            state["__pydantic_private__"] = {**private, "_lean_call_schema": None}
        return state

    def _parse_input(
        self, tool_input: str | dict[str, Any], tool_call_id: str | None
    ) -> dict[str, Any]:
        del tool_call_id
        if not isinstance(tool_input, dict):
            msg = "story tools take named arguments"
            raise ValueError(msg)
        schema = self.args_schema
        if not isinstance(schema, type) or not issubclass(schema, BaseModel):
            msg = "story tool args_schema must be a model"
            raise TypeError(msg)
        return {"payload": schema.model_validate(tool_input)}


def _bind(
    name: str,
    description: str,
    schema: type[BaseModel],
    fn: Callable[..., Awaitable[_Result]],
) -> BaseTool:
    return _StoryTool(
        name=name,
        description=description,
        args_schema=schema,
        coroutine=fn,
    )


def _missing(runtime_payload: BaseModel) -> ToolMessage:
    runtime = getattr(runtime_payload, "runtime", None)
    if runtime is None:
        msg = "tool runtime is missing"
        raise RuntimeError(msg)
    return error_result(runtime, ErrorDetail(detail="Record not found"))


class _QueryProblem(BaseModel):
    """One in-force query error, in the order the story endpoint writes it."""

    model_config = ConfigDict(extra="forbid")

    loc: list[str]
    msg: str
    type: str


class _QueryErrors(BaseModel):
    """The `400` body for an in-force query that names something not in the story."""

    model_config = ConfigDict(extra="forbid")

    detail: list[_QueryProblem]


def _query_error(loc: str, message: str) -> _QueryErrors:
    return _QueryErrors(
        detail=[_QueryProblem(loc=["query", loc], msg=message, type="value_error")]
    )


def _unknown_commit(commit_id: str) -> Refusal:
    message = f"No commit {commit_id} in this story."
    return Refusal(
        message=message,
        problems=[Problem(code="unknown_commit", message=message, ids=[commit_id])],
    )


def story_tools(story_store: StoryStore) -> list[BaseTool]:
    """Every story tool, bound to ``story_store``.

    The story and the user come from the agent context on each call.
    """

    async def read_framing(payload: ReadFramingArgs) -> _Result:
        user_id, story_id = story_of(payload.runtime)
        stored = await story_store.load(user_id, story_id)
        body = framing_of(document_from_stored(stored), stored.story.revision)
        return body.model_dump_json()

    async def read_records(payload: ReadRecordsArgs) -> _Result:
        user_id, story_id = story_of(payload.runtime)
        stored = await story_store.load(user_id, story_id)
        return records_of_kind(
            document_from_stored(stored), payload.kind
        ).model_dump_json()

    async def read_record_tool(payload: ReadRecordArgs) -> _Result:
        user_id, story_id = story_of(payload.runtime)
        stored = await story_store.load(user_id, story_id)
        row = next(
            (item for item in stored.records if item.record_id == payload.id), None
        )
        if row is None:
            return _missing(payload)
        found = read_record(document_from_stored(stored), payload.id, row.revision)
        if found is None:
            return _missing(payload)
        return found.model_dump_json()

    async def read_named_by(payload: ReadNamedByArgs) -> _Result:
        user_id, story_id = story_of(payload.runtime)
        stored = await story_store.load(user_id, story_id)
        found = named_by(document_from_stored(stored), payload.id)
        if found is None:
            return _missing(payload)
        return found.model_dump_json()

    async def read_event_times(payload: ReadEventTimesArgs) -> _Result:
        user_id, story_id = story_of(payload.runtime)
        stored = await story_store.load(user_id, story_id)
        return event_times(document_from_stored(stored)).model_dump_json()

    async def read_statement_times(payload: ReadStatementTimesArgs) -> _Result:
        user_id, story_id = story_of(payload.runtime)
        stored = await story_store.load(user_id, story_id)
        return statement_times(document_from_stored(stored)).model_dump_json()

    async def read_in_force(payload: ReadInForceArgs) -> _Result:
        if payload.timestamp is not None:
            point: TimestampPoint | EventPoint = TimestampPoint(
                timestamp=payload.timestamp
            )
        else:
            # The schema requires an edge whenever there is no timestamp.
            if payload.event_id is None or payload.edge is None:
                msg = "in-force arguments passed the schema without a query point"
                raise RuntimeError(msg)
            point = EventPoint(event_id=payload.event_id, edge=payload.edge)
        user_id, story_id = story_of(payload.runtime)
        stored = await story_store.load(user_id, story_id)
        document = document_from_stored(stored)
        if isinstance(point, EventPoint) and not any(
            event.id == point.event_id for event in document.events
        ):
            return error_result(
                payload.runtime,
                _query_error("event_id", f"No Event with id {point.event_id}."),
            )
        if payload.about:
            known = {entity.id for entity in document.entities} | {
                event.id for event in document.events
            }
            for value in payload.about:
                if value not in known:
                    return error_result(
                        payload.runtime,
                        _query_error("about", f"No Entity or Event with id {value}."),
                    )
        return in_force(document, point, payload.about).model_dump_json()

    async def read_history(payload: ReadHistoryArgs) -> _Result:
        user_id, story_id = story_of(payload.runtime)
        commits = await story_store.history(user_id, story_id)
        info = payload.runtime.execution_info
        thread_id = info.thread_id if info is not None else None
        return history_summary(
            commits,
            limit=payload.limit,
            record_id=payload.record_id,
            thread_id=thread_id,
        ).model_dump_json()

    async def read_commit(payload: ReadCommitArgs) -> _Result:
        user_id, story_id = story_of(payload.runtime)
        commits = await story_store.history(user_id, story_id)
        found = next(
            (item for item in commits if item.commit_id == payload.commit_id), None
        )
        if found is None:
            return error_result(payload.runtime, _unknown_commit(payload.commit_id))
        return commit_view(found).model_dump_json()

    async def set_framing(payload: SetFramingArgs) -> _Result:
        write = SetStoryWrite(fields=set_fields(payload, StoryPatch))
        return await finish_write(story_store, payload, write)

    async def create_entity(payload: CreateEntityArgs) -> _Result:
        write = CreateEntity(
            fields=EntityFields(name=payload.name, notes=payload.notes)
        )
        return await finish_write(story_store, payload, write)

    async def create_property(payload: CreatePropertyArgs) -> _Result:
        write = CreateProperty(
            fields=PropertyFields(
                entity_id=payload.entity_id,
                statement=payload.statement,
                when=list(payload.when),
                caused_by=payload.caused_by,
            )
        )
        return await finish_write(story_store, payload, write)

    async def create_assertion(payload: CreateAssertionArgs) -> _Result:
        write = CreateAssertion(
            fields=AssertionFields(
                entity_ids=list(payload.entity_ids),
                event_ids=list(payload.event_ids),
                arc_ids=list(payload.arc_ids),
                statement=payload.statement,
                when=list(payload.when),
                caused_by=payload.caused_by,
            )
        )
        return await finish_write(story_store, payload, write)

    async def create_event(payload: CreateEventArgs) -> _Result:
        write = CreateEvent(
            fields=EventFields(
                title=payload.title,
                description=payload.description,
                entity_ids=list(payload.entity_ids),
                when=list(payload.when),
            )
        )
        return await finish_write(story_store, payload, write)

    async def create_arc(payload: CreateArcArgs) -> _Result:
        write = CreateArc(
            fields=ArcFields(
                title=payload.title,
                description=payload.description,
                event_ids=list(payload.event_ids),
            )
        )
        return await finish_write(story_store, payload, write)

    async def update_entity(payload: UpdateEntityArgs) -> _Result:
        write = UpdateEntity(id=payload.id, fields=set_fields(payload, EntityPatch))
        return await finish_write(story_store, payload, write)

    async def update_property(payload: UpdatePropertyArgs) -> _Result:
        write = UpdateProperty(id=payload.id, fields=set_fields(payload, PropertyPatch))
        return await finish_write(story_store, payload, write)

    async def update_assertion(payload: UpdateAssertionArgs) -> _Result:
        write = UpdateAssertion(
            id=payload.id, fields=set_fields(payload, AssertionPatch)
        )
        return await finish_write(story_store, payload, write)

    async def update_event(payload: UpdateEventArgs) -> _Result:
        write = UpdateEvent(id=payload.id, fields=set_fields(payload, EventPatch))
        return await finish_write(story_store, payload, write)

    async def update_arc(payload: UpdateArcArgs) -> _Result:
        write = UpdateArc(id=payload.id, fields=set_fields(payload, ArcPatch))
        return await finish_write(story_store, payload, write)

    async def delete_record(payload: DeleteRecordArgs) -> _Result:
        return await finish_write(story_store, payload, DeleteWrite(id=payload.id))

    async def revert_commits(payload: RevertCommitsArgs) -> _Result:
        leaked = markup_refusal(payload)
        if leaked is not None:
            return error_result(payload.runtime, leaked)
        user_id, story_id = story_of(payload.runtime)
        info = payload.runtime.execution_info
        outcome = await revert(
            story_store,
            user_id,
            story_id,
            payload.commit_ids,
            info.run_id if info is not None else None,
            thread_id=info.thread_id if info is not None else None,
            tool_call_id=payload.runtime.tool_call_id,
        )
        if isinstance(outcome, Refusal):
            current = await story_store.load(user_id, story_id)
            return error_result(
                payload.runtime,
                with_unit_notes(document_from_stored(current), outcome),
            )
        if isinstance(outcome, Conflict):
            return error_result(payload.runtime, conflict_response(outcome))
        return outcome.model_dump_json()

    return [
        _bind(
            "read_framing",
            (
                "Read this story's framing: title, description, premise, tone, "
                "themes, writing style, and how many records of each kind it "
                "holds. Use it before changing the framing. Returns those fields."
            ),
            ReadFramingArgs,
            read_framing,
        ),
        _bind(
            "read_records",
            (
                "List the records of one kind, in creation order. Each entry is "
                "the id, the kind, and the text you would recognize it by: an "
                "Entity's name, a Property or Assertion's statement, or an "
                "Event, Arc, or Narrative Unit's title. Use it to find an id. "
                "Returns that list."
            ),
            ReadRecordsArgs,
            read_records,
        ),
        _bind(
            "read_record",
            (
                "Read one record in full. An Event also lists orders other "
                "Events store about it, read from this Event's side. The orders "
                "this Event stores stay in its when. Returns the record."
            ),
            ReadRecordArgs,
            read_record_tool,
        ),
        _bind(
            "read_named_by",
            (
                "List what refers to this record: the kind, the text, and the "
                "fields that contain its id. Includes the story when a top-level "
                "scene names it. Use this before a delete. Returns that list, "
                "empty when nothing names it."
            ),
            ReadNamedByArgs,
            read_named_by,
        ),
        _bind(
            "read_event_times",
            (
                "Read when each Event happens. Each span is a timestamp or a "
                "reason it could not be resolved. Events with an order and no "
                "time are listed in an order that breaks none of those orders. "
                "Returns that reading."
            ),
            ReadEventTimesArgs,
            read_event_times,
        ),
        _bind(
            "read_statement_times",
            (
                "Read when each Property and Assertion holds. Each span is "
                "resolved the same way as an Event's. Returns that reading."
            ),
            ReadStatementTimesArgs,
            read_statement_times,
        ),
        _bind(
            "read_in_force",
            (
                "Read the Properties and Assertions that hold at one moment. "
                "Give a timestamp, or an Event and start or end, not both. "
                "about keeps statements about those Entities or Events. Returns "
                "each statement's text and the ids it is about."
            ),
            ReadInForceArgs,
            read_in_force,
        ),
        _bind(
            "read_history",
            (
                "List stored changes, newest first, up to limit. record_id keeps "
                "commits that changed that record. Each commit has commit_id, "
                "committed_at, source (user, tool, workflow, api, import, draft, "
                "revert, or eval), by_this_conversation (true when this conversation "
                "made it), reverts (the commit ids it undid), and reverted "
                "(true when a later revert still in effect undid it). Each change has "
                "operation (create, update, or delete), kind, id, text, and "
                "fields, the names that differ, not the values. Use "
                "read_commit for one commit in full."
            ),
            ReadHistoryArgs,
            read_history,
        ),
        _bind(
            "read_commit",
            (
                "Read one commit in full, including each record's fields before "
                "and after. Pass a commit_id from read_history. Returns that "
                "commit."
            ),
            ReadCommitArgs,
            read_commit,
        ),
        _bind(
            "set_framing",
            (
                "Change this story's framing. Pass only the fields that should "
                "change. This does not create or change scenes. Set "
                "writing_style only when the user stated it."
            )
            + _RETURNS,
            SetFramingArgs,
            set_framing,
        ),
        _bind(
            "create_entity",
            (
                "Create one thing in the story: a character, a place, an object, "
                "or anything else that persists. You do not choose its id."
            )
            + _RETURNS,
            CreateEntityArgs,
            create_entity,
        ),
        _bind(
            "create_property",
            (
                "Create one short claim about a single thing, such as a trait "
                "or a state. entity_id is that thing. Leave when empty for a "
                "standing claim. caused_by is the Event that brought the claim "
                "about, when there is one. You do not choose its id."
            )
            + _RETURNS,
            CreatePropertyArgs,
            create_property,
        ),
        _bind(
            "create_assertion",
            (
                "Create one short claim about a relationship. Name at least two "
                "records in entity_ids, event_ids, and arc_ids together. You "
                "do not choose its id."
            )
            + _RETURNS,
            CreateAssertionArgs,
            create_assertion,
        ),
        _bind(
            "create_event",
            (
                "Create one thing that happens. Give when only the time the "
                "description supports: a date, the same moment as another "
                "Event, or an order with no time. Leave when empty when there "
                "is nothing to go on. You do not choose its id."
            )
            + _RETURNS,
            CreateEventArgs,
            create_event,
        ),
        _bind(
            "create_arc",
            (
                "Create one thread of the story, such as a plot, a subplot, or "
                "a character's journey. event_ids lists its Events in the "
                "thread's own order, which may differ from story time. You "
                "do not choose its id."
            )
            + _RETURNS,
            CreateArcArgs,
            create_arc,
        ),
        _bind(
            "update_entity",
            "Change one Entity. Pass the id and only the fields that change."
            + _RETURNS,
            UpdateEntityArgs,
            update_entity,
        ),
        _bind(
            "update_property",
            (
                "Change one Property. Pass the id and only the fields that "
                "change. When a claim stops being true, adjust its when or "
                "create a new Property, and leave the old sentence."
            )
            + _RETURNS,
            UpdatePropertyArgs,
            update_property,
        ),
        _bind(
            "update_assertion",
            (
                "Change one Assertion. Pass the id and only the fields that "
                "change. When a relationship changes, adjust its when or create "
                "a new Assertion, and leave the old claim."
            )
            + _RETURNS,
            UpdateAssertionArgs,
            update_assertion,
        ),
        _bind(
            "update_event",
            (
                "Change one Event. Pass the id and only the fields that "
                "change. Write an order once, on one of the two Events."
            )
            + _RETURNS,
            UpdateEventArgs,
            update_event,
        ),
        _bind(
            "update_arc",
            (
                "Change one Arc. Pass the id and only the fields that change. "
                "event_ids, when sent, is the whole list in the thread's order."
            )
            + _RETURNS,
            UpdateArcArgs,
            update_arc,
        ),
        _bind(
            "delete_record",
            (
                "Delete one record. Deleting an Entity also deletes the "
                "Properties it owns. If something else still names the record, "
                "the result names it, including a scene that depicts it."
            )
            + _RETURNS,
            DeleteRecordArgs,
            delete_record,
        ),
        _bind(
            "revert_commits",
            (
                "Undo commits from read_history, including one the user made "
                "by hand. They are undone newest first. The undone commits stay "
                "in the history, and reverting this one puts them back. If a "
                "record has moved, the result names that row and nothing is "
                "undone."
            )
            + _RETURNS,
            RevertCommitsArgs,
            revert_commits,
        ),
    ]


# Reads and revert are the arc chat's. The narrative planner does not get the
# arc write tools, and the arc chat does not get these.
_NARRATIVE_SHARED = frozenset(
    {
        "read_framing",
        "read_records",
        "read_record",
        "read_named_by",
        "read_event_times",
        "read_statement_times",
        "read_in_force",
        "read_history",
        "read_commit",
        "revert_commits",
    }
)


def _unit_write_tools(story_store: StoryStore) -> list[BaseTool]:
    async def create_unit(payload: CreateUnitArgs) -> _Result:
        return await finish_planned(
            story_store,
            payload,
            lambda document: plan_create(
                document,
                title=payload.title,
                summary=payload.summary,
                notes=payload.notes,
                brief=payload.brief,
                type=payload.type,
                subject_ids=list(payload.subject_ids),
                parent_id=payload.parent_id,
                index=payload.index,
            ),
        )

    async def update_unit(payload: UpdateUnitArgs) -> _Result:
        write = UpdateUnit(
            id=payload.id, fields=set_fields(payload, NarrativeUnitPatch)
        )
        return await finish_write(story_store, payload, write)

    async def move_unit(payload: MoveUnitArgs) -> _Result:
        return await finish_planned(
            story_store,
            payload,
            lambda document: plan_move(
                document,
                unit_id=payload.id,
                parent_id=payload.parent_id,
                index=payload.index,
            ),
        )

    async def delete_unit(payload: DeleteUnitArgs) -> _Result:
        return await finish_planned(
            story_store,
            payload,
            lambda document: plan_delete(document, payload.id),
        )

    return [
        _bind(
            "create_unit",
            (
                "Create one Narrative Unit and place it in the tree. title is "
                "required. type is scene, section, or left off for an ordinary "
                "unit such as an act or a chapter. summary, notes, brief, and "
                "subject_ids are optional. parent_id is the unit this one sits "
                "inside; leave it out to put the unit on the story. A section's "
                "parent is a scene. index is the position in that list, counting "
                "from 0, after earlier placement calls in this message; leave "
                "it out to add at the end. create_unit, move_unit, and "
                "delete_unit in one message run in the order you list them. "
                "You do not choose an "
                "id, and you do not pass prose or child_ids. A scene and each "
                "of its sections need a brief: why it is here, what must happen, "
                "what must not, and what must not change, and whose point of "
                "view or what to push or hold back when the telling differs. "
                "subject_ids are Entities, Events, and Arcs already in the "
                "story. Put a record on the section that depicts it."
            )
            + _RETURNS,
            CreateUnitArgs,
            create_unit,
        ),
        _bind(
            "update_unit",
            (
                "Change one Narrative Unit. Pass the id and only the fields "
                "that change: title, type, summary, notes, brief, or subject_ids. "
                "type is scene, section, or an empty string for an ordinary "
                "unit. This does not change prose, children, or which list the "
                "unit is in. When the unit already has prose, or a scene's "
                "section already has prose, change the brief, the summary, or "
                "the subjects only when the writer asks."
            )
            + _RETURNS,
            UpdateUnitArgs,
            update_unit,
        ),
        _bind(
            "move_unit",
            (
                "Move one Narrative Unit to a new parent, or to a new position "
                "under the same parent. parent_id is the unit it should sit "
                "inside; leave it out to put it on the story. index is the "
                "position in the destination list after the unit leaves its "
                "current list, counting from 0, after earlier placement calls "
                "in this message; leave it out to put it at the end. The same "
                "parent and a new index reorders it. create_unit, move_unit, "
                "and delete_unit in one message run in the order you list them."
            )
            + _RETURNS,
            MoveUnitArgs,
            move_unit,
        ),
        _bind(
            "delete_unit",
            (
                "Delete one Narrative Unit and take it out of its list. A unit "
                "that still has units inside it is refused, and those units are "
                "named. A unit whose prose is not empty is refused: the writer "
                "deletes a unit that has prose, and you tell the writer and do "
                "not retry."
            )
            + _RETURNS,
            DeleteUnitArgs,
            delete_unit,
        ),
    ]


def narrative_tools(story_store: StoryStore) -> list[BaseTool]:
    """The narrative planner's tools: the arc chat's reads, the unit writes, revert.

    The story and the user come from the agent context on each call. There is
    no tool here that creates an Entity, an Event, an Arc, or framing.
    """
    shared = [
        tool for tool in story_tools(story_store) if tool.name in _NARRATIVE_SHARED
    ]
    if not shared or shared[-1].name != "revert_commits":
        msg = "narrative tools expect revert_commits last among the shared tools"
        raise RuntimeError(msg)
    return [*shared[:-1], *_unit_write_tools(story_store), shared[-1]]
