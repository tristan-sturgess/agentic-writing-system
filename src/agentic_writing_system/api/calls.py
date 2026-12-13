"""The call list, one call record, and the user's clear-log.

Summaries are read a page at a time. `before` is opaque: it is a URL-safe
encoding of the previous page's last `started_at` and `call_id`, and a value
that is not that form is `400`. `interrupted` is derived once per request
from the heartbeat rows. No response carries an API key.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status

from agentic_writing_system.api.call_schemas import (
    CallPage,
    CallRecordView,
    CallsDeleted,
    call_summary,
    call_view,
    tokens_for,
)
from agentic_writing_system.api.errors import STORE_BUSY, ErrorDetail
from agentic_writing_system.api.users import current_user_id
from agentic_writing_system.call_log.heartbeat import read_liveness
from agentic_writing_system.call_log.records import CallLogFilters, ListCursor
from agentic_writing_system.call_log.retention import delete_uncited
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore

router = APIRouter(prefix="/calls", tags=["calls"], responses=STORE_BUSY)

# The list asks the store for one extra row so `next_before` is null when the
# page already holds every older match, instead of a cursor onto an empty page.
_PAGE_PROBE = 1
_DEFAULT_LIMIT = 100
_MAX_LIMIT = 500

CallId = Annotated[str, Path(description="The call's id.")]

_BAD_BEFORE: dict[int | str, dict[str, object]] = {
    400: {
        "model": ErrorDetail,
        "description": "The before value cannot be read.",
    }
}
_CALL_NOT_FOUND: dict[int | str, dict[str, object]] = {
    404: {"model": ErrorDetail, "description": "No such call for the acting user"}
}
_BEFORE_UNREADABLE = "The before value cannot be read."


def get_call_log(request: Request) -> SqlCallLogStore:
    return cast(SqlCallLogStore, request.app.state.call_log)


def get_eval_store(request: Request) -> SqlEvalStore:
    return cast(SqlEvalStore, request.app.state.eval_store)


def encode_before(started_at: str, call_id: str) -> str:
    """A cursor for the row that ended a page. Opaque to the client."""
    raw = json.dumps([started_at, call_id], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_before(value: str) -> ListCursor | None:
    """The position in a cursor of the form `encode_before` issues.

    None when the value is not that form. A position the log no longer has
    is still this form: a row may have been deleted between pages.
    """
    if value == "" or any(character.isspace() for character in value):
        return None
    padded = value + "=" * (-len(value) % 4)
    try:
        loaded = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except ValueError, UnicodeError:
        return None
    if (
        not isinstance(loaded, list)
        or len(loaded) != 2
        or not isinstance(loaded[0], str)
        or not isinstance(loaded[1], str)
        or loaded[0] == ""
        or loaded[1] == ""
    ):
        return None
    try:
        datetime.fromisoformat(loaded[0])
    except ValueError:
        return None
    return ListCursor(started_at=loaded[0], call_id=loaded[1])


@router.get("", response_model=CallPage, responses=_BAD_BEFORE)
async def list_calls(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlCallLogStore, Depends(get_call_log)],
    run_id: Annotated[
        str | None,
        Query(
            description=(
                "Keep calls with this run id. Omit it to leave the run unconstrained."
            )
        ),
    ] = None,
    thread_id: Annotated[
        str | None,
        Query(
            description=(
                "Keep calls on this conversation thread. Omit it to leave the thread "
                "unconstrained."
            )
        ),
    ] = None,
    workflow_run_id: Annotated[
        str | None,
        Query(
            description=(
                "Keep calls from this workflow run. Omit it to leave the workflow run "
                "unconstrained."
            )
        ),
    ] = None,
    story_id: Annotated[
        str | None,
        Query(
            description=(
                "Keep calls for this story. Omit it to leave the story unconstrained."
            )
        ),
    ] = None,
    workflow: Annotated[
        str | None,
        Query(
            description=(
                "Keep calls from this workflow. Omit it to leave the workflow "
                "unconstrained."
            )
        ),
    ] = None,
    node_id: Annotated[
        str | None,
        Query(
            description=(
                "Keep calls from this node. Omit it to leave the node unconstrained."
            )
        ),
    ] = None,
    config_id: Annotated[
        str | None,
        Query(
            description=(
                "Keep calls that used this config. Omit it to leave the config "
                "unconstrained."
            )
        ),
    ] = None,
    kind: Annotated[
        Literal["model_call", "tool_call"] | None,
        Query(
            description=(
                "model_call or tool_call. Omit it to return both. Any other value is "
                "rejected."
            )
        ),
    ] = None,
    parent_call_id: Annotated[
        str | None,
        Query(
            description=(
                "Keep tool calls requested by this model call. Omit it to leave "
                "the parent unconstrained."
            )
        ),
    ] = None,
    limit: Annotated[
        int,
        Query(
            ge=1,
            le=_MAX_LIMIT,
            description=(
                "How many summaries to return. 100 when omitted. At least 1 and at "
                "most "
                "500."
            ),
        ),
    ] = _DEFAULT_LIMIT,
    before: Annotated[
        str | None,
        Query(
            description=(
                "The next_before value from the previous page. Omit it to read "
                "the newest page. A value this service cannot read is rejected."
            )
        ),
    ] = None,
) -> CallPage:
    cursor: ListCursor | None = None
    if before is not None:
        cursor = decode_before(before)
        if cursor is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=_BEFORE_UNREADABLE
            )
    filters = CallLogFilters(
        run_id=run_id,
        thread_id=thread_id,
        workflow_run_id=workflow_run_id,
        story_id=story_id,
        workflow=workflow,
        node_id=node_id,
        config_id=config_id,
        kind=kind,
        parent_call_id=parent_call_id,
    )
    liveness = await read_liveness(store)
    found = await store.alist(
        user_id, filters, limit=limit + _PAGE_PROBE, before=cursor
    )
    page = found[:limit]
    next_before = None
    if len(found) > limit:
        last = page[-1]
        next_before = encode_before(last.started_at, last.call_id)
    return CallPage(
        calls=[
            call_summary(
                record,
                interrupted=liveness.interrupted(record.status, record.instance_id),
                tokens=tokens_for(record),
            )
            for record in page
        ],
        next_before=next_before,
    )


@router.get("/{call_id}", response_model=CallRecordView, responses=_CALL_NOT_FOUND)
async def get_call(
    call_id: CallId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlCallLogStore, Depends(get_call_log)],
) -> CallRecordView:
    record = await store.aget(user_id, call_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Call not found."
        )
    liveness = await read_liveness(store)
    return call_view(
        record,
        interrupted=liveness.interrupted(record.status, record.instance_id),
        tokens=tokens_for(record),
    )


@router.delete("", response_model=CallsDeleted)
async def delete_calls(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlCallLogStore, Depends(get_call_log)],
    evals: Annotated[SqlEvalStore, Depends(get_eval_store)],
) -> CallsDeleted:
    """The acting user's uncited records. A live running call is kept."""
    liveness = await read_liveness(store)
    deleted = await delete_uncited(
        store,
        cited=await evals.cited_call_ids(user_id),
        user_id=user_id,
        live_instance_ids=liveness.live,
    )
    return CallsDeleted(deleted=deleted)
