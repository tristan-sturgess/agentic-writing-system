"""Whether the acting user has an OpenRouter API key stored.

No response, log line, or error body from these routes contains the key.
A body the schema rejects is the shared validation handler, which keeps
`loc`, `msg`, and `type` and drops the rejected value.
"""

from __future__ import annotations

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request

from agentic_writing_system.api.config_schemas import KeyState, KeyUpdate
from agentic_writing_system.api.errors import BAD_REQUEST, STORE_BUSY
from agentic_writing_system.api.users import current_user_id
from agentic_writing_system.stores.secrets_store import SecretsStore

router = APIRouter(prefix="/key", tags=["key"], responses=STORE_BUSY)


def get_secrets_store(request: Request) -> SecretsStore:
    return cast(SecretsStore, request.app.state.secrets_store)


@router.get("", response_model=KeyState)
async def get_key(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SecretsStore, Depends(get_secrets_store)],
) -> KeyState:
    return KeyState(set=await store.get(user_id) is not None)


@router.put("", response_model=KeyState, responses=BAD_REQUEST)
async def put_key(
    body: KeyUpdate,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SecretsStore, Depends(get_secrets_store)],
) -> KeyState:
    await store.set(user_id, body.key)
    return KeyState(set=True)


@router.delete("", response_model=KeyState)
async def delete_key(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[SecretsStore, Depends(get_secrets_store)],
) -> KeyState:
    await store.delete(user_id)
    return KeyState(set=False)
