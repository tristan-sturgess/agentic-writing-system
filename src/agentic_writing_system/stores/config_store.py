"""The config store interface.

One document per user, addressed by user id. The document shape, the four
roles, and the import rules live in the model-configuration package. This
store reads and writes the document; it does not decide what a change means.
"""

from __future__ import annotations

from typing import Protocol

from agentic_writing_system.model_configuration.configs import (
    ConfigDocument,
    ModelConfig,
)


class ConfigStore(Protocol):
    """Every operation takes the acting user's id.

    A user with no stored row reads as the seeded document. A read does not
    insert that row. `get` and `delete` raise `UnknownConfigError` for an id
    the document does not have. `select` raises `UnknownNodeError` for a node
    that is not registered and `UnknownConfigError` for a missing config.
    Any operation may raise `StoreBusyError`.
    """

    async def list(self, user_id: str) -> list[ModelConfig]:
        """The user's configs: the four roles, then custom configs by name."""
        ...

    async def get(self, user_id: str, config_id: str) -> ModelConfig:
        """One config."""
        ...

    async def save(self, user_id: str, config: ModelConfig) -> ModelConfig:
        """Create or update one config by id. Saving a role id edits that role."""
        ...

    async def delete(self, user_id: str, config_id: str) -> None:
        """Restore a role's seed, or remove a custom config and its selections."""
        ...

    async def select(
        self, user_id: str, node_id: str, config_id: str
    ) -> ConfigDocument:
        """Store a node id to a config id and return the document."""
        ...

    async def resolve(self, user_id: str, node_id: str) -> ModelConfig:
        """The config a node resolves to. An unknown node id still resolves."""
        ...

    async def resolve_default(self, user_id: str, node_id: str) -> ModelConfig:
        """The registry role for a node. The saved selection is not read."""
        ...

    async def export(self, user_id: str) -> ConfigDocument:
        """The document after roles and default selections are filled in."""
        ...

    async def import_(self, user_id: str, document: ConfigDocument) -> ConfigDocument:
        """Replace the user's document with `document`, then normalize."""
        ...
