"""The conversation store interface.

A conversation row is the scope the checkpointer does not have: who owns the
thread, and which story it belongs to. The conversation id is the LangGraph
``thread_id``. Deleting a thread, and listing every conversation, are not
this store's.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class Conversation:
    """One conversation row."""

    conversation_id: str
    user_id: str
    story_id: str
    created_at: datetime


class ConversationStore(Protocol):
    """Three operations. Every one takes the acting user's id.

    `create` raises `StoryNotFoundError` for a story the acting user does not
    own, the same signal as a missing story. `get` and `latest` return none
    when this user has no such row. Any operation may raise `StoreBusyError`.
    """

    async def create(self, user_id: str, story_id: str) -> Conversation:
        """A new conversation on a story this user owns. The id is minted."""
        ...

    async def get(self, user_id: str, conversation_id: str) -> Conversation | None:
        """That conversation, when this user owns it."""
        ...

    async def latest(self, user_id: str, story_id: str) -> Conversation | None:
        """The newest conversation this user has on the story, or none."""
        ...
