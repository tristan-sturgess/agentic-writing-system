"""The id of this process, stamped on the calls it makes."""

from __future__ import annotations

from uuid import uuid4


def new_instance_id() -> str:
    """A new id for the process that is starting.

    The heartbeat row and every turn this process starts carry it. A running
    record is interrupted when this id has no recent heartbeat.
    """
    return uuid4().hex
