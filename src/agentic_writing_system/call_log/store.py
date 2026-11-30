"""The call-log store interface.

The middleware and, later, the view talk to a call log through this. Each
operation has a sync form and an async form, because the logging middleware
has both hooks. Reads are scoped by `user_id`.
"""

from __future__ import annotations

from typing import Protocol

from agentic_writing_system.call_log.records import (
    CallLogFilters,
    CallOutcome,
    CallRecord,
    CallRecords,
    ModelCallRecord,
    ToolCallRecord,
)


class CallLogStore(Protocol):
    """`start`, `finish`, `add`, `get`, and `list`, each sync and async.

    `start` inserts a running model call. `finish` updates it, and inserts the
    outcome when the id is unknown. `add` inserts a record that is already
    finished. `get` and `list` return nothing from another user.
    """

    def start(self, record: ModelCallRecord) -> None:
        """Insert a model call keyed by `call_id`, with status `running`."""
        ...

    async def astart(self, record: ModelCallRecord) -> None:
        """Insert a model call keyed by `call_id`, with status `running`."""
        ...

    def finish(self, call_id: str, outcome: CallOutcome) -> None:
        """Update the model call. An unknown id still inserts the outcome."""
        ...

    async def afinish(self, call_id: str, outcome: CallOutcome) -> None:
        """Update the model call. An unknown id still inserts the outcome."""
        ...

    def add(self, record: ModelCallRecord | ToolCallRecord) -> None:
        """Insert a record that is already finished."""
        ...

    async def aadd(self, record: ModelCallRecord | ToolCallRecord) -> None:
        """Insert a record that is already finished."""
        ...

    def get(self, user_id: str, call_id: str) -> CallRecord | None:
        """One record owned by `user_id`, or None when it is missing or unreadable."""
        ...

    async def aget(self, user_id: str, call_id: str) -> CallRecord | None:
        """One record owned by `user_id`, or None when it is missing or unreadable."""
        ...

    def list(
        self,
        user_id: str,
        filters: CallLogFilters | None = None,
        *,
        limit: int | None = None,
    ) -> CallRecords:
        """The user's records, newest `started_at` first. A filter narrows them."""
        ...

    async def alist(
        self,
        user_id: str,
        filters: CallLogFilters | None = None,
        *,
        limit: int | None = None,
    ) -> CallRecords:
        """The user's records, newest `started_at` first. A filter narrows them."""
        ...
