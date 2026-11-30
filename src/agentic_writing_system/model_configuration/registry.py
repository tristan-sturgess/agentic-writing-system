"""The node registry and config resolution.

A node selects a config through this registry. The UI offers a selector only
for a node that is registered. Resolution does not touch storage.
"""

from __future__ import annotations

from dataclasses import dataclass

from agentic_writing_system.model_configuration.configs import (
    ConfigDocument,
    ModelConfig,
    seed_for,
)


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

_BY_ID: dict[str, Node] = {node.node_id: node for node in NODES}


def node_by_id(node_id: str) -> Node | None:
    """The registered node, or None when the id is not in the registry."""
    return _BY_ID.get(node_id)


def resolve(document: ConfigDocument, node_id: str) -> ModelConfig:
    """The config a node uses.

    1. The user's saved selection for that node, when that config still exists.
    2. The registry default for that node, when that config still exists.
    3. The orchestration config.

    An unknown node id has no registry default, so it resolves to orchestration.
    A selection stored for an unknown node is not used.
    """
    by_id = {config.id: config for config in document.configs}
    node = _BY_ID.get(node_id)
    if node is not None:
        selected = document.selections.get(node_id)
        if selected is not None and selected in by_id:
            return by_id[selected]
        if node.default_config_id in by_id:
            return by_id[node.default_config_id]
    if "orchestration" in by_id:
        return by_id["orchestration"]
    # A document that skipped normalize can omit the role. Resolution still
    # has to return a config, and the seed is the one the role would have.
    return seed_for("orchestration")
