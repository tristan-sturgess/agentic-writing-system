"""The sentence on a user message naming the record the writer has selected.

The service writes it from the record id. A client does not supply the sentence.
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage


def open_note(record_id: str) -> str:
    """The one sentence the service adds when a record is selected."""
    return f"The writer has the record {record_id} selected."


def writer_message(text: str, *, record_id: str | None = None) -> HumanMessage:
    """The user message: the writer's text, then the note when a record is named.

    The content is always a list of text blocks. The note is a second block
    only when `record_id` is given.
    """
    blocks: list[str | dict[str, Any]] = [{"type": "text", "text": text}]
    if record_id is not None:
        blocks.append({"type": "text", "text": open_note(record_id)})
    return HumanMessage(content=blocks)
