"""Run one turn: stream the agent, map its messages to events, finish the row.

The task writes nothing to the story. A stop or the recursion limit is the
stop check's `ended_by`, and the task records it after the stream returns.
An exception is an error event, and any tool call the last assistant message
left unanswered gets a result first, so the next prompt is a valid list.
Cancellation does not finish the row: the status stays `running`. Every turn
looks for tool calls an earlier one left open, and closes them with the same
checkpoint update, before its message is sent: a process that died leaves
them, and a conversation that takes no prompt is the failure to avoid.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolMessage
from langchain_core.runnables import RunnableConfig

from agentic_writing_system.agents.arc_chat.agent import (
    RECURSION_LIMIT,
    turn_config,
    turn_context,
)
from agentic_writing_system.agents.binding import ModelBinding
from agentic_writing_system.agents.call_logging import exception_text
from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.agents.narrative.agent import (
    turn_context as narrative_turn_context,
)
from agentic_writing_system.agents.stop import RESULT_NOT_RECORDED, TurnControl
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.turn_store import TurnStore
from agentic_writing_system.turns.buffer import TurnBuffer, TurnBuffers
from agentic_writing_system.turns.events import (
    CancelledData,
    DoneData,
    ErrorData,
    StartedData,
    ToolResultData,
)
from agentic_writing_system.turns.stream import StreamTracker, consume

logger = logging.getLogger(__name__)

_UNFINISHED_TOOL = "The turn ended before the tool finished."
_REDACTED = "[redacted]"


@dataclass
class TurnRun:
    """Everything one turn's task needs. The task writes none of the story.

    ``workflow_run_id`` is copied onto the invoke context. Empty for a chat
    turn. The calls of a turn started for an evaluation run carry that run's id.
    """

    agent: Any
    binding: ModelBinding
    story_id: str
    conversation_id: str
    message: BaseMessage
    run_id: UUID
    control: TurnControl
    turns: TurnStore
    user_id: str
    turn_id: str
    buffer: TurnBuffer
    buffers: TurnBuffers
    secrets: SecretsStore
    workflow_run_id: str = ""
    # The conversation's agent. A narrative turn logs and writes as that node.
    workflow: str = "chat"
    recursion_limit: int = RECURSION_LIMIT
    # The story's owner when the tools write a story this user does not own.
    owner_id: str = ""
    # Whose API key an error message is scrubbed with. Empty uses ``user_id``.
    key_user_id: str = ""

    async def run(self) -> None:
        """Stream the agent and finish the row. Cancellation is re-raised.

        A cancelled task closes the buffer and leaves the row `running`. It
        does not write `error` or `success`.
        """
        await self.buffer.append("started", StartedData(turn_id=self.turn_id))
        try:
            await self._close_open_tool_calls(RESULT_NOT_RECORDED, emit=False)
            await self._stream()
        except asyncio.CancelledError:
            try:
                await asyncio.shield(self.buffer.close())
            except Exception:
                logger.exception("turn %s could not close its buffer", self.turn_id)
            raise
        except Exception as exc:
            await self._fail(exc)
            return
        await self._finish()

    async def _stream(self) -> None:
        tracker = StreamTracker()
        config = self._config()
        agent = self.agent
        stream = agent.astream(
            {"messages": [self.message]},
            context=self._context(),
            config=config,
            stream_mode=["messages", "updates"],
        )
        async for item in stream:
            for name, data in consume(item, tracker):
                await self.buffer.append(name, data)

    async def _finish(self) -> None:
        ended_by = self.control.ended_by
        if ended_by is not None:
            await self.turns.finish_turn(
                self.user_id,
                self.turn_id,
                status="cancelled",
                ended_by=ended_by,
            )
            await self.buffer.append("cancelled", CancelledData(ended_by=ended_by))
        else:
            await self.turns.finish_turn(self.user_id, self.turn_id, status="success")
            await self.buffer.append("done", DoneData())
        self.buffers.schedule_drop(self.turn_id)

    async def _fail(self, exc: Exception) -> None:
        await self._close_open_tool_calls(_UNFINISHED_TOOL, emit=True)
        message = await self._public_error(exc)
        await self.turns.finish_turn(
            self.user_id, self.turn_id, status="error", error=message
        )
        await self.buffer.append("error", ErrorData(message=message))
        self.buffers.schedule_drop(self.turn_id)

    async def _close_open_tool_calls(self, sentence: str, *, emit: bool) -> None:
        """Give every unanswered tool call on the last assistant message a result.

        `emit` puts those results on this turn's stream. The look at the
        start of a turn does not: they belong to the turn that left them.
        """
        missing: list[ToolMessage] = []
        try:
            config = self._config()
            snapshot = await self.agent.aget_state(config)
            values = snapshot.values if snapshot is not None else {}
            missing = _unanswered(_messages(values), sentence)
            if not missing:
                return
            await self.agent.aupdate_state(
                config, {"messages": missing}, as_node="tools"
            )
        except Exception:
            logger.exception(
                "turn %s could not close its open tool calls", self.turn_id
            )
            return
        if not emit:
            return
        for message in missing:
            call_id = message.tool_call_id
            if not isinstance(call_id, str):
                continue
            text = (
                message.content
                if isinstance(message.content, str)
                else _UNFINISHED_TOOL
            )
            await self.buffer.append(
                "tool_result",
                ToolResultData(
                    tool_call_id=call_id, status="error", result=None, error=text
                ),
            )

    async def _public_error(self, exc: Exception) -> str:
        text = exception_text(exc)
        try:
            key = await self.secrets.get(self.key_user_id or self.user_id)
        except Exception:
            key = None
        if key:
            text = text.replace(key, _REDACTED)
        return text

    def _context(self) -> AgentContext:
        """The logging context. The workflow is the conversation's agent."""
        if self.workflow == "narrative":
            return narrative_turn_context(
                self.binding,
                story_id=self.story_id,
                workflow_run_id=self.workflow_run_id,
                owner_id=self.owner_id,
            )
        return turn_context(
            self.binding,
            story_id=self.story_id,
            workflow_run_id=self.workflow_run_id,
            owner_id=self.owner_id,
        )

    def _config(self) -> RunnableConfig:
        return turn_config(
            thread_id=self.conversation_id,
            run_id=self.run_id,
            recursion_limit=self.recursion_limit,
        )


def _messages(values: object) -> list[BaseMessage]:
    if not isinstance(values, dict):
        return []
    messages = values.get("messages")
    if not isinstance(messages, list):
        return []
    return [message for message in messages if isinstance(message, BaseMessage)]


def _unanswered(messages: list[BaseMessage], sentence: str) -> list[ToolMessage]:
    last_index = -1
    for index, message in enumerate(messages):
        if isinstance(message, AIMessage) and not isinstance(message, AIMessageChunk):
            if message.tool_calls:
                last_index = index
    if last_index < 0:
        return []
    last = messages[last_index]
    if not isinstance(last, AIMessage):
        return []
    answered = {
        message.tool_call_id
        for message in messages[last_index + 1 :]
        if isinstance(message, ToolMessage) and isinstance(message.tool_call_id, str)
    }
    missing: list[ToolMessage] = []
    for call in last.tool_calls:
        call_id = call.get("id")
        if not isinstance(call_id, str) or call_id in answered:
            continue
        name = call.get("name")
        missing.append(
            ToolMessage(
                content=sentence,
                tool_call_id=call_id,
                name=name if isinstance(name, str) else None,
                status="error",
            )
        )
    return missing
