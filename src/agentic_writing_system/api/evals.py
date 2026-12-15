"""Fixture and run endpoints.

A launch writes the run at `running` and does the work on a task. The stop
sets the run's flag and the current turn's stop. `interrupted` is derived
from the heartbeat and is not stored.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated, cast
from uuid import uuid4

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse

from agentic_writing_system.agents.binding import MissingApiKeyError
from agentic_writing_system.agents.narrative.agent import build_narrative_agent
from agentic_writing_system.api.errors import (
    BAD_REQUEST,
    NOT_FOUND,
    STORE_BUSY,
    ErrorDetail,
    ResponseDocs,
)
from agentic_writing_system.api.eval_schemas import (
    Comparison,
    FixtureDraft,
    FixtureList,
    FixtureVersions,
    HumanScore,
    LaunchRun,
    RunList,
    RunView,
    run_view,
)
from agentic_writing_system.api.users import current_user_id
from agentic_writing_system.call_log.heartbeat import Liveness, read_liveness
from agentic_writing_system.evaluations.chat_workflow import ChatWorkflow
from agentic_writing_system.evaluations.models import Fixture, Run, RunFilters, Score
from agentic_writing_system.evaluations.report import attach_side_usage
from agentic_writing_system.evaluations.runner import Runner
from agentic_writing_system.model_configuration.configs import UnknownConfigError
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.stores.turn_store import TurnStore
from agentic_writing_system.stores.users import EVAL_USER_ID

logger = logging.getLogger(__name__)

router = APIRouter(tags=["evaluations"], responses=STORE_BUSY)

FixtureId = Annotated[str, Path(description="The fixture id.")]
FixtureVersion = Annotated[int, Path(description="The fixture version.")]
EvalId = Annotated[str, Path(description="The run id.")]

_NO_KEY = "No OpenRouter API key is set."
_REFUSED: ResponseDocs = {
    422: {"model": ErrorDetail, "description": "The launch was refused."}
}
_NOT_FINISHED: ResponseDocs = {
    409: {"model": ErrorDetail, "description": "The run has not finished."}
}
_FIXTURE_NOT_FOUND = ErrorDetail(detail="Fixture not found").model_dump()
_RUN_NOT_FOUND = ErrorDetail(detail="Run not found").model_dump()


def get_eval_store(request: Request) -> SqlEvalStore:
    return cast(SqlEvalStore, request.app.state.eval_store)


def get_call_log(request: Request) -> SqlCallLogStore:
    return cast(SqlCallLogStore, request.app.state.call_log)


def get_turn_store(request: Request) -> TurnStore:
    return cast(TurnStore, request.app.state.turn_store)


async def _liveness(request: Request) -> Liveness:
    call_log = get_call_log(request)
    return await read_liveness(call_log)


def _runner(request: Request, user_id: str) -> Runner:
    app = request.app
    workflow = ChatWorkflow(
        story_store=app.state.story_store,
        turns=app.state.turn_store,
        bindings=app.state.bindings,
        checkpointer=app.state.checkpointer,
        secrets=app.state.secrets_store,
        buffers=app.state.turn_buffers,
        instance_id=app.state.instance_id,
        user_id=user_id,
    )
    narrative = ChatWorkflow(
        story_store=app.state.story_store,
        turns=app.state.turn_store,
        bindings=app.state.bindings,
        checkpointer=app.state.checkpointer,
        secrets=app.state.secrets_store,
        buffers=app.state.turn_buffers,
        instance_id=app.state.instance_id,
        user_id=user_id,
        node_id="narrative",
        workflow="narrative",
        build_agent=build_narrative_agent,
    )

    async def drop_thread(thread_id: str) -> None:
        await app.state.checkpointer.adelete_thread(thread_id)

    return Runner(
        store=app.state.eval_store,
        stories=app.state.story_store,
        conversations=app.state.conversation_store,
        call_log=app.state.call_log,
        bindings=app.state.bindings,
        send=workflow.send,
        send_narrative=narrative.send,
        turns=app.state.turn_store,
        secrets=app.state.secrets_store,
        instance_id=app.state.instance_id,
        user_id=user_id,
        discard_thread=drop_thread,
    )


def _view(run: Run, liveness: Liveness) -> RunView:
    return run_view(run, interrupted=liveness.interrupted(run.status, run.instance_id))


def _refused(detail: str) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": detail})


@router.get("/fixtures", response_model=FixtureList)
async def list_fixtures(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
) -> FixtureList:
    return FixtureList(fixtures=await store.list_fixtures(user_id))


@router.get(
    "/fixtures/{fixture_id}",
    response_model=FixtureVersions,
    responses=NOT_FOUND,
)
async def get_fixture(
    fixture_id: FixtureId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
) -> FixtureVersions | JSONResponse:
    versions = [
        fixture
        for fixture in await store.list_fixtures(user_id)
        if fixture.fixture_id == fixture_id
    ]
    if not versions:
        return JSONResponse(status_code=404, content=_FIXTURE_NOT_FOUND)
    return FixtureVersions(versions=versions)


@router.put(
    "/fixtures/{fixture_id}",
    response_model=FixtureVersions,
    responses=BAD_REQUEST,
)
async def put_fixture(
    fixture_id: FixtureId,
    draft: FixtureDraft,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
) -> FixtureVersions:
    await store.put_fixture(user_id, fixture_id, draft)
    versions = [
        fixture
        for fixture in await store.list_fixtures(user_id)
        if fixture.fixture_id == fixture_id
    ]
    return FixtureVersions(versions=versions)


@router.post(
    "/runs",
    status_code=201,
    response_model=RunView,
    responses={**BAD_REQUEST, **NOT_FOUND, **_REFUSED},
)
async def launch_run(
    body: LaunchRun,
    request: Request,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
    liveness: Annotated[Liveness, Depends(_liveness)],
) -> RunView | JSONResponse:
    fixture = await store.get_fixture(user_id, body.fixture_id, body.fixture_version)
    if fixture is None:
        return JSONResponse(status_code=404, content=_FIXTURE_NOT_FOUND)
    if body.workflow != fixture.workflow:
        return _refused(
            f"This fixture's workflow is {fixture.workflow}, not {body.workflow}."
        )
    runner = _runner(request, user_id)
    try:
        run = await runner.begin(
            fixture,
            config_id=body.config_id,
            judge_config_ids=body.judge_config_ids or None,
            probe_config_ids=body.probe_config_ids or None,
        )
    except MissingApiKeyError:
        return _refused(_NO_KEY)
    except UnknownConfigError as exc:
        return _refused(str(exc))
    except ValueError as exc:
        return _refused(str(exc))
    task = asyncio.create_task(
        _complete(runner, run, fixture, body),
        name=f"eval-{run.eval_id}",
    )
    tasks: set[asyncio.Task[None]] = request.app.state.turn_tasks
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return _view(run, liveness)


@router.get("/runs", response_model=RunList, responses=BAD_REQUEST)
async def list_runs(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
    liveness: Annotated[Liveness, Depends(_liveness)],
    fixture_id: Annotated[
        str | None, Query(description="Only runs of this fixture.")
    ] = None,
    fixture_version: Annotated[
        int | None, Query(description="Only runs of this fixture version.")
    ] = None,
    workflow_version: Annotated[
        str | None, Query(description="Only runs of this workflow version.")
    ] = None,
    model: Annotated[
        str | None, Query(description="Only runs of this writer model.")
    ] = None,
) -> RunList:
    runs = await store.list_runs(
        user_id,
        RunFilters(
            fixture_id=fixture_id,
            fixture_version=fixture_version,
            workflow_version=workflow_version,
            model=model,
        ),
    )
    return RunList(runs=[_view(run, liveness) for run in runs])


@router.get("/runs/{eval_id}", response_model=RunView, responses=NOT_FOUND)
async def get_run(
    eval_id: EvalId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
    liveness: Annotated[Liveness, Depends(_liveness)],
) -> RunView | JSONResponse:
    run = await store.get_run(user_id, eval_id)
    if run is None:
        return JSONResponse(status_code=404, content=_RUN_NOT_FOUND)
    return _view(run, liveness)


@router.post("/runs/{eval_id}/stop", response_model=RunView, responses=NOT_FOUND)
async def stop_run(
    eval_id: EvalId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
    turns: Annotated[TurnStore, Depends(get_turn_store)],
    liveness: Annotated[Liveness, Depends(_liveness)],
) -> RunView | JSONResponse:
    run = await store.request_stop(user_id, eval_id)
    if run is None:
        return JSONResponse(status_code=404, content=_RUN_NOT_FOUND)
    if run.workflow == "scene":
        story_turns = await turns.list_story_turns(
            EVAL_USER_ID, run.story_id, workflow="scene"
        )
    else:
        story_turns = await turns.list_turns(EVAL_USER_ID, run.thread_id)
    for turn in story_turns:
        if turn.status == "running":
            await turns.request_stop(EVAL_USER_ID, turn.turn_id)
    return _view(run, liveness)


@router.post(
    "/runs/{eval_id}/scores",
    response_model=RunView,
    responses={**BAD_REQUEST, **NOT_FOUND, **_NOT_FINISHED},
)
async def add_human_score(
    eval_id: EvalId,
    body: HumanScore,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
    liveness: Annotated[Liveness, Depends(_liveness)],
) -> RunView | JSONResponse:
    current = await store.get_run(user_id, eval_id)
    if current is None:
        return JSONResponse(status_code=404, content=_RUN_NOT_FOUND)
    if current.status == "running":
        return JSONResponse(
            status_code=409,
            content={"detail": "The run has not finished."},
        )
    score = Score(
        score_id=str(uuid4()),
        target=body.target,
        dimension=body.dimension,
        rubric_id=body.rubric_id,
        rubric_version=body.rubric_version,
        value=body.value,
        source="human",
        note=body.note,
    )
    stored = await store.add_score(user_id, eval_id, score)
    if stored is None:
        return JSONResponse(status_code=404, content=_RUN_NOT_FOUND)
    return _view(stored, liveness)


@router.get(
    "/fixtures/{fixture_id}/versions/{version}/comparison",
    response_model=Comparison,
    responses={**BAD_REQUEST, **NOT_FOUND},
)
async def compare_fixture(
    fixture_id: FixtureId,
    version: FixtureVersion,
    request: Request,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
    call_log: Annotated[SqlCallLogStore, Depends(get_call_log)],
) -> Comparison | JSONResponse:
    fixture = await store.get_fixture(user_id, fixture_id, version)
    if fixture is None:
        return JSONResponse(status_code=404, content=_FIXTURE_NOT_FOUND)
    runs = await store.list_runs(
        user_id,
        RunFilters(fixture_id=fixture_id, fixture_version=version),
    )
    if not runs:
        return Comparison(fixture_id=fixture_id, fixture_version=version, runs=[])
    comparison = await attach_side_usage(call_log, user_id, runs)
    liveness = await _liveness(request)
    marked = []
    for run, view in zip(runs, comparison.runs, strict=True):
        marked.append(
            view.model_copy(
                update={
                    "interrupted": liveness.interrupted(run.status, run.instance_id)
                }
            )
        )
    return comparison.model_copy(update={"runs": marked})


async def _complete(
    runner: Runner,
    run: Run,
    fixture: Fixture,
    body: LaunchRun,
) -> None:
    try:
        await runner.complete(
            run,
            fixture,
            config_id=body.config_id,
            judge_config_ids=body.judge_config_ids or None,
            probe_config_ids=body.probe_config_ids or None,
        )
    except asyncio.CancelledError:
        await runner.abandon(run, status="cancelled", error="")
        raise
    except Exception as exc:
        logger.exception("evaluation run %s failed", run.eval_id)
        await runner.abandon(run, status="error", error=str(exc))
    finally:
        await runner.discard(run.story_id, run.thread_id)
