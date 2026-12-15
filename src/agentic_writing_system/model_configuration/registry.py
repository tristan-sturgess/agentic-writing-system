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
        node_id="narrative",
        label="Narrative planning",
        description=(
            "Builds the story's Narrative Units and assigns records already "
            "in the bible to them."
        ),
        default_config_id="orchestration",
    ),
    Node(
        node_id="scene_outline",
        label="Scene outline",
        description=(
            "Writes the outline for one scene from its brief and the material "
            "gathered for it."
        ),
        default_config_id="structure",
    ),
    Node(
        node_id="scene_draft",
        label="Scene draft",
        description="Writes the scene's prose from that outline.",
        default_config_id="writing",
    ),
    Node(
        node_id="scene_critique",
        label="Scene critique",
        description=(
            "Judges the draft against the brief and names the sections to rewrite."
        ),
        default_config_id="judgment",
    ),
    Node(
        node_id="scene_rewrite",
        label="Scene rewrite",
        description=(
            "Replaces one marked passage of the draft. The reply is that prose."
        ),
        default_config_id="judgment",
    ),
    Node(
        node_id="judge",
        label="Evaluation judge",
        description=(
            "Scores the judge targets a fixture names. The first fixtures "
            "ask it to score Story Bible construction."
        ),
        default_config_id="judgment",
    ),
    Node(
        node_id="probe",
        label="Presence probe",
        description=("Answers present or absent about an extract of a Story Bible."),
        default_config_id="structure",
    ),
)


def node_by_id(node_id: str) -> Node | None:
    """The registered node, or None when the id is not in the registry."""
    return _BY_ID.get(node_id)


_BY_ID: dict[str, Node] = {node.node_id: node for node in NODES}
