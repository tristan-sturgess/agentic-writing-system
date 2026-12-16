"""CLI entry: the server, one model call, the chats, a scene, and evals."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

import uvicorn
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphRecursionError
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from agentic_writing_system.agents.arc_chat import (
    NODE_ID,
    RECURSION_LIMIT,
    build_chat_agent,
    turn_config,
    turn_context,
)
from agentic_writing_system.agents.binding import (
    ChatModelFactory,
    MissingApiKeyError,
    ModelBindings,
    openrouter_chat_model,
)
from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.agents.narrative import (
    NODE_ID as NARRATIVE_NODE_ID,
)
from agentic_writing_system.agents.narrative import (
    build_narrative_agent,
)
from agentic_writing_system.agents.narrative import (
    turn_context as narrative_turn_context,
)
from agentic_writing_system.agents.scene import run_scene
from agentic_writing_system.agents.stop import TurnControl
from agentic_writing_system.agents.story_tools.history import history_summary
from agentic_writing_system.api.app import create_app
from agentic_writing_system.call_log.instance import new_instance_id
from agentic_writing_system.call_log.records import (
    CallLogFilters,
    CallRecords,
    ModelCallRecord,
    ToolCallRecord,
)
from agentic_writing_system.call_log.store import CallLogStore
from agentic_writing_system.evaluations.command import load_fixtures, run_fixture
from agentic_writing_system.evaluations.transfer import format_import, import_runs
from agentic_writing_system.model_configuration.configs import UnknownConfigError
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.checkpointer import open_checkpointer
from agentic_writing_system.stores.engine import create_app_engine, create_sqlite_engine
from agentic_writing_system.stores.migrate import run_migrations
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.sql_conversation_store import SqlConversationStore
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import StoryNotFoundError, StoryStore
from agentic_writing_system.stores.users import LOCAL_USER_ID, SqlUserStore

_DEFAULT_SYSTEM = "You are a helpful assistant."
_KEY_MESSAGE = "An API key must be set on the Settings screen or with PUT /api/key."
# How long the server waits for open connections before it cuts them.
_CONNECTION_GRACE_SECONDS = 3


def main(
    argv: Sequence[str] | None = None,
    *,
    chat_model_factory: ChatModelFactory = openrouter_chat_model,
    recursion_limit: int = RECURSION_LIMIT,
) -> None:
    """Run a command.

    `chat_model_factory` is the test seam for `call` and `chat`.
    `recursion_limit` is the test seam for a chat turn that must hit the
    limit quickly. The command itself uses ``RECURSION_LIMIT``.
    """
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
    chat = sub.add_parser("chat", help="Send one prompt to a story's arc-planning chat")
    chat.add_argument("story_id")
    chat.add_argument("prompt")
    chat.add_argument(
        "--new",
        action="store_true",
        help="Start a new conversation instead of continuing the latest one",
    )
    narrative = sub.add_parser(
        "narrative",
        help="Send one prompt to a story's narrative planner",
    )
    narrative.add_argument("story_id")
    narrative.add_argument("prompt")
    narrative.add_argument(
        "--new",
        action="store_true",
        help="Start a new conversation instead of continuing the latest one",
    )
    scene = sub.add_parser(
        "scene",
        help="Write one leaf's prose from its brief and print it",
    )
    scene.add_argument("story_id")
    scene.add_argument("unit_id")
    scene.add_argument(
        "--replace",
        action="store_true",
        help="Replace prose already on the unit",
    )
    evaluate = sub.add_parser("eval", help="Load fixtures or run one and print it")
    eval_sub = evaluate.add_subparsers(dest="eval_command", required=True)
    eval_sub.add_parser(
        "load",
        help="Load samples/evals and the suite sets into the application database",
    )
    eval_run = eval_sub.add_parser("run", help="Run a fixture and print the comparison")
    eval_run.add_argument("fixture_id")
    eval_run.add_argument("--version", type=int, default=None)
    eval_run.add_argument(
        "--config",
        action="append",
        default=[],
        help=(
            "Writer config id. Repeat for one run per config. "
            "Omitted uses the node's default."
        ),
    )
    eval_run.add_argument(
        "--outline-config",
        default=None,
        help="Scene outline config. Omitted uses the node's default.",
    )
    eval_run.add_argument(
        "--critique-config",
        default=None,
        help="Scene critique config. Omitted uses the node's default.",
    )
    eval_run.add_argument(
        "--rewrite-config",
        default=None,
        help="Scene rewrite config. Omitted uses the node's default.",
    )
    eval_run.add_argument("--judge-config", action="append", default=[])
    eval_run.add_argument("--probe-config", action="append", default=[])
    eval_run.add_argument(
        "--comment",
        default="",
        help="Text stored on the run. The service does not read a diff.",
    )
    eval_run.add_argument(
        "--base-commit",
        default="",
        help="Commit stored on the run. The string is stored as given.",
    )
    eval_run.add_argument(
        "--app-dir",
        default=None,
        help=(
            "Read the API key and the config document from this directory. "
            "They are not written. Fixtures, stories, runs, the call log, and "
            "checkpoints stay in the data directory."
        ),
    )
    eval_import = eval_sub.add_parser(
        "import",
        help="Copy finished runs from a scratch directory into an app data directory",
    )
    eval_import.add_argument(
        "--from",
        dest="source",
        required=True,
        help="Scratch data directory the runs were written to.",
    )
    eval_import.add_argument(
        "--into",
        dest="destination",
        required=True,
        help="Application data directory that should show the runs.",
    )
    args = parser.parse_args(argv)
    settings = replace(Settings.from_env(), install="local")
    if args.command == "serve":
        # An open event stream would hold the shutdown open, and the turns'
        # own grace starts only after the connections are gone.
        uvicorn.run(
            create_app(settings),
            host=args.host,
            port=args.port,
            timeout_graceful_shutdown=_CONNECTION_GRACE_SECONDS,
        )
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
    elif args.command in {"chat", "narrative"}:
        try:
            code = asyncio.run(
                _run_chat(
                    settings,
                    story_id=args.story_id,
                    prompt=args.prompt,
                    start_new=args.new,
                    chat_model_factory=chat_model_factory,
                    recursion_limit=recursion_limit,
                    workflow=args.command,
                )
            )
        except MissingApiKeyError:
            _emit(_KEY_MESSAGE)
            raise SystemExit(1) from None
        except StoryNotFoundError:
            _emit("Story not found")
            raise SystemExit(1) from None
        if code != 0:
            raise SystemExit(code)
    elif args.command == "scene":
        try:
            code = asyncio.run(
                _run_scene(
                    settings,
                    story_id=args.story_id,
                    unit_id=args.unit_id,
                    replace=args.replace,
                    chat_model_factory=chat_model_factory,
                )
            )
        except MissingApiKeyError:
            _emit(_KEY_MESSAGE)
            raise SystemExit(1) from None
        except StoryNotFoundError:
            _emit("Story not found")
            raise SystemExit(1) from None
        if code != 0:
            raise SystemExit(code)
    elif args.command == "eval":
        try:
            if args.eval_command == "load":
                text = asyncio.run(load_fixtures(settings))
            elif args.eval_command == "import":
                text = asyncio.run(
                    _import_runs(Path(args.source), Path(args.destination))
                )
            else:
                app_dir = Path(args.app_dir) if args.app_dir else None
                text = asyncio.run(
                    run_fixture(
                        settings,
                        fixture_id=args.fixture_id,
                        version=args.version,
                        config_ids=args.config,
                        judge_config_ids=args.judge_config,
                        probe_config_ids=args.probe_config,
                        outline_config_id=args.outline_config,
                        critique_config_id=args.critique_config,
                        rewrite_config_id=args.rewrite_config,
                        comment=args.comment,
                        base_commit=args.base_commit,
                        app_dir=app_dir,
                        chat_model_factory=chat_model_factory,
                    )
                )
        except MissingApiKeyError:
            _emit(_KEY_MESSAGE)
            raise SystemExit(1) from None
        except (ValueError, UnknownConfigError) as exc:
            _emit(str(exc))
            raise SystemExit(1) from None
        _emit(text)
        if text.startswith("No fixture") or text.startswith("No config"):
            raise SystemExit(1)


def _data_settings(path: Path) -> Settings:
    """Settings whose data directory is `path`. The rest comes from the environment."""
    data_dir = path if path.is_absolute() else Path.cwd() / path
    return replace(Settings.from_env(), data_dir=data_dir, install="local")


async def _import_runs(source: Path, destination: Path) -> str:
    counts = await import_runs(_data_settings(source), _data_settings(destination))
    return format_import(counts)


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


async def _run_chat(
    settings: Settings,
    *,
    story_id: str,
    prompt: str,
    start_new: bool,
    chat_model_factory: ChatModelFactory,
    recursion_limit: int,
    workflow: str = "chat",
) -> int:
    """Stream one chat turn and print what it did. Returns the exit code.

    A missing key and an unknown story are raised. A model call, a tool, or
    the recursion limit ends the turn here, after the commits that landed
    have been printed.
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
        node_id = NARRATIVE_NODE_ID if workflow == "narrative" else NODE_ID
        binding = await bindings.resolve(LOCAL_USER_ID, node_id)
        story_store = SqlStoryStore(app_engine)
        conversations = SqlConversationStore(app_engine)
        conversation = None
        if not start_new:
            conversation = await conversations.latest(
                LOCAL_USER_ID, story_id, workflow=workflow
            )
        if conversation is None:
            conversation = await conversations.create(
                LOCAL_USER_ID, story_id, workflow=workflow
            )
        run_id = uuid4()
        failure: str | None = None
        limited = False
        # The stop check closes the thread at the limit, so the stream returns.
        # GraphRecursionError is only the case where that close did not run.
        control = TurnControl(None, LOCAL_USER_ID)
        async with open_checkpointer(settings.checkpoints_db_path) as checkpointer:
            if workflow == "narrative":
                agent = build_narrative_agent(
                    binding, story_store, checkpointer, control
                )
                context = narrative_turn_context(binding, story_id=story_id)
            else:
                agent = build_chat_agent(binding, story_store, checkpointer, control)
                context = turn_context(binding, story_id=story_id)
            try:
                await _stream_turn(
                    agent,
                    prompt,
                    context=context,
                    config=turn_config(
                        thread_id=conversation.conversation_id,
                        run_id=run_id,
                        recursion_limit=recursion_limit,
                    ),
                )
            except GraphRecursionError:
                limited = True
            except Exception as exc:  # noqa: BLE001 - a turn reports any failure as one line
                failure = f"{type(exc).__name__}: {exc}"
        if control.ended_by == "recursion_limit":
            limited = True
        await _emit_closing(
            story_store,
            call_log,
            story_id=story_id,
            conversation_id=conversation.conversation_id,
            run_id=str(run_id),
            failure=failure,
            limited=limited,
        )
        if limited or failure is not None:
            return 1
        return 0
    finally:
        await app_engine.dispose()
        await secrets_engine.dispose()


async def _run_scene(
    settings: Settings,
    *,
    story_id: str,
    unit_id: str,
    replace: bool,
    chat_model_factory: ChatModelFactory,
) -> int:
    """Run the scene graph on one unit and print the prose. Returns the exit code.

    A missing key and an unknown story are raised. A unit that is not a leaf,
    a unit that already has prose when ``replace`` is false, and a draft that
    does not finish are printed and return 1. The unit is left unchanged when
    the draft does not finish.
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
        result = await run_scene(
            bindings,
            SqlStoryStore(app_engine),
            user_id=LOCAL_USER_ID,
            story_id=story_id,
            unit_id=unit_id,
            run_id=uuid4(),
            turn_id=str(uuid4()),
            replace=replace,
        )
        if result.status == "finished":
            _emit(result.prose)
            return 0
        _emit(result.message)
        return 1
    finally:
        await app_engine.dispose()
        await secrets_engine.dispose()


async def _stream_turn(
    agent: CompiledStateGraph[Any, AgentContext, Any, Any],
    prompt: str,
    *,
    context: AgentContext,
    config: RunnableConfig,
) -> None:
    """Print each tool call, each result, and the assistant text as they land.

    ``updates`` is one completed node at a time: the model call's message,
    then the tool batch. That is the moment a tool call's arguments are whole.
    """
    async for update in agent.astream(
        {"messages": [HumanMessage(content=prompt)]},
        context=context,
        config=config,
        stream_mode="updates",
    ):
        _emit_update(update)


def _emit_update(update: object) -> None:
    if isinstance(update, BaseMessage):
        _emit_message(update)
        return
    if isinstance(update, Command):
        _emit_update(update.update)
        return
    if isinstance(update, dict):
        messages = update.get("messages")
        if isinstance(messages, list):
            for message in messages:
                _emit_update(message)
            return
        for value in update.values():
            _emit_update(value)
        return
    if isinstance(update, list | tuple):
        for item in update:
            _emit_update(item)


def _emit_message(message: BaseMessage) -> None:
    # Chunks are not what this stream yields. A chunk is an AIMessage, so it
    # has to be skipped before that case or a partial call would print.
    if isinstance(message, AIMessageChunk):
        return
    if isinstance(message, AIMessage):
        # What the model said comes before the calls it made in that message.
        if message.text:
            _emit(message.text)
        for call in message.tool_calls:
            args = call.get("args", {})
            rendered = json.dumps(args, ensure_ascii=False, separators=(",", ":"))
            name = call.get("name", "")
            _emit(f"{name} {rendered}")
        return
    if isinstance(message, ToolMessage):
        content = message.content
        text = (
            content
            if isinstance(content, str)
            else json.dumps(content, ensure_ascii=False)
        )
        _emit(f"{message.status} {text}")


async def _emit_closing(
    story_store: StoryStore,
    call_log: CallLogStore,
    *,
    story_id: str,
    conversation_id: str,
    run_id: str,
    failure: str | None,
    limited: bool,
) -> None:
    """The records this turn changed, then where to find the turn."""
    _emit("")
    if limited:
        _emit("The recursion limit ended the turn.")
    elif failure is not None:
        _emit(f"The turn failed. {failure}")
    commits = await story_store.history(LOCAL_USER_ID, story_id)
    # Newest first from the store. Reverse so the lines follow the turn.
    turn = [commit for commit in commits if commit.run_id == run_id]
    summary = history_summary(
        turn,
        limit=max(len(turn), 1),
        record_id=None,
        thread_id=conversation_id,
    )
    for commit in reversed(summary.commits):
        for change in commit.changes:
            _emit(_change_line(change.operation, change.kind, change.id, change.text))
    _emit(f"conversation {conversation_id}")
    _emit(f"run {run_id}")
    records = await call_log.alist(LOCAL_USER_ID, CallLogFilters(run_id=run_id))
    _emit(_call_line(records))


def _change_line(operation: str, kind: str, record_id: str | None, text: str) -> str:
    ident = record_id if record_id is not None else "-"
    flat = " ".join(text.split())
    if flat:
        return f"{operation} {kind} {ident} {flat}"
    return f"{operation} {kind} {ident}"


def _call_line(records: CallRecords) -> str:
    model_calls = 0
    tool_calls = 0
    input_tokens = 0
    output_tokens = 0
    for record in records:
        if isinstance(record, ModelCallRecord):
            model_calls += 1
            usage = record.usage or {}
            input_tokens += _token_count(usage.get("input_tokens"))
            output_tokens += _token_count(usage.get("output_tokens"))
        elif isinstance(record, ToolCallRecord):
            tool_calls += 1
    return (
        f"{_counted(model_calls, 'model call', 'model calls')}, "
        f"{_counted(tool_calls, 'tool call', 'tool calls')}, "
        f"{_counted(input_tokens, 'input token', 'input tokens')}, "
        f"{_counted(output_tokens, 'output token', 'output tokens')}"
    )


def _counted(count: int, singular: str, plural: str) -> str:
    noun = singular if count == 1 else plural
    return f"{count} {noun}"


def _token_count(value: object) -> int:
    if isinstance(value, int):
        return value
    return 0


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
