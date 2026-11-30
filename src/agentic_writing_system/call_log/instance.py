"""The id of this process, stamped on the calls it makes."""

from __future__ import annotations

from uuid import uuid4


def new_instance_id() -> str:
    """A new id for the process that is starting.

    The view will use it to tell a call still in flight from one whose process
    died. This step only mints the id; the heartbeat that publishes it comes later.
    """
    return uuid4().hex
