"""The conversation store interface.

A conversation row is the scope the checkpointer does not have: who owns the
thread, and which story it belongs to. The conversation id is the LangGraph
``thread_id``. Deleting the thread is the caller's: this store deletes the row,
and the turns go with it.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

type ConversationTurnStatus = Literal["running", "success", "error", "cancelled"]


class ConversationBusyError(Exception):
    """The conversation has a turn at `running`, so it cannot be deleted.

    `turn_id` is that turn.
    """

    def __init__(self, turn_id: str) -> None:
        self.turn_id = turn_id
        super().__init__(f"Turn {turn_id} is running.")


class ConversationNotFoundError(Exception):
    """No conversation row for this user with this id."""

    def __init__(self, conversation_id: str) -> None:
        self.conversation_id = conversation_id
        super().__init__(f"Conversation {conversation_id} was not found.")


@dataclass(frozen=True)
class Conversation:
    """One conversation row.

    ``workflow`` is ``chat`` or ``narrative``. The two do not share a thread.
    A row written before the column existed is ``chat``.
    """

    conversation_id: str
    user_id: str
    story_id: str
    created_at: datetime
    workflow: str


@dataclass(frozen=True)
class ConversationSummary:
    """A conversation and the latest turn on it, if it has one."""

    conversation_id: str
    user_id: str
    story_id: str
    created_at: datetime
    workflow: str
    turn_id: str | None
    turn_status: ConversationTurnStatus | None
    turn_instance_id: str | None


class ConversationStore(Protocol):
    """Every operation takes the acting user's id.

    `create` raises `StoryNotFoundError` for a story the acting user does not
    own, the same signal as a missing story. `get` and `latest` return none
    when this user has no such row. `delete` raises `ConversationBusyError`
    when a turn is `running` on an instance the caller says is alive. Any
    operation may raise `StoreBusyError`. `workflow` is `chat` or `narrative`.
    """

    async def create(
        self, user_id: str, story_id: str, *, workflow: str = "chat"
    ) -> Conversation:
        """A new conversation on a story this user owns. The id is minted.

        `workflow` omitted is `chat`, so a caller written before the field
        still starts an arc conversation.
        """
        ...

    async def get(self, user_id: str, conversation_id: str) -> Conversation | None:
        """That conversation, when this user owns it."""
        ...

    async def latest(
        self, user_id: str, story_id: str, *, workflow: str | None = None
    ) -> Conversation | None:
        """The newest conversation this user has on the story, or none.

        `workflow` keeps one workflow's thread. None leaves the workflow
        unconstrained. Equal `created_at` breaks by `conversation_id`,
        descending, so the choice does not depend on row order.
        """
        ...

    async def list_for_story(
        self, user_id: str, story_id: str, *, workflow: str | None = None
    ) -> list[ConversationSummary]:
        """This user's conversations on the story, newest first.

        `workflow` keeps one workflow. None leaves it unconstrained. The order
        matches `latest`. Each row carries the latest turn's id, status, and
        instance, or none when the conversation has no turn. The latest turn
        breaks equal `started_at` by `turn_id`, descending.
        """
        ...

    async def delete(
        self,
        user_id: str,
        conversation_id: str,
        *,
        live_instance_ids: Collection[str] | None = None,
    ) -> bool:
        """Delete the row. Its turns cascade. False when it is not theirs.

        A running turn raises `ConversationBusyError` and deletes nothing,
        but only when its instance is in `live_instance_ids`. None means
        every running turn blocks. An empty collection means none are alive.
        The check and the delete are one transaction.
        """
        ...
