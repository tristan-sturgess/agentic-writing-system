"""The arc-planning chat agent.

One agent, built by the shared builder, on the registry node ``chat``. The
command and, later, the service call the functions here. This package does
not print and does not read the command line.
"""

from agentic_writing_system.agents.arc_chat.agent import (
    CHAT_ROUNDS,
    NODE_ID,
    RECURSION_LIMIT,
    SUPERSTEPS_PER_ROUND,
    WORKFLOW,
    build_chat_agent,
    turn_config,
    turn_context,
)
from agentic_writing_system.agents.arc_chat.prompt import WORKFLOW_VERSION

__all__ = [
    "CHAT_ROUNDS",
    "NODE_ID",
    "RECURSION_LIMIT",
    "SUPERSTEPS_PER_ROUND",
    "WORKFLOW",
    "WORKFLOW_VERSION",
    "build_chat_agent",
    "turn_config",
    "turn_context",
]
