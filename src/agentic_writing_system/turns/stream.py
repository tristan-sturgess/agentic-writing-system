"""Map a LangGraph stream item to turn events, by message type.

This is the only place a message becomes an event. An assistant chunk's text
is a delta. A completed assistant message's tool calls are tool-call events.
A tool message is a tool result, and a commit event when its result carries a
commit. Text is taken from the message's text, which keeps reasoning blocks
and anything that is not a text block out. Tool-call chunks have no text, so
they are not deltas. A message id that already contributed text is not emitted
again, so a completed message does not repeat chunks.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolMessage

from agentic_writing_system.turns.events import (
    AssistantDeltaData,
    CommitData,
    EventData,
    EventName,
    ToolCallData,
    ToolResultData,
)

type Mapped = tuple[EventName, EventData]


@dataclass
class StreamTracker:
    """Which message text and which tool calls have already become events."""

    streamed_text: set[str] = field(default_factory=set)
    announced_calls: set[str] = field(default_factory=set)
    emitted_tools: set[str] = field(default_factory=set)


def consume(item: object, tracker: StreamTracker) -> list[Mapped]:
    """Events for one item from `stream_mode=["messages", "updates"]`.

    Each item is a pair. The first element is `"messages"` or `"updates"`.
    A messages payload is `(message, metadata)`. An updates payload is
    `{node name: {"messages": [message, ...]}}`.
    """
    if not isinstance(item, tuple) or len(item) != 2:
        return []
    mode, payload = item
    if mode == "messages":
        message = _message_of(payload)
        if message is None:
            return []
        return _from_messages(message, tracker)
    if mode == "updates":
        return _from_updates(payload, tracker)
    return []


def _message_of(payload: object) -> BaseMessage | None:
    if isinstance(payload, tuple) and payload:
        payload = payload[0]
    if isinstance(payload, BaseMessage):
        return payload
    return None


def _from_messages(message: BaseMessage, tracker: StreamTracker) -> list[Mapped]:
    if isinstance(message, ToolMessage):
        return _tool_result(message, tracker)
    if isinstance(message, AIMessageChunk):
        return _chunk_text(message, tracker)
    if isinstance(message, AIMessage):
        return _completed_text(message, tracker)
    return []


def _from_updates(payload: object, tracker: StreamTracker) -> list[Mapped]:
    events: list[Mapped] = []
    for message in _update_messages(payload):
        if isinstance(message, ToolMessage):
            events.extend(_tool_result(message, tracker))
        elif isinstance(message, AIMessage) and not isinstance(message, AIMessageChunk):
            events.extend(_completed_text(message, tracker))
            events.extend(_tool_calls(message, tracker))
    return events


def _update_messages(payload: object) -> list[BaseMessage]:
    if not isinstance(payload, dict):
        return []
    found: list[BaseMessage] = []
    for node_update in payload.values():
        messages: object
        if isinstance(node_update, dict):
            messages = node_update.get("messages")
        elif isinstance(node_update, BaseMessage):
            messages = [node_update]
        else:
            continue
        if isinstance(messages, BaseMessage):
            found.append(messages)
        elif isinstance(messages, list):
            found.extend(
                message for message in messages if isinstance(message, BaseMessage)
            )
    return found


def _chunk_text(message: AIMessageChunk, tracker: StreamTracker) -> list[Mapped]:
    text = message.text
    if not isinstance(text, str) or text == "":
        return []
    if isinstance(message.id, str):
        tracker.streamed_text.add(message.id)
    return [("assistant_delta", AssistantDeltaData(text=text))]


def _completed_text(message: AIMessage, tracker: StreamTracker) -> list[Mapped]:
    text = message.text
    if not isinstance(text, str) or text == "":
        return []
    if isinstance(message.id, str):
        if message.id in tracker.streamed_text:
            return []
        tracker.streamed_text.add(message.id)
    return [("assistant_delta", AssistantDeltaData(text=text))]


def _tool_calls(message: AIMessage, tracker: StreamTracker) -> list[Mapped]:
    events: list[Mapped] = []
    for call in message.tool_calls:
        call_id = call.get("id")
        if not isinstance(call_id, str) or call_id in tracker.announced_calls:
            continue
        tracker.announced_calls.add(call_id)
        name = call.get("name")
        arguments = call.get("args")
        events.append(
            (
                "tool_call",
                ToolCallData(
                    tool_call_id=call_id,
                    name=name if isinstance(name, str) else "",
                    arguments=arguments if isinstance(arguments, dict) else {},
                ),
            )
        )
    return events


def _tool_result(message: ToolMessage, tracker: StreamTracker) -> list[Mapped]:
    call_id = message.tool_call_id
    if not isinstance(call_id, str) or call_id in tracker.emitted_tools:
        return []
    tracker.emitted_tools.add(call_id)
    text = _content_text(message.content)
    if message.status == "error":
        data = ToolResultData(
            tool_call_id=call_id, status="error", result=None, error=text
        )
        return [("tool_result", data)]
    events: list[Mapped] = [
        (
            "tool_result",
            ToolResultData(
                tool_call_id=call_id, status="success", result=text, error=None
            ),
        )
    ]
    commit = commit_of(text, call_id)
    if commit is not None:
        events.append(("commit", commit))
    return events


def _content_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return str(content)


def commit_of(content: str, tool_call_id: str) -> CommitData | None:
    """The commit a successful tool result carries, or none.

    The stream and the transcript both read it here, so a tool call's line
    names the same records live and after a reload.
    """
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    commit_id = payload.get("commit_id")
    if not isinstance(commit_id, str) or commit_id == "":
        return None
    return CommitData(
        commit_id=commit_id,
        record_ids=_record_ids(payload),
        tool_call_id=tool_call_id,
    )


def _record_ids(payload: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    revisions = payload.get("revisions")
    if isinstance(revisions, dict):
        for key in revisions:
            if isinstance(key, str) and key not in ids:
                ids.append(key)
    created = payload.get("created")
    if isinstance(created, list):
        for item in created:
            if isinstance(item, dict):
                record_id = item.get("id")
                if isinstance(record_id, str) and record_id not in ids:
                    ids.append(record_id)
    deleted = payload.get("deleted")
    if isinstance(deleted, list):
        for item in deleted:
            if isinstance(item, str) and item not in ids:
                ids.append(item)
    return ids
