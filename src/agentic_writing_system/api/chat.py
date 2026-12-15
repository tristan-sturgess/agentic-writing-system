"""Conversation and turn endpoints.

A turn is a row plus a task. The stop endpoint only sets the row. The task
reads the row. A subscriber resumes after `Last-Event-ID`, or from sequence
1 when the header is missing or not a sequence number. `interrupted` is
derived from the heartbeat rows and is not stored.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any, cast
from uuid import uuid4

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent, format_sse_event

from agentic_writing_system.agents.arc_chat.agent import NODE_ID, build_chat_agent
from agentic_writing_system.agents.binding import MissingApiKeyError, ModelBindings
from agentic_writing_system.agents.narrative.agent import NODE_ID as NARRATIVE_NODE_ID
from agentic_writing_system.agents.narrative.agent import build_narrative_agent
from agentic_writing_system.agents.scene.run import (
    CRITIQUE_NODE,
    DRAFT_NODE,
    NOT_A_LEAF,
    OUTLINE_NODE,
    REWRITE_NODE,
    WOULD_EDIT,
    WOULD_REPLACE,
    refuse_start,
)
from agentic_writing_system.agents.stop import TurnControl
from agentic_writing_system.api.chat_schemas import (
    ConversationCreated,
    ConversationDetail,
    ConversationItem,
    ConversationList,
    CreateConversation,
    RunningTurn,
    StartScene,
    StartTurn,
    StoryTurn,
    StoryTurnList,
    TurnStarted,
    TurnView,
    TurnWorkflow,
    WorkflowName,
    turn_view,
)
from agentic_writing_system.api.errors import (
    BAD_REQUEST,
    NOT_FOUND,
    STORE_BUSY,
    ErrorDetail,
)
from agentic_writing_system.api.stories import StoryId
from agentic_writing_system.api.users import current_user_id
from agentic_writing_system.call_log.heartbeat import (
    HeartbeatReader,
    Liveness,
    read_liveness,
)
from agentic_writing_system.stores.conversation_store import (
    Conversation,
    ConversationBusyError,
    ConversationNotFoundError,
    ConversationStore,
)
from agentic_writing_system.stores.story_store import StoryStore
from agentic_writing_system.stores.turn_store import (
    Turn,
    TurnAlreadyRunningError,
    TurnStore,
)
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.turns.buffer import TurnBuffer, TurnBuffers
from agentic_writing_system.turns.events import (
    StreamEvent,
    TurnEvent,
    event_from_row,
)
from agentic_writing_system.turns.note import writer_message
from agentic_writing_system.turns.run import TurnRun
from agentic_writing_system.turns.scene_task import SceneTask
from agentic_writing_system.turns.transcript import TranscriptItem, project_transcript

logger = logging.getLogger(__name__)

# FastAPI's routing layer already sends `: ping` every 15 seconds on a
# generator endpoint whose response class is EventSourceResponse. A response
# this module builds and returns does not go through that wrapper, so the
# POST stream emits the same comment itself.
_PING_INTERVAL = 15.0
_PING = b": ping\n\n"
_NO_KEY = "No OpenRouter API key is set."

router = APIRouter(tags=["chat"], responses=STORE_BUSY)

ConversationId = Annotated[
    str,
    Path(
        description=(
            "The conversation's id. The store assigns it, and it is the thread id."
        )
    ),
]
TurnId = Annotated[
    str,
    Path(description="The turn's id. The store assigns it."),
]

_CONVERSATION_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {
        "model": ErrorDetail,
        "description": "No such conversation for the acting user",
    }
}
_TURN_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorDetail, "description": "No such turn for the acting user"}
}
_RUNNING: dict[int | str, dict[str, Any]] = {
    409: {
        "model": RunningTurn,
        "description": "A turn is already running on this conversation",
    }
}
_NO_KEY_RESPONSE: dict[int | str, dict[str, Any]] = {
    422: {"model": ErrorDetail, "description": "No OpenRouter API key is set"}
}


def _conversations(request: Request) -> ConversationStore:
    return cast(ConversationStore, request.app.state.conversation_store)


def _turns(request: Request) -> TurnStore:
    return cast(TurnStore, request.app.state.turn_store)


def _stories(request: Request) -> StoryStore:
    return cast(StoryStore, request.app.state.story_store)


def _bindings(request: Request) -> ModelBindings:
    return cast(ModelBindings, request.app.state.bindings)


def _buffers(request: Request) -> TurnBuffers:
    return cast(TurnBuffers, request.app.state.turn_buffers)


def _heartbeats(request: Request) -> HeartbeatReader:
    return cast(HeartbeatReader, request.app.state.call_log)


def _view(turn: Turn, liveness: Liveness) -> TurnView:
    return turn_view(
        turn, interrupted=liveness.interrupted(turn.status, turn.instance_id)
    )


def _blocking_turn(turns: list[Turn], liveness: Liveness) -> str | None:
    """The latest running turn whose instance is alive, if there is one."""
    for turn in reversed(turns):
        if turn.status == "running" and turn.instance_id in liveness.live:
            return turn.turn_id
    return None


def _latest_interrupted(turns: list[Turn], liveness: Liveness) -> bool:
    if not turns:
        return False
    latest = turns[-1]
    return liveness.interrupted(latest.status, latest.instance_id)


def _summary_interrupted(
    status: str | None, instance_id: str | None, liveness: Liveness
) -> bool:
    if status is None or instance_id is None:
        return False
    return liveness.interrupted(status, instance_id)


async def _owned_turn(
    turn_id: TurnId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[TurnStore, Depends(_turns)],
) -> Turn:
    turn = await store.get_turn(user_id, turn_id)
    if turn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Turn not found."
        )
    return turn


def _missing_turn() -> JSONResponse:
    return _json(status.HTTP_404_NOT_FOUND, ErrorDetail(detail="Turn not found."))


def _missing_conversation() -> JSONResponse:
    return _json(
        status.HTTP_404_NOT_FOUND, ErrorDetail(detail="Conversation not found.")
    )


def _running(turn_id: str) -> JSONResponse:
    return _json(
        status.HTTP_409_CONFLICT,
        RunningTurn(detail="A turn is already running.", turn_id=turn_id),
    )


def _json(status_code: int, body: ErrorDetail | RunningTurn | TurnView) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=body.model_dump(mode="json"))


@router.get(
    "/stories/{story_id}/conversations",
    response_model=ConversationList,
    responses={**NOT_FOUND, **BAD_REQUEST},
)
async def list_conversations(
    story_id: StoryId,
    request: Request,
    user_id: Annotated[str, Depends(current_user_id)],
    stories: Annotated[StoryStore, Depends(_stories)],
    store: Annotated[ConversationStore, Depends(_conversations)],
    workflow: Annotated[
        WorkflowName | None,
        Query(
            description=("Keep conversations of this agent. Omit it to return both.")
        ),
    ] = None,
) -> ConversationList:
    """The acting user's conversations on the story, newest first."""
    await stories.load(user_id, story_id)
    rows = await store.list_for_story(user_id, story_id, workflow=workflow)
    liveness = await read_liveness(_heartbeats(request))
    return ConversationList(
        conversations=[
            ConversationItem(
                conversation_id=row.conversation_id,
                workflow=_workflow_name(row.workflow),
                created_at=row.created_at,
                turn_id=row.turn_id,
                turn_status=row.turn_status,
                interrupted=_summary_interrupted(
                    row.turn_status, row.turn_instance_id, liveness
                ),
            )
            for row in rows
        ]
    )


@router.post(
    "/stories/{story_id}/conversations",
    response_model=ConversationCreated,
    status_code=status.HTTP_201_CREATED,
    responses={**NOT_FOUND, **BAD_REQUEST},
)
async def create_conversation(
    story_id: StoryId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConversationStore, Depends(_conversations)],
    body: CreateConversation | None = None,
) -> ConversationCreated:
    """A new conversation on a story the acting user owns.

    A body left out starts an arc conversation, as a client written before
    the workflow field does.
    """
    workflow = "chat" if body is None else body.workflow
    created = await store.create(user_id, story_id, workflow=workflow)
    return _created(created)


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetail,
    responses=_CONVERSATION_NOT_FOUND,
)
async def get_conversation(
    conversation_id: ConversationId,
    request: Request,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConversationStore, Depends(_conversations)],
    turns: Annotated[TurnStore, Depends(_turns)],
) -> ConversationDetail:
    """The conversation, its transcript, and the latest turn."""
    conversation = await store.get(user_id, conversation_id)
    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found."
        )
    listed = await turns.list_turns(user_id, conversation_id)
    latest = listed[-1] if listed else None
    liveness = await read_liveness(_heartbeats(request))
    return ConversationDetail(
        conversation_id=conversation.conversation_id,
        story_id=conversation.story_id,
        workflow=_workflow_name(conversation.workflow),
        created_at=conversation.created_at,
        turn_id=latest.turn_id if latest is not None else None,
        turn_status=latest.status if latest is not None else None,
        interrupted=_latest_interrupted(listed, liveness),
        transcript=await _transcript(request, conversation_id),
    )


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={**_CONVERSATION_NOT_FOUND, **_RUNNING},
)
async def delete_conversation(
    conversation_id: ConversationId,
    request: Request,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConversationStore, Depends(_conversations)],
) -> Response:
    """Delete the conversation row and its thread.

    A running turn is refused only when its process is still alive.
    """
    liveness = await read_liveness(_heartbeats(request))
    try:
        deleted = await store.delete(
            user_id, conversation_id, live_instance_ids=liveness.live
        )
    except ConversationBusyError as exc:
        return _running(exc.turn_id)
    if not deleted:
        return _missing_conversation()
    await request.app.state.checkpointer.adelete_thread(conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/conversations/{conversation_id}/turns",
    response_model=TurnStarted,
    status_code=status.HTTP_201_CREATED,
    responses={
        **BAD_REQUEST,
        **_CONVERSATION_NOT_FOUND,
        **_RUNNING,
        **_NO_KEY_RESPONSE,
        201: {
            "model": TurnStarted,
            "description": (
                "The turn was started. Turn-Id carries the id. When Accept "
                "includes text/event-stream the body is the event stream "
                "from sequence 1 instead of this object, still with status 201."
            ),
            "headers": {
                "Turn-Id": {
                    "description": "The new turn's id.",
                    "schema": {"type": "string"},
                }
            },
        },
    },
)
async def start_turn(
    conversation_id: ConversationId,
    body: StartTurn,
    request: Request,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConversationStore, Depends(_conversations)],
    turns: Annotated[TurnStore, Depends(_turns)],
    bindings: Annotated[ModelBindings, Depends(_bindings)],
    response: Response,
) -> TurnStarted | EventSourceResponse | JSONResponse:
    """Start a turn. The steps follow the application's order."""
    conversation = await store.get(user_id, conversation_id)
    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found."
        )
    # The live set is a snapshot from the call log. The turn row is in the
    # app database, and the two files cannot share a transaction.
    liveness = await read_liveness(_heartbeats(request))
    listed = await turns.list_turns(user_id, conversation_id)
    blocking = _blocking_turn(listed, liveness)
    if blocking is not None:
        return _running(blocking)
    workflow = _workflow_name(conversation.workflow)
    node_id = NARRATIVE_NODE_ID if workflow == "narrative" else NODE_ID
    try:
        binding = await bindings.resolve(user_id, node_id)
    except MissingApiKeyError:
        return _json(status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorDetail(detail=_NO_KEY))
    control = TurnControl(turns, user_id)
    if workflow == "narrative":
        agent = build_narrative_agent(
            binding,
            request.app.state.story_store,
            request.app.state.checkpointer,
            control,
        )
    else:
        agent = build_chat_agent(
            binding,
            request.app.state.story_store,
            request.app.state.checkpointer,
            control,
        )
    run_id = uuid4()
    try:
        turn = await turns.start_turn(
            user_id=user_id,
            conversation_id=conversation_id,
            story_id=conversation.story_id,
            run_id=str(run_id),
            workflow_run_id="",
            instance_id=request.app.state.instance_id,
            live_instance_ids=liveness.live,
            workflow=workflow,
        )
    except TurnAlreadyRunningError as exc:
        return _running(exc.turn_id)
    except ConversationNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found."
        ) from None
    control.turn_id = turn.turn_id
    buffer = TurnBuffer()
    buffers = _buffers(request)
    buffers.add(turn.turn_id, buffer)
    message = writer_message(body.message, record_id=body.record_id)
    run = TurnRun(
        agent=agent,
        binding=binding,
        story_id=conversation.story_id,
        conversation_id=conversation_id,
        message=message,
        run_id=run_id,
        control=control,
        turns=turns,
        user_id=user_id,
        turn_id=turn.turn_id,
        buffer=buffer,
        buffers=buffers,
        secrets=request.app.state.secrets_store,
        workflow_run_id=turn.workflow_run_id,
        workflow=workflow,
    )
    task = asyncio.create_task(run.run(), name=f"turn-{turn.turn_id}")
    tasks: set[asyncio.Task[None]] = request.app.state.turn_tasks
    tasks.add(task)
    task.add_done_callback(_forget(tasks, turn.turn_id))
    response.headers["Turn-Id"] = turn.turn_id
    if _wants_stream(request.headers.get("accept", "")):
        return EventSourceResponse(
            _event_bytes(buffer),
            status_code=status.HTTP_201_CREATED,
            headers={"Turn-Id": turn.turn_id},
        )
    return TurnStarted(turn_id=turn.turn_id)


@router.post(
    "/stories/{story_id}/units/{unit_id}/prose",
    status_code=status.HTTP_201_CREATED,
    response_model=TurnStarted,
    responses={
        **NOT_FOUND,
        **BAD_REQUEST,
        **STORE_BUSY,
        **_NO_KEY_RESPONSE,
        409: {
            "description": (
                "A scene run is already going, the unit already has prose and "
                "replace is false, or a scene's section already has prose and "
                "replace is false."
            ),
        },
        422: {
            "description": (
                "Prose is not written on this unit, or no OpenRouter API key is set."
            ),
        },
        201: {
            "model": TurnStarted,
            "description": (
                "The scene run was started. Turn-Id carries the id. When "
                "Accept includes text/event-stream the body is the event "
                "stream from sequence 1 instead of this object."
            ),
            "headers": {
                "Turn-Id": {
                    "description": "The new turn's id.",
                    "schema": {"type": "string"},
                }
            },
        },
    },
)
async def start_scene(
    story_id: StoryId,
    unit_id: Annotated[
        str,
        Path(description="The Narrative Unit the scene run writes."),
    ],
    request: Request,
    response: Response,
    turns: Annotated[TurnStore, Depends(_turns)],
    bindings: Annotated[ModelBindings, Depends(_bindings)],
    heartbeats: Annotated[HeartbeatReader, Depends(_heartbeats)],
    user_id: Annotated[str, Depends(current_user_id)],
    body: StartScene | None = None,
) -> Response | TurnStarted | EventSourceResponse:
    """Start a scene run on a scene or a section. The stream names the step."""
    replace = body.replace if body is not None else False
    stored = await _stories(request).load(user_id, story_id)
    document = document_from_stored(stored)
    unit = next((item for item in document.units if item.id == unit_id), None)
    if unit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Unit not found."
        )
    refused = refuse_start(unit, document, replace=replace)
    if refused is not None and refused.status == "not_a_leaf":
        return _json(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorDetail(detail=NOT_A_LEAF)
        )
    if refused is not None and refused.status == "would_replace":
        return _json(status.HTTP_409_CONFLICT, ErrorDetail(detail=WOULD_REPLACE))
    if refused is not None and refused.status == "would_edit":
        return _json(status.HTTP_409_CONFLICT, ErrorDetail(detail=WOULD_EDIT))
    liveness = await read_liveness(heartbeats)
    scene_turns = await turns.list_story_turns(user_id, story_id, workflow="scene")
    blocking = _blocking_turn(scene_turns, liveness)
    if blocking is not None:
        return _running(blocking)
    try:
        for node_id in (OUTLINE_NODE, DRAFT_NODE, CRITIQUE_NODE, REWRITE_NODE):
            await bindings.resolve(user_id, node_id)
    except MissingApiKeyError:
        return _json(status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorDetail(detail=_NO_KEY))
    control = TurnControl(turns, user_id)
    run_id = uuid4()
    try:
        turn = await turns.start_scene_turn(
            user_id=user_id,
            story_id=story_id,
            unit_id=unit_id,
            run_id=str(run_id),
            workflow_run_id="",
            instance_id=request.app.state.instance_id,
            live_instance_ids=liveness.live,
        )
    except TurnAlreadyRunningError as exc:
        return _running(exc.turn_id)
    control.turn_id = turn.turn_id
    buffer = TurnBuffer()
    buffers = _buffers(request)
    buffers.add(turn.turn_id, buffer)
    task_run = SceneTask(
        bindings=bindings,
        story_store=request.app.state.story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=unit_id,
        run_id=run_id,
        turn_id=turn.turn_id,
        replace=replace,
        control=control,
        turns=turns,
        buffer=buffer,
        buffers=buffers,
        secrets=request.app.state.secrets_store,
    )
    task = asyncio.create_task(task_run.run(), name=f"scene-{turn.turn_id}")
    tasks: set[asyncio.Task[None]] = request.app.state.turn_tasks
    tasks.add(task)
    task.add_done_callback(_forget(tasks, turn.turn_id))
    response.headers["Turn-Id"] = turn.turn_id
    if _wants_stream(request.headers.get("accept", "")):
        return EventSourceResponse(
            _event_bytes(buffer),
            status_code=status.HTTP_201_CREATED,
            headers={"Turn-Id": turn.turn_id},
        )
    return TurnStarted(turn_id=turn.turn_id)


@router.get(
    "/stories/{story_id}/turns",
    response_model=StoryTurnList,
    responses={**NOT_FOUND, **BAD_REQUEST, **STORE_BUSY},
)
async def list_story_turns(
    story_id: StoryId,
    request: Request,
    turns: Annotated[TurnStore, Depends(_turns)],
    heartbeats: Annotated[HeartbeatReader, Depends(_heartbeats)],
    user_id: Annotated[str, Depends(current_user_id)],
    workflow: Annotated[
        TurnWorkflow | None,
        Query(description="Keep turns of this workflow. Omit it to return every one."),
    ] = None,
) -> StoryTurnList:
    """The story's turns, newest first. A scene run has an empty conversation id."""
    await _stories(request).load(user_id, story_id)
    rows = await turns.list_story_turns(user_id, story_id, workflow=workflow)
    liveness = await read_liveness(heartbeats)
    return StoryTurnList(
        turns=[
            StoryTurn(
                turn_id=turn.turn_id,
                workflow=_turn_workflow(turn.workflow),
                status=turn.status,
                interrupted=liveness.interrupted(turn.status, turn.instance_id),
                unit_id=turn.unit_id,
                conversation_id=turn.conversation_id,
            )
            for turn in rows
        ]
    )


def _turn_workflow(value: str) -> TurnWorkflow:
    if value == "narrative":
        return "narrative"
    if value == "scene":
        return "scene"
    return "chat"


@router.get("/turns/{turn_id}", response_model=TurnView, responses=_TURN_NOT_FOUND)
async def get_turn(
    turn: Annotated[Turn, Depends(_owned_turn)], request: Request
) -> TurnView:
    """The turn row, with `interrupted` derived from the heartbeat."""
    return _view(turn, await read_liveness(_heartbeats(request)))


@router.get(
    "/turns/{turn_id}/events",
    response_class=EventSourceResponse,
    response_model=None,
    responses={
        200: {
            "model": StreamEvent,
            "description": (
                "The turn's events after Last-Event-ID, or from sequence 1 "
                "when that header is missing or not a non-negative integer, "
                "then live, until a terminal event. A comment line is sent "
                "every 15 seconds while the connection is idle. When the "
                "buffer is gone, the body is one terminal event built from "
                "the row, whatever the header says. An interrupted turn's "
                "event is error."
            ),
        },
        **_TURN_NOT_FOUND,
    },
)
async def stream_events(
    turn: Annotated[Turn, Depends(_owned_turn)],
    request: Request,
    buffers: Annotated[TurnBuffers, Depends(_buffers)],
) -> AsyncIterator[ServerSentEvent]:
    """The turn's events, resumed from Last-Event-ID when the buffer remains."""
    buffer = buffers.get(turn.turn_id)
    if buffer is None:
        liveness = await read_liveness(_heartbeats(request))
        yield _server_sent(
            event_from_row(
                turn,
                interrupted=liveness.interrupted(turn.status, turn.instance_id),
            )
        )
        return
    after = _resume_after(request.headers.get("last-event-id"))
    async for event in buffer.subscribe(after):
        yield _server_sent(event)


@router.post(
    "/turns/{turn_id}/stop",
    response_model=TurnView,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_TURN_NOT_FOUND,
)
async def stop_turn(
    turn_id: TurnId,
    request: Request,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[TurnStore, Depends(_turns)],
) -> TurnView | JSONResponse:
    """Ask the turn to stop. The row is the signal. An ended turn is unchanged."""
    turn = await store.request_stop(user_id, turn_id)
    if turn is None:
        return _missing_turn()
    return _view(turn, await read_liveness(_heartbeats(request)))


def _workflow_name(value: str) -> WorkflowName:
    """The stored workflow, which the store only writes as chat or narrative."""
    if value == "narrative":
        return "narrative"
    if value == "chat":
        return "chat"
    msg = f"conversation workflow {value} is not chat or narrative"
    raise RuntimeError(msg)


def _created(conversation: Conversation) -> ConversationCreated:
    return ConversationCreated(
        conversation_id=conversation.conversation_id,
        story_id=conversation.story_id,
        workflow=_workflow_name(conversation.workflow),
        created_at=conversation.created_at,
    )


def _resume_after(header: str | None) -> int:
    """The sequence already seen. An unusable value means start at 1.

    The header is a reconnect hint. Rejecting a value that is not a
    non-negative integer would fail the browser's EventSource instead of
    letting it recover by replaying the buffer.
    """
    if header is None:
        return 0
    text = header.strip()
    if text.isascii() and text.isdigit():
        return int(text)
    return 0


async def _transcript(request: Request, conversation_id: str) -> list[TranscriptItem]:
    saved = await request.app.state.checkpointer.aget_tuple(
        {"configurable": {"thread_id": conversation_id}}
    )
    if saved is None:
        return []
    values = saved.checkpoint.get("channel_values", {})
    messages: object = values.get("messages") if isinstance(values, dict) else None
    return project_transcript(messages)


def _wants_stream(accept: str) -> bool:
    return "text/event-stream" in accept


def _forget(
    tasks: set[asyncio.Task[None]], turn_id: str
) -> Callable[[asyncio.Task[None]], None]:
    def done(task: asyncio.Task[None]) -> None:
        tasks.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            logger.error("turn %s failed", turn_id, exc_info=error)

    return done


def _server_sent(event: TurnEvent) -> ServerSentEvent:
    # `raw_data` is sent as-is. `data` would be JSON with spaces after `:` and `,`.
    return ServerSentEvent(
        raw_data=event.data.model_dump_json(),
        event=event.event,
        id=str(event.sequence),
    )


async def _event_bytes(buffer: TurnBuffer) -> AsyncIterator[bytes]:
    """SSE bytes, with a ping comment when the next event takes 15 seconds."""
    iterator = buffer.subscribe()
    pending: asyncio.Task[TurnEvent | None] | None = None
    try:
        pending = asyncio.create_task(_next(iterator))
        while True:
            done, _pending = await asyncio.wait({pending}, timeout=_PING_INTERVAL)
            if not done:
                yield _PING
                continue
            event = pending.result()
            pending = None
            if event is None:
                return
            yield format_sse_event(
                data_str=event.data.model_dump_json(),
                event=event.event,
                id=str(event.sequence),
            )
            pending = asyncio.create_task(_next(iterator))
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
        await iterator.aclose()


async def _next(iterator: AsyncIterator[TurnEvent]) -> TurnEvent | None:
    try:
        return await anext(iterator)
    except StopAsyncIteration:
        return None
