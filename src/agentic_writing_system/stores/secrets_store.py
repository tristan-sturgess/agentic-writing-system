"""The secrets store interface.

The acting user's OpenRouter API key. The model binding reads it through
`get` when a later step builds a chat model. Nothing else reads it, and the
key is not a field on the config document.
"""

from __future__ import annotations

from typing import Protocol


class SecretsStoreError(Exception):
    """The secrets database failed. The message never includes the key."""


class SecretsStore(Protocol):
    """`set`, `get`, and `delete` for the acting user's key.

    Any operation may raise `StoreBusyError` or `SecretsStoreError`.
    """

    async def set(self, user_id: str, key: str) -> None:
        """Store the key, replacing one that was already there."""
        ...

    async def get(self, user_id: str) -> str | None:
        """The key, or None when this user has none stored."""
        ...

    async def delete(self, user_id: str) -> None:
        """Remove the key. No key stored is not an error."""
        ...
