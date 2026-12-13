"""The turn store interface.

A turn is one invoke of a conversation. The row is durable. The task that runs
it is not. Every operation takes the acting user's id, and a row that is not
theirs is absent.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

type TurnStatus = Literal["running", "success", "error", "cancelled"]
type EndedBy = Literal["stop", "recursion_limit"]
type FinishedStatus = Literal["success", "error", "cancelled"]


class TurnAlreadyRunningError(Exception):
    """The conversation already has a turn at `running`.

    `turn_id` is that turn. A second start does not insert a row.
    """

    def __init__(self, turn_id: str) -> None:
        self.turn_id = turn_id
        super().__init__(f"Turn {turn_id} is already running.")


@dataclass(frozen=True)
class Turn:
    """One turn row."""

    turn_id: str
    conversation_id: str
    story_id: str
    user_id: str
    run_id: str
    workflow_run_id: str
    instance_id: str
    status: TurnStatus
    stop_requested_at: datetime | None
    ended_by: EndedBy | None
    started_at: datetime
    finished_at: datetime | None
    error: str | None
    workflow: str = "chat"
    unit_id: str = ""


class TurnStore(Protocol):
    """Start, stop, finish, and read turns for one user.

    `get_turn` is the async read. `get_turn_sync` is the same read for a sync
    caller, which the stop check's sync hook is. The two cannot share a name.
    Any operation may raise `StoreBusyError`.
    """

    async def start_turn(
        self,
        *,
        user_id: str,
        conversation_id: str,
        story_id: str,
        run_id: str,
        workflow_run_id: str,
        instance_id: str,
        live_instance_ids: Collection[str] | None = None,
        workflow: str = "chat",
    ) -> Turn:
        """Insert a `running` turn, or raise `TurnAlreadyRunningError`.

        The check and the insert are one transaction. A running turn blocks
        only when its instance is in `live_instance_ids`. None means every
        running turn blocks, which is what a caller passes when it has not
        read the heartbeats. An empty collection means none of them are
        alive. A conversation the user does not own raises
        `ConversationNotFoundError`.
        """
        ...

    async def request_stop_for_instance(self, instance_id: str) -> int:
        """Set `stop_requested_at` on this instance's running turns.

        Shutdown calls this. It is not scoped by user: the process owns the
        turns it started. A turn that already has a stop time is unchanged.
        Returns how many rows were updated.
        """
        ...

    async def request_stop(self, user_id: str, turn_id: str) -> Turn | None:
        """Set `stop_requested_at` when it is empty. Nothing else changes.

        A second call is a no-op. An ended turn is a no-op. None when this
        user has no such turn.
        """
        ...

    async def finish_turn(
        self,
        user_id: str,
        turn_id: str,
        *,
        status: FinishedStatus,
        ended_by: EndedBy | None = None,
        error: str | None = None,
    ) -> Turn | None:
        """Set the status, `ended_by`, `finished_at`, and `error`.

        Only a `running` row changes. None when this user has no such turn.
        """
        ...

    async def get_turn(self, user_id: str, turn_id: str) -> Turn | None:
        """That turn, when this user owns it."""
        ...

    def get_turn_sync(self, user_id: str, turn_id: str) -> Turn | None:
        """`get_turn` for a sync caller. The answer is not cached."""
        ...

    async def list_turns(self, user_id: str, conversation_id: str) -> list[Turn]:
        """The user's turns on that conversation, oldest first."""
        ...

    async def start_scene_turn(
        self,
        *,
        user_id: str,
        story_id: str,
        unit_id: str,
        run_id: str,
        workflow_run_id: str,
        instance_id: str,
        live_instance_ids: Collection[str] | None = None,
    ) -> Turn:
        """Insert a running scene turn, or raise `TurnAlreadyRunningError`.

        A running scene turn on this story blocks only when its instance is
        alive, by the same rule as a second prompt. A chat turn does not
        block it. `conversation_id` on the row is empty.
        """
        ...

    async def list_story_turns(
        self, user_id: str, story_id: str, *, workflow: str | None = None
    ) -> list[Turn]:
        """The user's turns on that story, newest first. `workflow` filters."""
        ...
