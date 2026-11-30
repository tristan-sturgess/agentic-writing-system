"""CLI entry: the local server, the OpenAPI document, and one model call."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from uuid import uuid4

import uvicorn
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig

from agentic_writing_system.agents.binding import (
    ChatModelFactory,
    MissingApiKeyError,
    ModelBindings,
    openrouter_chat_model,
)
from agentic_writing_system.api.app import create_app
from agentic_writing_system.call_log.instance import new_instance_id
from agentic_writing_system.call_log.records import CallLogFilters, CallRecords
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.engine import create_app_engine, create_sqlite_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.users import LOCAL_USER_ID, SqlUserStore

_DEFAULT_SYSTEM = "You are a helpful assistant."
_KEY_MESSAGE = "An API key must be set on the Settings screen or with PUT /api/key."


def main(
    argv: Sequence[str] | None = None,
    *,
    chat_model_factory: ChatModelFactory = openrouter_chat_model,
) -> None:
    """Run a command. `chat_model_factory` is the test seam for `call`."""
    parser = argparse.ArgumentParser(prog="agentic_writing_system")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="Run the API locally")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    sub.add_parser(
        "openapi",
        help="Print the API's OpenAPI document, which the frontend's types come from",
    )
    call = sub.add_parser("call", help="Make one model call and print its record")
    call.add_argument("prompt")
    call.add_argument("--node", default="chat")
    call.add_argument("--system", default=_DEFAULT_SYSTEM)
    args = parser.parse_args(argv)
    settings = replace(Settings.from_env(), install="local")
    if args.command == "serve":
        uvicorn.run(create_app(settings), host=args.host, port=args.port)
    elif args.command == "openapi":
        # The app is built and not started, so this opens no database.
        _emit(json.dumps(create_app(settings).openapi(), indent=2))
    elif args.command == "call":
        try:
            records, reply, failure = asyncio.run(
                _run_call(
                    settings,
                    prompt=args.prompt,
                    node_id=args.node,
                    system=args.system,
                    chat_model_factory=chat_model_factory,
                )
            )
        except MissingApiKeyError:
            _emit(_KEY_MESSAGE)
            raise SystemExit(1) from None
        _emit(
            json.dumps(
                [record.model_dump(mode="json") for record in records],
                indent=2,
                ensure_ascii=False,
            )
        )
        _emit("")
        if failure is not None:
            _emit(f"The call failed. {failure}")
            raise SystemExit(1)
        _emit(reply)


async def _run_call(
    settings: Settings,
    *,
    prompt: str,
    node_id: str,
    system: str,
    chat_model_factory: ChatModelFactory,
) -> tuple[CallRecords, str, str | None]:
    """The run's records, oldest first, the reply, and the failure if it failed.

    A call that fails still has a record, and the record is what this command
    is for, so the failure is returned beside it instead of raised.
    """
    await asyncio.to_thread(run_migrations, settings)
    app_engine = create_app_engine(settings)
    secrets_engine = create_sqlite_engine(settings.secrets_db_path)
    call_log = SqlCallLogStore(settings.call_log_db_path)
    try:
        await SqlUserStore(app_engine).ensure_user(LOCAL_USER_ID)
        bindings = ModelBindings(
            SqlConfigStore(app_engine),
            SqlSecretsStore(secrets_engine),
            call_log,
            new_instance_id(),
            chat_model_factory=chat_model_factory,
        )
        binding = await bindings.resolve(LOCAL_USER_ID, node_id)
        agent = binding.build_agent(base_prompt=system)
        run_id = uuid4()
        config: RunnableConfig = {"run_id": run_id}
        reply = ""
        failure: str | None = None
        try:
            result = await agent.ainvoke(
                {"messages": [HumanMessage(content=prompt)]},
                context=binding.context(workflow="command"),
                config=config,
            )
            reply = _reply_text(result)
        except Exception as exc:  # noqa: BLE001 - any failure is reported, not raised
            failure = f"{type(exc).__name__}: {exc}"
        # LangGraph records str(run_id), including the dashes of a UUID.
        records = await call_log.alist(
            LOCAL_USER_ID, CallLogFilters(run_id=str(run_id))
        )
        records.reverse()
        return records, reply, failure
    finally:
        await app_engine.dispose()
        await secrets_engine.dispose()


def _reply_text(result: object) -> str:
    if not isinstance(result, dict):
        return ""
    messages = result.get("messages")
    if not isinstance(messages, list):
        return ""
    for message in reversed(messages):
        if isinstance(message, AIMessage):
            return message.text
    return ""


def _emit(text: str) -> None:
    """Write text, and do not raise when the console cannot encode it.

    A Windows console may be cp1252. Writing the characters and, if that
    raises, the UTF-8 bytes, keeps the command from crashing on the reply.
    """
    line = text + "\n"
    try:
        sys.stdout.write(line)
        sys.stdout.flush()
    except UnicodeEncodeError:
        buffer = getattr(sys.stdout, "buffer", None)
        if buffer is None:
            sys.stdout.write(line.encode("ascii", errors="replace").decode("ascii"))
            sys.stdout.flush()
            return
        buffer.write(line.encode("utf-8", errors="replace"))
        buffer.flush()


if __name__ == "__main__":
    main()
