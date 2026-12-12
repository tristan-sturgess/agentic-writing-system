"""The OpenRouter model catalog. The frontend never calls OpenRouter."""

from __future__ import annotations

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from agentic_writing_system.api.config_schemas import CatalogModelView, ModelCatalogView
from agentic_writing_system.api.errors import ErrorDetail, ResponseDocs, SchemaErrors
from agentic_writing_system.model_configuration.catalog import (
    CatalogUnavailableError,
    ModelCatalog,
)

router = APIRouter(prefix="/models", tags=["models"])

_UNAVAILABLE = {"detail": "The model catalog is unavailable."}

BAD_REFRESH: ResponseDocs = {
    400: {"model": SchemaErrors, "description": "refresh is not a boolean"}
}
CATALOG_UNAVAILABLE: ResponseDocs = {
    503: {
        "model": ErrorDetail,
        "description": (
            "The model catalog could not be fetched. A list fetched earlier is kept."
        ),
    }
}


def get_catalog(request: Request) -> ModelCatalog:
    return cast(ModelCatalog, request.app.state.catalog)


@router.get(
    "",
    response_model=ModelCatalogView,
    responses={**BAD_REFRESH, **CATALOG_UNAVAILABLE},
)
async def list_models(
    catalog: Annotated[ModelCatalog, Depends(get_catalog)],
    refresh: Annotated[
        bool,
        Query(
            description=(
                "When true, fetch the catalog from OpenRouter again. When false "
                "or omitted, return the list kept in the process."
            )
        ),
    ] = False,
) -> ModelCatalogView | JSONResponse:
    try:
        snapshot = await catalog.list_models(refresh=refresh)
    except CatalogUnavailableError:
        return JSONResponse(status_code=503, content=_UNAVAILABLE)
    return ModelCatalogView(
        models=[
            CatalogModelView(id=item.id, name=item.name) for item in snapshot.models
        ],
        fetched_at=snapshot.fetched_at,
    )
