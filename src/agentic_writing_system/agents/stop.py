"""Stop a turn between model calls, and close it before the recursion limit.

The chat graph always carries this middleware. A turn passes a control whose
reader is the turn store. A run with no turn passes a reader of none, and the
hook reads nothing: only the recursion close applies. The `call` command does
not use this middleware. A stop is a row read here, once per hook call, and
the answer is not cached. Ending the run is a jump to the end of the graph,
with a tool result for every tool call that will not run, so the thread stays
a valid message list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any, NotRequired, Protocol

from langchain.agents.middleware.types import (
    AgentMiddleware,
    AgentState,
    PrivateStateAttr,
    hook_config,
)
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.managed.is_last_step import RemainingStepsManager
from langgraph.runtime import Runtime

from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.stores.turn_store import EndedBy, Turn

# RemainingSteps during a node is how many nodes can still run after it.
# A node that runs while that number is 0 raises GraphRecursionError on the
# next tick even if it jumped to the end, so the node that ends the graph
# has to see at least 1.
#
# before_model, then the model, then after_model: after_model sees two less
# than before_model. before_model needs 3 so a model call that asks for
# nothing can still end.
#
# after_model, then the tool batch, then before_model, the model, and
# after_model again: the next after_model sees four less. This after_model
# needs 5 to run the tool batch and come back for a model call that can end.
MIN_REMAINING_BEFORE_MODEL = 3
MIN_REMAINING_FOR_TOOLS = 5

CANCELLED_BEFORE_TOOL = "The turn was cancelled before this tool ran."
RECURSION_BEFORE_TOOL = "The recursion limit ended the turn before this tool ran."
# The next turn writes this onto tool calls an earlier turn left unanswered.
# A tool can commit and the process die before the thread records its result.
RESULT_NOT_RECORDED = (
    "The turn was interrupted before this tool's result was recorded. "
    "The tool may have run. Read the story before writing again."
)


class StopState(AgentState[Any]):
    """Agent state plus the steps LangGraph still has left in this run.

    `PrivateStateAttr` keeps the managed value out of the input and output
    schemas. The manager has to be the last annotation or LangGraph reads it
    as a reducer.
    """

    remaining_steps: NotRequired[
        Annotated[int, PrivateStateAttr, RemainingStepsManager]
    ]


class TurnReader(Protocol):
    """The two reads the stop check makes. One call, one read, no cache."""

    async def get_turn(self, user_id: str, turn_id: str) -> Turn | None:
        """The turn row, when this user owns it."""
        ...

    def get_turn_sync(self, user_id: str, turn_id: str) -> Turn | None:
        """The same read for a sync hook."""
        ...


@dataclass
class TurnControl:
    """One turn's stop flag and the reason the run ended, if it ended early.

    `reader` is none when the run has no turn row. `turn_id` is set after the
    row exists and before the agent runs. `ended_by` stays empty when the run
    finishes on its own. The first reason wins, and a stop is checked before
    the recursion limit.
    """

    reader: TurnReader | None
    user_id: str
    turn_id: str | None = None
    ended_by: EndedBy | None = None

    def note(self, reason: EndedBy) -> None:
        """Record why the run is ending. A reason already recorded stays."""
        if self.ended_by is None:
            self.ended_by = reason

    def stopped_sync(self) -> bool:
        """Whether the row's `stop_requested_at` is set. Reads the row once."""
        return _stopped(self._read_sync())

    async def stopped(self) -> bool:
        """The async form of `stopped_sync`."""
        return _stopped(await self._read())

    def _read_sync(self) -> Turn | None:
        if self.reader is None or self.turn_id is None:
            return None
        return self.reader.get_turn_sync(self.user_id, self.turn_id)

    async def _read(self) -> Turn | None:
        if self.reader is None or self.turn_id is None:
            return None
        return await self.reader.get_turn(self.user_id, self.turn_id)


def _stopped(turn: Turn | None) -> bool:
    return turn is not None and turn.stop_requested_at is not None


class StopCheckMiddleware(AgentMiddleware[StopState, AgentContext, Any]):
    """Ends the run before a model call or a tool batch that should not start."""

    state_schema = StopState

    def __init__(self, control: TurnControl) -> None:
        super().__init__()
        self._control = control

    @hook_config(can_jump_to=["end"])
    def before_model(
        self, state: StopState, runtime: Runtime[AgentContext]
    ) -> dict[str, Any] | None:
        """End the run when a stop is set, or when a model call could not finish."""
        del runtime
        return self._before(state, self._control.stopped_sync())

    @hook_config(can_jump_to=["end"])
    async def abefore_model(
        self, state: StopState, runtime: Runtime[AgentContext]
    ) -> dict[str, Any] | None:
        """The async form of `before_model`."""
        del runtime
        return self._before(state, await self._control.stopped())

    @hook_config(can_jump_to=["end"])
    def after_model(
        self, state: StopState, runtime: Runtime[AgentContext]
    ) -> dict[str, Any] | None:
        """Cancel a tool batch a stop or the recursion limit will not allow."""
        del runtime
        return self._after(state, self._control.stopped_sync())

    @hook_config(can_jump_to=["end"])
    async def aafter_model(
        self, state: StopState, runtime: Runtime[AgentContext]
    ) -> dict[str, Any] | None:
        """The async form of `after_model`."""
        del runtime
        return self._after(state, await self._control.stopped())

    def _before(self, state: StopState, stopped: bool) -> dict[str, Any] | None:
        if stopped:
            self._control.note("stop")
            return _end(state, CANCELLED_BEFORE_TOOL)
        remaining = _remaining(state)
        if remaining is not None and remaining < MIN_REMAINING_BEFORE_MODEL:
            self._control.note("recursion_limit")
            return _end(state, RECURSION_BEFORE_TOOL)
        return None

    def _after(self, state: StopState, stopped: bool) -> dict[str, Any] | None:
        if not _pending_tool_calls(state["messages"]):
            return None
        if stopped:
            self._control.note("stop")
            return _end(state, CANCELLED_BEFORE_TOOL)
        remaining = _remaining(state)
        if remaining is not None and remaining < MIN_REMAINING_FOR_TOOLS:
            self._control.note("recursion_limit")
            return _end(state, RECURSION_BEFORE_TOOL)
        return None


def _remaining(state: StopState) -> int | None:
    value = state.get("remaining_steps")
    if isinstance(value, int):
        return value
    return None


def _end(state: StopState, sentence: str) -> dict[str, Any]:
    pending = _pending_tool_calls(state["messages"])
    update: dict[str, Any] = {"jump_to": "end"}
    if pending:
        update["messages"] = [_cancelled(call, sentence) for call in pending]
    return update


def _pending_tool_calls(messages: list[Any]) -> list[dict[str, Any]]:
    last_ai: AIMessage | None = None
    last_index = -1
    for index, message in enumerate(messages):
        if isinstance(message, AIMessage):
            last_ai = message
            last_index = index
    if last_ai is None:
        return []
    answered = {
        message.tool_call_id
        for message in messages[last_index + 1 :]
        if isinstance(message, ToolMessage)
    }
    pending: list[Any] = []
    for call in last_ai.tool_calls:
        call_id = call.get("id")
        if isinstance(call_id, str) and call_id not in answered:
            pending.append(call)
    return pending


def _cancelled(call: Any, sentence: str) -> ToolMessage:
    name = call.get("name")
    return ToolMessage(
        content=sentence,
        tool_call_id=str(call.get("id")),
        name=name if isinstance(name, str) else None,
        status="error",
    )
