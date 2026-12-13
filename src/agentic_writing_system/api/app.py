"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI

from agentic_writing_system.agents.binding import ChatModelFactory, ModelBindings
from agentic_writing_system.api.calls import router as calls_router
from agentic_writing_system.api.configs import router as configs_router
from agentic_writing_system.api.errors import register_error_handlers
from agentic_writing_system.api.frontend import frontend_route
from agentic_writing_system.api.key import router as key_router
from agentic_writing_system.api.models import router as models_router
from agentic_writing_system.api.stories import router as stories_router
from agentic_writing_system.api.users import LocalUserResolver
from agentic_writing_system.call_log.heartbeat import Heartbeat
from agentic_writing_system.call_log.instance import new_instance_id
from agentic_writing_system.call_log.retention import Retention
from agentic_writing_system.model_configuration.catalog import ModelCatalog
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.checkpointer import open_checkpointer
from agentic_writing_system.stores.engine import create_app_engine, create_sqlite_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.sql_conversation_store import SqlConversationStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.sql_turn_store import SqlTurnStore
from agentic_writing_system.stores.users import (
    EVAL_USER_ID,
    LOCAL_USER_ID,
    SqlUserStore,
)
from agentic_writing_system.turns.buffer import TurnBuffers

logger = logging.getLogger(__name__)

_AUTOMATIC_422 = "#/components/schemas/HTTPValidationError"
# Long enough for a turn blocked in a model call to notice a stop at the
# next boundary. What is still running after this is cancelled and left
# `running`, which reads as interrupted once the heartbeat goes stale.
_SHUTDOWN_GRACE_SECONDS = 3.0
_HEARTBEAT_INTERVAL_SECONDS = 30.0
_RETENTION_INTERVAL_SECONDS = 86_400.0


class _App(FastAPI):
    """FastAPI, with an OpenAPI document that lists what this API sends.

    FastAPI adds a `422` validation response to every route that takes a
    parameter or a body, and has no setting to turn that off. This API answers a
    body the schema rejects with `400`, which the routes declare, so the entry is
    removed. A `422` a route declares itself, for a refusal, is kept.
    """

    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is not None:
            return self.openapi_schema
        document = super().openapi()
        for operations in document.get("paths", {}).values():
            for operation in operations.values():
                responses = operation.get("responses", {})
                content = responses.get("422", {}).get("content", {})
                schema = content.get("application/json", {}).get("schema", {})
                if schema.get("$ref") == _AUTOMATIC_422:
                    del responses["422"]
        schemas = document.get("components", {}).get("schemas", {})
        schemas.pop("HTTPValidationError", None)
        schemas.pop("ValidationError", None)
        return document


def _bindings(
    app: FastAPI,
    call_log: SqlCallLogStore,
    *,
    chat_model_factory: ChatModelFactory | None,
    retry_initial_delay: float,
) -> ModelBindings:
    kwargs: dict[str, Any] = {"retry_initial_delay": retry_initial_delay}
    if chat_model_factory is not None:
        kwargs["chat_model_factory"] = chat_model_factory
    return ModelBindings(
        app.state.config_store,
        app.state.secrets_store,
        call_log,
        app.state.instance_id,
        **kwargs,
    )


async def _shutdown_turns(app: FastAPI, grace_seconds: float) -> None:
    """Stop this instance's turns, then cancel whatever is still running.

    The heartbeat task is still beating. A turn that reaches a boundary
    writes `cancelled` with `ended_by` `stop`. A task cancelled after the
    grace does not write `error` or `success`: the row stays `running`.
    """
    turn_store = getattr(app.state, "turn_store", None)
    instance_id = getattr(app.state, "instance_id", None)
    if turn_store is not None and isinstance(instance_id, str):
        try:
            await turn_store.request_stop_for_instance(instance_id)
        except Exception:
            logger.exception("could not mark this instance's turns to stop")
    tasks: set[asyncio.Task[None]] = app.state.turn_tasks
    pending = [task for task in list(tasks) if not task.done()]
    if pending and grace_seconds > 0:
        await asyncio.wait(pending, timeout=grace_seconds)
    leftover = [task for task in list(tasks) if not task.done()]
    for task in leftover:
        task.cancel()
    if leftover:
        await asyncio.gather(*leftover, return_exceptions=True)


def create_app(
    settings: Settings | None = None,
    *,
    catalog_transport: httpx.AsyncBaseTransport | None = None,
    chat_model_factory: ChatModelFactory | None = None,
    retry_initial_delay: float = 1.0,
    buffer_grace_seconds: float = 30.0,
    heartbeat_interval_seconds: float = _HEARTBEAT_INTERVAL_SECONDS,
    retention_interval_seconds: float = _RETENTION_INTERVAL_SECONDS,
    shutdown_grace_seconds: float = _SHUTDOWN_GRACE_SECONDS,
) -> FastAPI:
    if settings is None:
        settings = Settings.from_env()
    if settings.install != "local":
        msg = (
            "This service is not configured as a local install "
            f"(WRITING_INSTALL={settings.install!r}). "
            "Only the local user resolver is available; refusing to start."
        )
        raise RuntimeError(msg)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app_settings: Settings = app.state.settings
        await asyncio.to_thread(run_migrations, app_settings)
        engine = create_app_engine(app_settings)
        secrets_engine = create_sqlite_engine(app_settings.secrets_db_path)
        call_log = SqlCallLogStore(app_settings.call_log_db_path)
        try:
            await SqlUserStore(engine).ensure_user(LOCAL_USER_ID)
            await SqlUserStore(engine).ensure_user(EVAL_USER_ID)
            app.state.engine = engine
            app.state.secrets_engine = secrets_engine
            app.state.story_store = SqlStoryStore(engine)
            app.state.config_store = SqlConfigStore(engine)
            app.state.secrets_store = SqlSecretsStore(secrets_engine)
            app.state.conversation_store = SqlConversationStore(engine)
            app.state.turn_store = SqlTurnStore(engine)
            app.state.eval_store = SqlEvalStore(engine)
            app.state.call_log = call_log
            app.state.instance_id = new_instance_id()
            app.state.bindings = _bindings(
                app,
                call_log,
                chat_model_factory=chat_model_factory,
                retry_initial_delay=retry_initial_delay,
            )
            app.state.catalog = ModelCatalog(transport=catalog_transport)
            app.state.user_resolver = LocalUserResolver()
            app.state.turn_tasks = set()
            app.state.turn_buffers = TurnBuffers(buffer_grace_seconds)
            heartbeat = Heartbeat(
                call_log,
                app.state.instance_id,
                interval=heartbeat_interval_seconds,
            )
            app.state.heartbeat = heartbeat
            heartbeat_task = asyncio.create_task(heartbeat.run(), name="heartbeat")
            app.state.heartbeat_task = heartbeat_task
            await heartbeat.started.wait()
            # After the first beat, so this process's heartbeat exists before
            # the pass deletes rows older than a day.
            retention = Retention(call_log, interval=retention_interval_seconds)
            app.state.retention = retention
            retention_task = asyncio.create_task(retention.run(), name="retention")
            app.state.retention_task = retention_task
            await retention.started.wait()
            async with open_checkpointer(app_settings.checkpoints_db_path) as saver:
                app.state.checkpointer = saver
                try:
                    yield
                finally:
                    await _shutdown_turns(app, shutdown_grace_seconds)
                    heartbeat_task.cancel()
                    retention_task.cancel()
                    await asyncio.gather(
                        heartbeat_task, retention_task, return_exceptions=True
                    )
                    await app.state.turn_buffers.aclose()
        finally:
            await call_log.aclose()
            turn_store = getattr(app.state, "turn_store", None)
            if turn_store is not None:
                turn_store.close()
            await engine.dispose()
            await secrets_engine.dispose()

    app = _App(
        title="Agentic Writing System",
        lifespan=lifespan,
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    register_error_handlers(app)
    # Imported here so loading the API package does not cycle through the
    # story tools, which import the API schemas.
    from agentic_writing_system.api.chat import router as chat_router
    from agentic_writing_system.api.evals import router as evals_router

    app.include_router(stories_router, prefix="/api")
    app.include_router(chat_router, prefix="/api")
    app.include_router(configs_router, prefix="/api")
    app.include_router(key_router, prefix="/api")
    app.include_router(models_router, prefix="/api")
    app.include_router(calls_router, prefix="/api")
    app.include_router(evals_router, prefix="/api")
    app.router.routes.append(frontend_route(settings.frontend_dir))
    return app
