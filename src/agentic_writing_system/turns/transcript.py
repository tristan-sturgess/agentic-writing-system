"""Project a thread's messages into the transcript a client reads.

A system message is skipped. A user message contributes only its first text
block, which is what the writer typed. An assistant message is its text, then
its tool calls. A tool message is a tool result, with the same fields as the
stream's tool-result event, followed by a commit item when the result carries
a commit, as the stream follows it with a commit event.
"""

from __future__ import annotations

from typing import Annotated, Literal

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.turns.stream import commit_of

_SENT_WHOLE = ConfigDict(
    extra="forbid", json_schema_serialization_defaults_required=True
)


class UserItem(BaseModel):
    """What the writer typed, without the note about what they have open."""

    model_config = _SENT_WHOLE

    type: Literal["user"] = Field(
        default="user", description="A message the writer sent."
    )
    text: str = Field(description="The text the writer typed.")


class AssistantItem(BaseModel):
    """The assistant's text, without its tool calls."""

    model_config = _SENT_WHOLE

    type: Literal["assistant"] = Field(
        default="assistant", description="Text from the assistant."
    )
    text: str = Field(
        description="The assistant's text. Reasoning content is not included."
    )


class ToolCallItem(BaseModel):
    """One tool call, with the same fields as the stream's tool-call event."""

    model_config = _SENT_WHOLE

    type: Literal["tool_call"] = Field(
        default="tool_call", description="A tool call the assistant made."
    )
    tool_call_id: str = Field(
        description="The id that pairs this call with its result."
    )
    name: str = Field(description="The tool's name.")
    arguments: dict[str, object] = Field(
        description="The tool's arguments, as an object."
    )


class ToolResultItem(BaseModel):
    """One tool result, with the same fields as the stream's tool-result event."""

    model_config = _SENT_WHOLE

    type: Literal["tool_result"] = Field(
        default="tool_result", description="The result of a tool call."
    )
    tool_call_id: str = Field(
        description="The id of the tool call this result answers."
    )
    status: Literal["success", "error"] = Field(
        description="Whether the tool finished or failed."
    )
    result: str | None = Field(
        description="The tool's result text when status is success, otherwise null."
    )
    error: str | None = Field(
        description="The error text when status is error, otherwise null."
    )


class CommitItem(BaseModel):
    """A write tool's commit, with the same fields as the stream's commit event."""

    model_config = _SENT_WHOLE

    type: Literal["commit"] = Field(
        default="commit", description="A commit a tool call made."
    )
    commit_id: str = Field(description="The commit's id.")
    record_ids: list[str] = Field(description="The records the commit changed.")
    tool_call_id: str = Field(description="The tool call that made the commit.")


type TranscriptItem = Annotated[
    UserItem | AssistantItem | ToolCallItem | ToolResultItem | CommitItem,
    Field(discriminator="type"),
]


def project_transcript(messages: object) -> list[TranscriptItem]:
    """Thread messages, in order, as transcript items."""
    if not isinstance(messages, list):
        return []
    items: list[TranscriptItem] = []
    for message in messages:
        if isinstance(message, SystemMessage):
            continue
        if isinstance(message, HumanMessage):
            items.append(UserItem(text=_writer_text(message)))
        elif isinstance(message, AIMessage) and not isinstance(message, AIMessageChunk):
            text = message.text
            if isinstance(text, str) and text != "":
                items.append(AssistantItem(text=text))
            items.extend(_tool_calls(message))
        elif isinstance(message, ToolMessage):
            result = _tool_result(message)
            items.append(result)
            if result.result is not None:
                commit = commit_of(result.result, result.tool_call_id)
                if commit is not None:
                    items.append(
                        CommitItem(
                            commit_id=commit.commit_id,
                            record_ids=commit.record_ids,
                            tool_call_id=commit.tool_call_id,
                        )
                    )
    return items


def _writer_text(message: HumanMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for block in content:
            if isinstance(block, str):
                return block
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text")
                if isinstance(text, str):
                    return text
    return ""


def _tool_calls(message: AIMessage) -> list[ToolCallItem]:
    items: list[ToolCallItem] = []
    for call in message.tool_calls:
        call_id = call.get("id")
        if not isinstance(call_id, str):
            continue
        name = call.get("name")
        arguments = call.get("args")
        items.append(
            ToolCallItem(
                tool_call_id=call_id,
                name=name if isinstance(name, str) else "",
                arguments=arguments if isinstance(arguments, dict) else {},
            )
        )
    return items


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


def _tool_result(message: ToolMessage) -> ToolResultItem:
    text = _content_text(message.content)
    call_id = message.tool_call_id if isinstance(message.tool_call_id, str) else ""
    if message.status == "error":
        return ToolResultItem(
            tool_call_id=call_id, status="error", result=None, error=text
        )
    return ToolResultItem(
        tool_call_id=call_id, status="success", result=text, error=None
    )
