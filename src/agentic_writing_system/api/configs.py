"""Config list, get, save, delete, node selection, export, and import."""

from __future__ import annotations

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.responses import Response

from agentic_writing_system.api.config_schemas import (
    ConfigInput,
    ConfigList,
    ConfigView,
    NodeList,
    NodeSelection,
    NodeView,
    config_view,
)
from agentic_writing_system.api.errors import (
    BAD_REQUEST,
    STORE_BUSY,
    ErrorDetail,
    ResponseDocs,
)
from agentic_writing_system.api.users import current_user_id
from agentic_writing_system.model_configuration.configs import (
    CONFIG_ID_PATTERN,
    RESERVED_CONFIG_IDS,
    ConfigDocument,
    ModelConfig,
    UnknownConfigError,
    UnknownNodeError,
)
from agentic_writing_system.model_configuration.registry import NODES, Node, node_by_id
from agentic_writing_system.model_configuration.resolution import resolve
from agentic_writing_system.stores.config_store import ConfigStore

router = APIRouter(prefix="/configs", tags=["configs"], responses=STORE_BUSY)

_CONFIG_NOT_FOUND = {"detail": "Config not found"}

CONFIG_NOT_FOUND: ResponseDocs = {
    404: {"model": ErrorDetail, "description": "No config with this id"}
}
SELECTION_REFUSED: ResponseDocs = {
    422: {
        "model": ErrorDetail,
        "description": (
            "The node is not registered, or the document has no config with that id"
        ),
    }
}

ConfigIdPath = Annotated[
    str,
    Path(
        description=(
            "The config's id. 1 to 64 characters: lowercase letters, digits, "
            "'-' and '_', starting with a letter or a digit. nodes, export, "
            "and import are reserved."
        ),
        min_length=1,
        max_length=64,
        pattern=CONFIG_ID_PATTERN,
    ),
]
NodeIdPath = Annotated[
    str,
    Path(description="The registered node's id, such as chat or judge."),
]


def get_config_store(request: Request) -> ConfigStore:
    return cast(ConfigStore, request.app.state.config_store)


def _reject_reserved(config_id: str) -> None:
    """A reserved id matches the path pattern, so the schema would accept it."""
    if config_id not in RESERVED_CONFIG_IDS:
        return
    raise RequestValidationError(
        [
            {
                "type": "value_error",
                "loc": ("path", "config_id"),
                "msg": "A config id is not the path name nodes, export, or import.",
            }
        ]
    )


def _missing() -> JSONResponse:
    return JSONResponse(status_code=404, content=_CONFIG_NOT_FOUND)


def _refused(exc: UnknownConfigError | UnknownNodeError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


def _node_view(document: ConfigDocument, node: Node) -> NodeView:
    resolved = resolve(document, node.node_id)
    return NodeView(
        node_id=node.node_id,
        label=node.label,
        description=node.description,
        default_config_id=node.default_config_id,
        config_id=resolved.id,
    )


@router.get("", response_model=ConfigList)
async def list_configs(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConfigStore, Depends(get_config_store)],
) -> ConfigList:
    configs = await store.list(user_id)
    return ConfigList(configs=[config_view(config) for config in configs])


@router.get("/nodes", response_model=NodeList)
async def list_nodes(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConfigStore, Depends(get_config_store)],
) -> NodeList:
    document = await store.export(user_id)
    return NodeList(nodes=[_node_view(document, node) for node in NODES])


@router.put(
    "/nodes/{node_id}",
    response_model=NodeView,
    responses={**BAD_REQUEST, **SELECTION_REFUSED},
)
async def select_node(
    node_id: NodeIdPath,
    body: NodeSelection,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConfigStore, Depends(get_config_store)],
) -> NodeView | JSONResponse:
    try:
        document = await store.select(user_id, node_id, body.config_id)
    except UnknownNodeError as exc:
        return _refused(exc)
    except UnknownConfigError as exc:
        return _refused(exc)
    node = node_by_id(node_id)
    if node is None:
        return _refused(UnknownNodeError(node_id))
    return _node_view(document, node)


@router.get("/export", response_model=ConfigDocument)
async def export_configs(
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConfigStore, Depends(get_config_store)],
) -> ConfigDocument:
    return await store.export(user_id)


@router.post(
    "/import",
    response_model=ConfigDocument,
    responses=BAD_REQUEST,
)
async def import_configs(
    document: ConfigDocument,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConfigStore, Depends(get_config_store)],
) -> ConfigDocument:
    return await store.import_(user_id, document)


@router.get(
    "/{config_id}",
    response_model=ConfigView,
    responses={**BAD_REQUEST, **CONFIG_NOT_FOUND},
)
async def get_config(
    config_id: ConfigIdPath,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConfigStore, Depends(get_config_store)],
) -> ConfigView | JSONResponse:
    _reject_reserved(config_id)
    try:
        config = await store.get(user_id, config_id)
    except UnknownConfigError:
        return _missing()
    return config_view(config)


@router.put(
    "/{config_id}",
    response_model=ConfigView,
    responses=BAD_REQUEST,
)
async def save_config_route(
    config_id: ConfigIdPath,
    body: ConfigInput,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConfigStore, Depends(get_config_store)],
) -> ConfigView:
    _reject_reserved(config_id)
    config = ModelConfig(id=config_id, **body.model_dump())
    saved = await store.save(user_id, config)
    return config_view(saved)


@router.delete(
    "/{config_id}",
    status_code=204,
    responses={**BAD_REQUEST, **CONFIG_NOT_FOUND},
)
async def delete_config_route(
    config_id: ConfigIdPath,
    user_id: Annotated[str, Depends(current_user_id)],
    store: Annotated[ConfigStore, Depends(get_config_store)],
) -> Response:
    _reject_reserved(config_id)
    try:
        await store.delete(user_id, config_id)
    except UnknownConfigError:
        return _missing()
    return Response(status_code=204)
