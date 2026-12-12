"""The OpenRouter model catalog, cached in the process.

The frontend never calls OpenRouter. A failed fetch leaves a list fetched
earlier in place. Tests pass an `httpx` transport so they do not hit the network.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

CATALOG_URL = "https://openrouter.ai/api/v1/models"
_TIMEOUT_SECONDS = 30.0


class CatalogUnavailableError(Exception):
    """The catalog could not be fetched. A list fetched earlier is unchanged."""


@dataclass(frozen=True)
class CatalogModel:
    """One model from the catalog: the id that a config stores, and its name."""

    id: str
    name: str


@dataclass(frozen=True)
class CatalogSnapshot:
    """The list kept in the process, and when it was fetched."""

    models: tuple[CatalogModel, ...]
    fetched_at: datetime


class _RemoteModel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str


class _RemoteCatalog(BaseModel):
    model_config = ConfigDict(extra="ignore")

    data: list[_RemoteModel]


class ModelCatalog:
    """Fetches the OpenRouter model list and keeps it in the process."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport
        self._models: tuple[CatalogModel, ...] = ()
        self._fetched_at: datetime | None = None
        self._lock = asyncio.Lock()

    async def list_models(self, *, refresh: bool = False) -> CatalogSnapshot:
        """The cached list, fetching when there is none or `refresh` is set.

        A fetch that fails raises `CatalogUnavailableError` and leaves a list
        fetched earlier in place.
        """
        async with self._lock:
            if self._fetched_at is not None and not refresh:
                return CatalogSnapshot(self._models, self._fetched_at)
            models = await self._fetch()
            fetched_at = datetime.now(UTC)
            self._models = models
            self._fetched_at = fetched_at
            return CatalogSnapshot(models, fetched_at)

    async def _fetch(self) -> tuple[CatalogModel, ...]:
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=_TIMEOUT_SECONDS
            ) as client:
                response = await client.get(CATALOG_URL)
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            raise CatalogUnavailableError from exc
        try:
            parsed = _RemoteCatalog.model_validate(payload)
        except (ValidationError, ValueError) as exc:
            raise CatalogUnavailableError from exc
        models = [CatalogModel(id=item.id, name=item.name) for item in parsed.data]
        models.sort(key=lambda item: (item.name, item.id))
        return tuple(models)
