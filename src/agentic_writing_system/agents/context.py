"""The context passed to every agent.

These are the attribution fields the call log reads from the invoke. The
binding fills the user, the node, and the config, so a caller cannot attribute
a call to a different config than the one that was resolved.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentContext:
    """Who a model call belongs to.

    `user_id` is required: a call record without an owner cannot be scoped.
    The other fields are empty when the caller has none.
    """

    user_id: str
    story_id: str = ""
    workflow: str = ""
    workflow_run_id: str = ""
    node_id: str = ""
    config_id: str = ""

    def __post_init__(self) -> None:
        if self.user_id == "":
            msg = "user_id is required"
            raise ValueError(msg)
