"""Message types become events here, and nowhere else."""

from __future__ import annotations

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from agentic_writing_system.turns.events import (
    AssistantDeltaData,
    CommitData,
    ToolCallData,
    ToolResultData,
)
from agentic_writing_system.turns.note import open_note, writer_message
from agentic_writing_system.turns.stream import StreamTracker, consume
from agentic_writing_system.turns.transcript import UserItem, project_transcript


def test_a_chunk_of_text_is_a_delta_and_a_tool_chunk_is_not() -> None:
    tracker = StreamTracker()
    message = AIMessage(
        content=[
            {"type": "reasoning", "reasoning": "secret"},
            {"type": "text", "text": "hello"},
        ],
        id="m1",
    )
    assert message.text == "hello"
    events = consume(("updates", {"model": {"messages": [message]}}), tracker)
    assert events == [("assistant_delta", AssistantDeltaData(text="hello"))]

    chunk = AIMessageChunk(
        content="",
        id="m1",
        tool_call_chunks=[
            {"name": "create_entity", "args": "{", "id": "c1", "index": 0}
        ],
    )
    assert consume(("messages", (chunk, {})), tracker) == []
    text = AIMessageChunk(content="he", id="m2")
    assert consume(("messages", (text, {})), tracker) == [
        ("assistant_delta", AssistantDeltaData(text="he"))
    ]


def test_a_completed_message_is_not_emitted_twice_and_a_silent_one_is() -> None:
    tracker = StreamTracker()
    consume(("messages", (AIMessageChunk(content="hi", id="m1"), {})), tracker)
    completed = AIMessage(
        content="hi",
        id="m1",
        tool_calls=[
            {
                "name": "create_entity",
                "args": {"name": "Mara"},
                "id": "c1",
                "type": "tool_call",
            }
        ],
    )
    events = consume(("updates", {"model": {"messages": [completed]}}), tracker)
    assert events == [
        (
            "tool_call",
            ToolCallData(
                tool_call_id="c1", name="create_entity", arguments={"name": "Mara"}
            ),
        )
    ]
    silent = AIMessage(content="whole reply", id="m2")
    again = consume(("updates", {"model": {"messages": [silent]}}), tracker)
    assert again == [("assistant_delta", AssistantDeltaData(text="whole reply"))]


def test_a_commit_follows_a_successful_tool_and_not_a_null_one() -> None:
    tracker = StreamTracker()
    body = (
        '{"commit_id": "cmt", "story_revision": 2, "revisions": {"en_mara": 1},'
        ' "deleted": [], "created": [{"kind": "entity", "id": "en_mara", "ref": 1}]}'
    )
    events = consume(
        (
            "updates",
            {"tools": {"messages": [ToolMessage(content=body, tool_call_id="c1")]}},
        ),
        tracker,
    )
    assert events[0][0] == "tool_result"
    assert events[1] == (
        "commit",
        CommitData(commit_id="cmt", record_ids=["en_mara"], tool_call_id="c1"),
    )
    empty = ToolMessage(
        content='{"commit_id": null, "revisions": {}, "deleted": [], "created": []}',
        tool_call_id="c2",
    )
    assert [name for name, _data in consume(("messages", (empty, {})), tracker)] == [
        "tool_result"
    ]
    cancelled = ToolMessage(
        content="The turn was cancelled before this tool ran.",
        tool_call_id="c3",
        status="error",
    )
    result = consume(("messages", (cancelled, {})), tracker)
    assert result == [
        (
            "tool_result",
            ToolResultData(
                tool_call_id="c3",
                status="error",
                result=None,
                error="The turn was cancelled before this tool ran.",
            ),
        )
    ]


def test_the_transcript_hides_the_note_and_skips_a_system_message() -> None:
    note = open_note("ev_storm")
    assert note == "The writer has the record ev_storm selected."
    bare = writer_message("Hello")
    assert bare.content == [{"type": "text", "text": "Hello"}]
    noted = writer_message("Hello", record_id="ev_storm")
    assert noted.content == [
        {"type": "text", "text": "Hello"},
        {"type": "text", "text": note},
    ]
    items = project_transcript(
        [
            SystemMessage(content="system"),
            HumanMessage(
                content=[
                    {"type": "text", "text": "Hello"},
                    {"type": "text", "text": note},
                ]
            ),
            AIMessage(content="Hi"),
        ]
    )
    assert [item.type for item in items] == ["user", "assistant"]
    assert isinstance(items[0], UserItem)
    assert items[0].text == "Hello"
    assert note not in items[0].text


def test_the_transcript_names_a_commit_after_the_result_that_carried_it() -> None:
    body = (
        '{"commit_id": "cmt", "story_revision": null, "revisions": {"en_mara": 1},'
        ' "deleted": [], "created": [{"kind": "entity", "id": "en_mara", "ref": null}]}'
    )
    items = project_transcript(
        [
            ToolMessage(content=body, tool_call_id="c1"),
            ToolMessage(content="refused", tool_call_id="c2", status="error"),
        ]
    )
    assert [item.type for item in items] == ["tool_result", "commit", "tool_result"]
    assert items[1].model_dump() == {
        "type": "commit",
        "commit_id": "cmt",
        "record_ids": ["en_mara"],
        "tool_call_id": "c1",
    }
