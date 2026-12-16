"""Which config a node uses.

The store loads the user's document and calls `resolve`. Resolution does not
touch storage. An unknown node id has no registry default, so it resolves to
the orchestration role.
"""

from __future__ import annotations

from agentic_writing_system.model_configuration.configs import (
    ConfigDocument,
    ModelConfig,
    seed_for,
)
from agentic_writing_system.model_configuration.registry import node_by_id


def resolve(document: ConfigDocument, node_id: str) -> ModelConfig:
    """The config a node uses.

    1. The user's saved selection for that node, when that config still exists.
    2. The registry default for that node, when that config still exists.
    3. The orchestration config.

    An unknown node id has no registry default, so it resolves to orchestration.
    A selection stored for an unknown node is not used. Settings and a writing
    session use this. An evaluation that names no config uses `resolve_default`.
    """
    by_id = {config.id: config for config in document.configs}
    node = node_by_id(node_id)
    if node is not None:
        selected = document.selections.get(node_id)
        if selected is not None and selected in by_id:
            return by_id[selected]
    return resolve_default(document, node_id)


def resolve_default(document: ConfigDocument, node_id: str) -> ModelConfig:
    """The registry role for a node. Selections are not read.

    The role when that config exists, otherwise orchestration. An unknown node
    id has no registry role, so it resolves to orchestration. An edited role
    is this config: the document's copy of the role, not the seed.
    """
    by_id = {config.id: config for config in document.configs}
    node = node_by_id(node_id)
    if node is not None and node.default_config_id in by_id:
        return by_id[node.default_config_id]
    if "orchestration" in by_id:
        return by_id["orchestration"]
    # A document that skipped normalize can omit the role. Resolution still
    # has to return a config, and the seed is the one the role would have.
    return seed_for("orchestration")
