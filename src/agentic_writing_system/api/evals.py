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
from fastapi.responses import JSONResponse, Response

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
    AddMember,
    BaseCommit,
    BatchView,
    Comparison,
    CreateSet,
    ExportUsage,
    FixtureDraft,
    FixtureList,
    FixtureSet,
    FixtureSetList,
    FixtureVersions,
    HistorySeries,
    HumanScore,
    LaunchBatch,
    LaunchRun,
    RenameSet,
    RunExport,
    RunList,
    RunView,
    batch_view,
    run_view,
)
from agentic_writing_system.api.users import current_user_id
from agentic_writing_system.call_log.heartbeat import Liveness, read_liveness
from agentic_writing_system.evaluations.base_commit import service_base_commit
from agentic_writing_system.evaluations.chat_workflow import ChatWorkflow
from agentic_writing_system.evaluations.history import history_points
from agentic_writing_system.evaluations.models import Fixture, Run, RunFilters, Score
from agentic_writing_system.evaluations.report import attach_side_usage, side_steps
from agentic_writing_system.evaluations.runner import Runner, scene_config_refusal
from agentic_writing_system.model_configuration.configs import UnknownConfigError
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_eval_store import (
    BatchAlreadyRunningError,
    MemberAlreadyPresentError,
    SqlEvalStore,
    UnknownFixtureError,
)
from agentic_writing_system.stores.turn_store import TurnStore
from agentic_writing_system.stores.users import EVAL_USER_ID

logger = logging.getLogger(__name__)

router = APIRouter(tags=["evaluations"], responses=STORE_BUSY)

FixtureId = Annotated[str, Path(description="The fixture id.")]
FixtureVersion = Annotated[int, Path(description="The fixture version.")]
EvalId = Annotated[str, Path(description="The run id.")]
SetId = Annotated[str, Path(description="The set id.")]

_NO_KEY = "No OpenRouter API key is set."
_REFUSED: ResponseDocs = {
    422: {"model": ErrorDetail, "description": "The launch was refused."}
}
_NOT_FINISHED: ResponseDocs = {
    409: {"model": ErrorDetail, "description": "The run has not finished."}
}
_FIXTURE_NOT_FOUND = ErrorDetail(detail="Fixture not found").model_dump()
_RUN_NOT_FOUND = ErrorDetail(detail="Run not found").model_dump()
_SET_NOT_FOUND = ErrorDetail(detail="Set not found").model_dump()
_NOT_A_MEMBER = ErrorDetail(detail="That fixture is not in this set.").model_dump()
_EMPTY_SET = "This set has no fixtures."
_NO_FIXTURES = "There are no fixtures to run."
_BATCH_RUNNING = "A batch is already running."
_ALREADY_MEMBER = "This fixture is already in the set."
_WORKFLOWS = frozenset({"chat", "narrative", "scene"})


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


def _conflict(detail: str) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": detail})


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


@router.get("/sets", response_model=FixtureSetList)
async def list_sets(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
) -> FixtureSetList:
    return FixtureSetList(sets=await store.list_sets(user_id))


@router.post(
    "/sets",
    status_code=201,
    response_model=FixtureSet,
    responses=BAD_REQUEST,
)
async def create_set(
    body: CreateSet,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
) -> FixtureSet:
    return await store.create_set(user_id, body.title, body.note)


@router.put(
    "/sets/{set_id}",
    response_model=FixtureSet,
    responses={**BAD_REQUEST, **NOT_FOUND},
)
async def rename_set(
    set_id: SetId,
    body: RenameSet,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
) -> FixtureSet | JSONResponse:
    renamed = await store.rename_set(user_id, set_id, body.title, body.note)
    if renamed is None:
        return JSONResponse(status_code=404, content=_SET_NOT_FOUND)
    return renamed


@router.delete("/sets/{set_id}", status_code=204, responses=NOT_FOUND)
async def delete_set(
    set_id: SetId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
) -> Response:
    deleted = await store.delete_set(user_id, set_id)
    if not deleted:
        return JSONResponse(status_code=404, content=_SET_NOT_FOUND)
    return Response(status_code=204)


@router.post(
    "/sets/{set_id}/fixtures",
    response_model=FixtureSet,
    responses={
        **BAD_REQUEST,
        **NOT_FOUND,
        409: {
            "model": ErrorDetail,
            "description": "That fixture is already in the set.",
        },
    },
)
async def add_set_member(
    set_id: SetId,
    body: AddMember,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
) -> FixtureSet | JSONResponse:
    try:
        updated = await store.add_member(user_id, set_id, body.fixture_id)
    except UnknownFixtureError:
        return JSONResponse(status_code=404, content=_FIXTURE_NOT_FOUND)
    except MemberAlreadyPresentError:
        return _conflict(_ALREADY_MEMBER)
    if updated is None:
        return JSONResponse(status_code=404, content=_SET_NOT_FOUND)
    return updated


@router.delete(
    "/sets/{set_id}/fixtures/{fixture_id}",
    response_model=FixtureSet,
    responses=NOT_FOUND,
)
async def remove_set_member(
    set_id: SetId,
    fixture_id: FixtureId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
) -> FixtureSet | JSONResponse:
    owned = await store.get_set(user_id, set_id)
    if owned is None:
        return JSONResponse(status_code=404, content=_SET_NOT_FOUND)
    updated = await store.remove_member(user_id, set_id, fixture_id)
    if updated is None:
        return JSONResponse(status_code=404, content=_NOT_A_MEMBER)
    return updated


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
    refusal = scene_config_refusal(
        fixture.workflow,
        outline_config_id=body.outline_config_id,
        critique_config_id=body.critique_config_id,
        rewrite_config_id=body.rewrite_config_id,
    )
    if refusal is not None:
        return _refused(refusal)
    runner = _runner(request, user_id)
    try:
        run = await runner.begin(
            fixture,
            config_id=body.config_id,
            judge_config_ids=body.judge_config_ids or None,
            probe_config_ids=body.probe_config_ids or None,
            comment=body.comment,
            base_commit=body.base_commit,
            outline_config_id=body.outline_config_id,
            critique_config_id=body.critique_config_id,
            rewrite_config_id=body.rewrite_config_id,
        )
    except MissingApiKeyError:
        return _refused(_NO_KEY)
    except UnknownConfigError as exc:
        return _refused(str(exc))
    except ValueError as exc:
        return _refused(str(exc))
    task = asyncio.create_task(
        _complete(
            runner,
            run,
            fixture,
            config_id=body.config_id,
            judge_config_ids=body.judge_config_ids or None,
            probe_config_ids=body.probe_config_ids or None,
            outline_config_id=body.outline_config_id,
            critique_config_id=body.critique_config_id,
            rewrite_config_id=body.rewrite_config_id,
        ),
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


@router.post(
    "/runs/batch",
    status_code=201,
    response_model=BatchView,
    responses={
        **BAD_REQUEST,
        **NOT_FOUND,
        **_REFUSED,
        409: {"model": ErrorDetail, "description": "A batch is already running."},
    },
)
async def launch_batch(
    body: LaunchBatch,
    request: Request,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
    liveness: Annotated[Liveness, Depends(_liveness)],
) -> BatchView | JSONResponse:
    if body.set_id:
        owned = await store.get_set(user_id, body.set_id)
        if owned is None:
            return JSONResponse(status_code=404, content=_SET_NOT_FOUND)
        fixture_ids = [member.fixture_id for member in owned.members]
        if not fixture_ids:
            return _refused(_EMPTY_SET)
        set_id = owned.set_id
    else:
        fixture_ids = sorted(
            {fixture.fixture_id for fixture in await store.list_fixtures(user_id)}
        )
        if not fixture_ids:
            return _refused(_NO_FIXTURES)
        set_id = ""
    loaded: list[Fixture] = []
    for fixture_id in fixture_ids:
        fixture = await store.get_fixture(user_id, fixture_id)
        if fixture is None:
            return JSONResponse(status_code=404, content=_FIXTURE_NOT_FOUND)
        if fixture.workflow not in _WORKFLOWS:
            return _refused(
                f"No workflow adapter is registered for {fixture.workflow}."
            )
        loaded.append(fixture)
    scene_refusal = scene_config_refusal(
        "scene" if all(item.workflow == "scene" for item in loaded) else "chat",
        outline_config_id=body.outline_config_id,
        critique_config_id=body.critique_config_id,
        rewrite_config_id=body.rewrite_config_id,
    )
    if scene_refusal is not None:
        return _refused(scene_refusal)
    try:
        batch = await store.start_batch(
            user_id,
            fixture_ids=fixture_ids,
            set_id=set_id,
            comment=body.comment,
            base_commit=body.base_commit,
            config_id=body.config_id or "",
            judge_config_ids=list(body.judge_config_ids),
            probe_config_ids=list(body.probe_config_ids),
            outline_config_id=body.outline_config_id or "",
            critique_config_id=body.critique_config_id or "",
            rewrite_config_id=body.rewrite_config_id or "",
            instance_id=request.app.state.instance_id,
            live_instance_ids=liveness.live,
        )
    except BatchAlreadyRunningError:
        return _conflict(_BATCH_RUNNING)
    runner = _runner(request, user_id)
    try:
        run = await runner.begin(
            loaded[0],
            config_id=body.config_id,
            judge_config_ids=body.judge_config_ids or None,
            probe_config_ids=body.probe_config_ids or None,
            comment=body.comment,
            base_commit=body.base_commit,
            batch_id=batch.batch_id,
            outline_config_id=body.outline_config_id,
            critique_config_id=body.critique_config_id,
            rewrite_config_id=body.rewrite_config_id,
        )
    except MissingApiKeyError:
        await store.cancel_batch(user_id, batch.batch_id)
        return _refused(_NO_KEY)
    except UnknownConfigError as exc:
        await store.cancel_batch(user_id, batch.batch_id)
        return _refused(str(exc))
    except ValueError as exc:
        await store.cancel_batch(user_id, batch.batch_id)
        return _refused(str(exc))
    task = asyncio.create_task(
        _complete(
            runner,
            run,
            loaded[0],
            config_id=body.config_id,
            judge_config_ids=body.judge_config_ids or None,
            probe_config_ids=body.probe_config_ids or None,
            outline_config_id=body.outline_config_id,
            critique_config_id=body.critique_config_id,
            rewrite_config_id=body.rewrite_config_id,
        ),
        name=f"eval-{run.eval_id}",
    )
    tasks: set[asyncio.Task[None]] = request.app.state.turn_tasks
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return batch_view(batch)


@router.get("/runs/batch", response_model=BatchView | None)
async def get_running_batch(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
    liveness: Annotated[Liveness, Depends(_liveness)],
) -> BatchView | None:
    batch = await store.running_batch(user_id, liveness.live)
    if batch is None:
        return None
    return batch_view(batch)


@router.get("/runs/history", response_model=HistorySeries)
async def run_history(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
    fixture_id: Annotated[
        str | None, Query(description="Only runs of this fixture.")
    ] = None,
) -> HistorySeries:
    runs = await store.list_runs(user_id, RunFilters(fixture_id=fixture_id))
    return HistorySeries(points=history_points(runs))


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


@router.get(
    "/runs/{eval_id}/export",
    response_model=RunExport,
    responses=NOT_FOUND,
)
async def export_run(
    eval_id: EvalId,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SqlEvalStore, Depends(get_eval_store)],
    call_log: Annotated[SqlCallLogStore, Depends(get_call_log)],
) -> JSONResponse:
    run = await store.get_run(user_id, eval_id)
    if run is None:
        return JSONResponse(status_code=404, content=_RUN_NOT_FOUND)
    probe, judge = await side_steps(call_log, user_id, run)
    exported = RunExport(
        eval_id=run.eval_id,
        fixture_id=run.fixture_id,
        fixture_version=run.fixture_version,
        workflow=run.workflow,
        workflow_version=run.workflow_version,
        config_id=run.config_id,
        model=run.model,
        temperature=run.temperature,
        max_tokens=run.max_tokens,
        reasoning_effort=run.reasoning_effort,
        prefix_hash=run.prefix_hash,
        status=run.status,
        comment=run.comment,
        base_commit=run.base_commit,
        started_at=run.started_at,
        finished_at=run.finished_at,
        duration_ms=run.duration_ms,
        checks=list(run.checks),
        probes=list(run.probes),
        scores=list(run.scores),
        tool_summary=run.tool_summary,
        usage=ExportUsage(writer=run.usage, probe=probe, judge=judge),
    )
    return JSONResponse(
        content=exported.model_dump(mode="json"),
        headers={"Content-Disposition": f'attachment; filename="eval-{eval_id}.json"'},
    )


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


@router.get("/evaluations/base-commit", response_model=BaseCommit)
async def read_base_commit() -> BaseCommit:
    return BaseCommit(base_commit=service_base_commit())


async def _complete(
    runner: Runner,
    run: Run,
    fixture: Fixture,
    *,
    config_id: str | None,
    judge_config_ids: list[str] | None,
    probe_config_ids: list[str] | None,
    outline_config_id: str | None = None,
    critique_config_id: str | None = None,
    rewrite_config_id: str | None = None,
) -> None:
    try:
        await runner.complete(
            run,
            fixture,
            config_id=config_id,
            judge_config_ids=judge_config_ids,
            probe_config_ids=probe_config_ids,
            outline_config_id=outline_config_id,
            critique_config_id=critique_config_id,
            rewrite_config_id=rewrite_config_id,
        )
    except asyncio.CancelledError:
        await runner.abandon(run, status="cancelled", error="")
        raise
    except Exception as exc:
        logger.exception("evaluation run %s failed", run.eval_id)
        await runner.abandon(run, status="error", error=str(exc))
    finally:
        await runner.discard(run.story_id, run.thread_id)
