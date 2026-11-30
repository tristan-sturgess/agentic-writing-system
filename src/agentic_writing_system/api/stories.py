"""Story list, create, read, delete, history, revert, export, and story time."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal, NoReturn, cast

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, ValidationError

from agentic_writing_system.api.chat_schemas import RunningTurn
from agentic_writing_system.api.errors import (
    BAD_REQUEST,
    NOT_FOUND,
    STORE_BUSY,
    SchemaErrors,
)
from agentic_writing_system.api.schemas import (
    CommitRequest,
    CommitView,
    ConflictResponse,
    RevertRequest,
    StorySummary,
    StoryView,
    commit_view,
    conflict_response,
    story_summary,
    story_view,
)
from agentic_writing_system.api.users import current_user_id
from agentic_writing_system.call_log.heartbeat import HeartbeatReader, read_liveness
from agentic_writing_system.stores.story_store import (
    CommitSource,
    Conflict,
    SourceKind,
    StoryStore,
)
from agentic_writing_system.story_bible.commit import Committed, commit, import_story
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.story_bible.in_force import (
    InForce,
    InForceStretches,
    in_force,
    in_force_stretches,
)
from agentic_writing_system.story_bible.reads import (
    Framing,
    NamedBy,
    RecordList,
    RecordRead,
    framing_of,
    named_by,
    read_record,
    records_of_kind,
)
from agentic_writing_system.story_bible.records import (
    EventPoint,
    RecordKind,
    StoryDocument,
    TimePoint,
    TimestampPoint,
)
from agentic_writing_system.story_bible.revert import revert, revert_turn
from agentic_writing_system.story_bible.rules import Refusal
from agentic_writing_system.story_bible.story_time import (
    EventTimes,
    StatementTimes,
    event_times,
    statement_times,
)

router = APIRouter(prefix="/stories", tags=["stories"], responses=STORE_BUSY)

StoryId = Annotated[
    str,
    Path(description="The story's id. The store assigns it, and it may be opaque."),
]


def get_story_store(request: Request) -> StoryStore:
    return cast(StoryStore, request.app.state.story_store)


@router.get("", response_model=list[StorySummary])
async def list_stories(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> list[StorySummary]:
    rows = await store.list_stories(user_id)
    return [story_summary(row) for row in rows]


@router.post("", response_model=StoryView, status_code=status.HTTP_201_CREATED)
async def create_story(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> StoryView:
    created = await store.create(user_id)
    stored = await store.load(user_id, created.story_id)
    return story_view(stored)


def _zoned_timestamp(value: datetime) -> datetime:
    """A commit time is an instant. A timestamp with no zone is rejected.

    Story time is a different timestamp and has no zone. This one is when a
    commit was stored, which the record keeps in UTC.
    """
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise ValueError("timestamp must include a time zone")
    return value.astimezone(UTC)


ZonedTimestamp = Annotated[datetime, AfterValidator(_zoned_timestamp)]


@router.get(
    "/{story_id}/history",
    response_model=list[CommitView],
    responses={
        400: {
            "model": SchemaErrors,
            "description": "A source is not a source, or a bound is not a timestamp",
        },
        **NOT_FOUND,
    },
)
async def get_history(
    story_id: StoryId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
    source: Annotated[
        list[SourceKind] | None,
        Query(
            description=(
                "Keep commits from these sources. Repeat the parameter for "
                "more than one. A value that is not a source is rejected."
            )
        ),
    ] = None,
    thread_id: Annotated[
        str | None,
        Query(
            description=(
                "Keep commits from this conversation. An empty value keeps "
                "commits with no thread, such as a hand edit or a client's."
            )
        ),
    ] = None,
    run_id: Annotated[
        str | None,
        Query(
            description=(
                "Keep commits with this run id: one turn, or one piece of a "
                "client's work. An empty value keeps commits with no run id."
            )
        ),
    ] = None,
    committed_from: Annotated[
        ZonedTimestamp | None,
        Query(
            alias="from",
            description=(
                "Keep commits at or after this time. A timestamp with a time "
                "zone. A value with no zone, or that is not a timestamp, is "
                "rejected."
            ),
        ),
    ] = None,
    committed_to: Annotated[
        ZonedTimestamp | None,
        Query(
            alias="to",
            description=(
                "Keep commits before this time. A timestamp with a time zone. "
                "A value with no zone, or that is not a timestamp, is rejected."
            ),
        ),
    ] = None,
) -> list[CommitView]:
    records = await store.history(
        user_id,
        story_id,
        sources=source,
        thread_id=thread_id,
        run_id=run_id,
        committed_from=committed_from,
        committed_to=committed_to,
    )
    return [commit_view(record) for record in records]


@router.get(
    "/{story_id}/export",
    response_model=StoryDocument,
    responses=NOT_FOUND,
)
async def get_export(
    story_id: StoryId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> StoryDocument:
    stored = await store.load(user_id, story_id)
    return document_from_stored(stored)


@router.get("/{story_id}", response_model=StoryView, responses=NOT_FOUND)
async def get_story(
    story_id: StoryId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> StoryView:
    stored = await store.load(user_id, story_id)
    return story_view(stored)


_RECORD_NOT_FOUND = {"detail": "Record not found"}
_RECORD_MISSING: dict[int | str, dict[str, Any]] = {
    404: {
        "description": "No such story for the acting user, or no such record",
        "content": {
            "application/json": {
                "schema": {"$ref": "#/components/schemas/ErrorDetail"},
            }
        },
    }
}


def _missing_record() -> JSONResponse:
    return JSONResponse(status_code=404, content=_RECORD_NOT_FOUND)


@router.get(
    "/{story_id}/framing",
    response_model=Framing,
    responses=NOT_FOUND,
)
async def get_framing(
    story_id: StoryId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> Framing:
    stored = await store.load(user_id, story_id)
    return framing_of(document_from_stored(stored), stored.story.revision)


@router.get(
    "/{story_id}/records",
    response_model=RecordList,
    responses={
        400: {
            "model": SchemaErrors,
            "description": "kind is missing or not a record kind",
        },
        **NOT_FOUND,
    },
)
async def get_records(
    story_id: StoryId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
    kind: Annotated[
        RecordKind,
        Query(
            description=(
                "Which kind of record to list: entity, property, assertion, "
                "event, unit, or arc."
            )
        ),
    ],
) -> RecordList:
    stored = await store.load(user_id, story_id)
    return records_of_kind(document_from_stored(stored), kind)


@router.get(
    "/{story_id}/records/{record_id}",
    response_model=RecordRead,
    responses=_RECORD_MISSING,
)
async def get_record(
    story_id: StoryId,
    record_id: Annotated[
        str,
        Path(description="The record to read. An unknown record is a 404."),
    ],
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> RecordRead | JSONResponse:
    stored = await store.load(user_id, story_id)
    by_id = {row.record_id: row for row in stored.records}
    row = by_id.get(record_id)
    if row is None:
        return _missing_record()
    found = read_record(document_from_stored(stored), record_id, row.revision)
    if found is None:
        return _missing_record()
    return found


@router.get(
    "/{story_id}/records/{record_id}/named-by",
    response_model=NamedBy,
    responses=_RECORD_MISSING,
)
async def get_named_by(
    story_id: StoryId,
    record_id: Annotated[
        str,
        Path(
            description=(
                "The record whose referrers to list. An unknown record is a 404."
            )
        ),
    ],
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> NamedBy | JSONResponse:
    stored = await store.load(user_id, story_id)
    found = named_by(document_from_stored(stored), record_id)
    if found is None:
        return _missing_record()
    return found


@router.get(
    "/{story_id}/event-times",
    response_model=EventTimes,
    responses=NOT_FOUND,
)
async def get_event_times(
    story_id: StoryId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> EventTimes:
    stored = await store.load(user_id, story_id)
    return event_times(document_from_stored(stored))


@router.get(
    "/{story_id}/statement-times",
    response_model=StatementTimes,
    responses=NOT_FOUND,
)
async def get_statement_times(
    story_id: StoryId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> StatementTimes:
    stored = await store.load(user_id, story_id)
    return statement_times(document_from_stored(stored))


@router.get(
    "/{story_id}/in-force",
    response_model=InForce,
    responses={
        400: {
            "model": SchemaErrors,
            "description": "The query is not one time point",
        },
        **NOT_FOUND,
    },
)
async def get_in_force(
    story_id: StoryId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
    timestamp: Annotated[
        str | None,
        Query(
            description=(
                "A story-time timestamp for the query point, in the same forms "
                "as a stored timestamp. A date alone is the start of that day. "
                "Give this or an event_id, not both."
            )
        ),
    ] = None,
    event_id: Annotated[
        str | None,
        Query(
            description=(
                "An Event the query point sits on. Give edge too. Give this or "
                "a timestamp, not both."
            )
        ),
    ] = None,
    edge: Annotated[
        Literal["start", "end"] | None,
        Query(
            description=(
                "Which end of the Event the query point means, start or end. "
                "A query sits in no span, so no edge is implied."
            )
        ),
    ] = None,
    about: Annotated[
        list[str] | None,
        Query(
            description=(
                "Limit the statements to those about these Entities or Events. "
                "Repeat the parameter for more than one. An id that is not an "
                "Entity or an Event in the story is rejected."
            )
        ),
    ] = None,
) -> InForce:
    point = _query_point(timestamp, event_id, edge)
    stored = await store.load(user_id, story_id)
    document = document_from_stored(stored)
    if isinstance(point, EventPoint) and not any(
        event.id == point.event_id for event in document.events
    ):
        _reject(
            "event_id",
            f"No Event with id {point.event_id}.",
            point.event_id,
        )
    if about:
        known = {entity.id for entity in document.entities} | {
            event.id for event in document.events
        }
        for value in about:
            if value not in known:
                _reject("about", f"No Entity or Event with id {value}.", value)
    return in_force(document, point, about)


@router.get(
    "/{story_id}/in-force-stretches",
    response_model=InForceStretches,
    responses={
        400: {
            "model": SchemaErrors,
            "description": "The entity_id is missing or not an Entity",
        },
        **NOT_FOUND,
    },
)
async def get_in_force_stretches(
    story_id: StoryId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
    entity_id: Annotated[
        str | None,
        Query(description="The Entity whose in-force set the stretches are for."),
    ] = None,
) -> InForceStretches:
    if entity_id is None:
        _reject("entity_id", "Give an entity_id.", None)
    stored = await store.load(user_id, story_id)
    document = document_from_stored(stored)
    try:
        return in_force_stretches(document, entity_id)
    except ValueError as exc:
        _reject("entity_id", str(exc), entity_id)


def _query_point(
    timestamp: str | None,
    event_id: str | None,
    edge: Literal["start", "end"] | None,
) -> TimePoint:
    """One query point, or a schema error. A query has no default edge."""
    if timestamp is not None and event_id is not None:
        _reject("query", "Give a timestamp or an event_id, not both.", None)
    if timestamp is None and event_id is None:
        _reject("query", "Give a timestamp, or an event_id and an edge.", None)
    if timestamp is not None:
        if edge is not None:
            _reject("edge", "A timestamp query has no edge.", edge)
        try:
            return TimestampPoint(timestamp=timestamp)
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from exc
    if edge is None or event_id is None:
        _reject("edge", "An event_id query needs an edge of start or end.", event_id)
    return EventPoint(event_id=event_id, edge=edge)


def _reject(loc: str, message: str, value: object) -> NoReturn:
    raise RequestValidationError(
        [
            {
                "type": "value_error",
                "loc": ("query", loc),
                "msg": message,
                "input": value,
            }
        ]
    )


@router.delete(
    "/{story_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        **NOT_FOUND,
        status.HTTP_409_CONFLICT: {
            "model": RunningTurn,
            "description": "A turn is already running on a conversation of this story",
        },
    },
)
async def delete_story(
    story_id: StoryId,
    request: Request,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> Response:
    conversations = await request.app.state.conversation_store.list_for_story(
        user_id, story_id
    )
    # The check and the delete are not one transaction. A turn can start
    # between them, and this delete does not see it. The live set is a
    # snapshot from the call log, which is a different file.
    liveness = await read_liveness(cast(HeartbeatReader, request.app.state.call_log))
    running = next(
        (
            row
            for row in conversations
            if row.turn_status == "running"
            and row.turn_instance_id is not None
            and row.turn_instance_id in liveness.live
        ),
        None,
    )
    if running is not None and running.turn_id is not None:
        body = RunningTurn(detail="A turn is already running.", turn_id=running.turn_id)
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT, content=body.model_dump(mode="json")
        )
    await store.delete(user_id, story_id)
    checkpointer = request.app.state.checkpointer
    for conversation in conversations:
        await checkpointer.adelete_thread(conversation.conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{story_id}/commits",
    response_model=Committed,
    responses={
        **BAD_REQUEST,
        **NOT_FOUND,
        status.HTTP_409_CONFLICT: {
            "model": ConflictResponse,
            "description": "Rows moved since the revisions the request carries",
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": Refusal,
            "description": "A Story Bible rule refused the writes",
        },
    },
)
async def post_commit(
    story_id: StoryId,
    body: CommitRequest,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> Committed | JSONResponse:
    outcome = await commit(
        store,
        user_id,
        story_id,
        body.writes,
        CommitSource(
            source="api" if body.run_id is not None else "user",
            run_id=body.run_id,
        ),
    )
    if isinstance(outcome, Refusal):
        return JSONResponse(status_code=422, content=outcome.model_dump())
    if isinstance(outcome, Conflict):
        return JSONResponse(
            status_code=409,
            content=conflict_response(outcome).model_dump(),
        )
    return outcome


@router.post(
    "/{story_id}/revert",
    response_model=Committed,
    responses={
        **BAD_REQUEST,
        **NOT_FOUND,
        status.HTTP_409_CONFLICT: {
            "model": ConflictResponse,
            "description": "The story no longer matches the commits being undone",
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": Refusal,
            "description": (
                "A rule refused the revert, a commit id is not in this story, "
                "or the turn names nothing left to undo"
            ),
        },
    },
)
async def post_revert(
    story_id: StoryId,
    body: RevertRequest,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
) -> Committed | JSONResponse:
    if body.turn is not None:
        outcome = await revert_turn(
            store,
            user_id,
            story_id,
            thread_id=body.turn.thread_id,
            run_id=body.turn.run_id,
            client_run_id=body.run_id,
        )
    else:
        assert body.commit_ids is not None
        outcome = await revert(store, user_id, story_id, body.commit_ids, body.run_id)
    if isinstance(outcome, Refusal):
        return JSONResponse(status_code=422, content=outcome.model_dump())
    if isinstance(outcome, Conflict):
        return JSONResponse(
            status_code=409,
            content=conflict_response(outcome).model_dump(),
        )
    return outcome


@router.post(
    "/import",
    response_model=StoryView,
    status_code=status.HTTP_201_CREATED,
    responses={
        **BAD_REQUEST,
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "model": Refusal,
            "description": "A Story Bible rule or the schema version refused the file",
        },
    },
)
async def post_import(
    document: StoryDocument,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[StoryStore, Depends(get_story_store)],
    run_id: Annotated[
        str | None,
        Query(
            min_length=1,
            description=(
                "The id a client that is not the app's screens gives this "
                "import. The source stays import. An empty id is rejected."
            ),
        ),
    ] = None,
) -> StoryView | JSONResponse:
    outcome = await import_story(store, user_id, document, run_id)
    if isinstance(outcome, Refusal):
        return JSONResponse(status_code=422, content=outcome.model_dump())
    stored = await store.load(user_id, outcome)
    return story_view(stored)
