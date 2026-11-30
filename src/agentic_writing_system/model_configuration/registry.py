"""The node registry.

A node selects a config through this registry. The UI offers a selector only
for a node that is registered. Which config a node then uses is resolution.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Node:
    """One registered model-calling node."""

    node_id: str
    label: str
    description: str
    default_config_id: str


NODES: tuple[Node, ...] = (
    Node(
        node_id="chat",
        label="Arc-planning chat",
        description=(
            "Turns the user's description into arcs and the Story Bible "
            "records they need."
        ),
        default_config_id="orchestration",
    ),
    Node(
        node_id="judge",
        label="Evaluation judge",
        description=("Scores an evaluation run's arcs and Story Bible construction."),
        default_config_id="judgment",
    ),
)


def node_by_id(node_id: str) -> Node | None:
    """The registered node, or None when the id is not in the registry."""
    return _BY_ID.get(node_id)


_BY_ID: dict[str, Node] = {node.node_id: node for node in NODES}
