"""The narrative-planning chat agent.

One agent, built by the shared builder, on the registry node ``narrative``.
The command and, later, the service call the functions here. This package
does not print and does not read the command line.
"""

from agentic_writing_system.agents.narrative.agent import (
    NODE_ID,
    WORKFLOW,
    build_narrative_agent,
    turn_config_for,
    turn_context,
)
from agentic_writing_system.agents.narrative.prompt import WORKFLOW_VERSION

__all__ = [
    "NODE_ID",
    "WORKFLOW",
    "WORKFLOW_VERSION",
    "build_narrative_agent",
    "turn_config_for",
    "turn_context",
]
