"""Wire models for configs, the API key, and the model catalog."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from agentic_writing_system.model_configuration.configs import (
    ConfigId,
    ModelConfig,
    NonBlank,
    ReasoningEffort,
    is_role,
)

_FORBID = ConfigDict(extra="forbid")
_SENT_WHOLE = ConfigDict(
    extra="forbid", json_schema_serialization_defaults_required=True
)


class ConfigInput(BaseModel):
    """The fields of a config, without `id` or `is_role`. The path carries the id."""

    model_config = _FORBID

    name: NonBlank = Field(description="Label shown to the user.")
    model: NonBlank = Field(
        description="OpenRouter model id, such as anthropic/claude-sonnet-5."
    )
    temperature: float | None = Field(
        default=None,
        ge=0,
        le=2,
        description=(
            "Sampling temperature, from 0 to 2 inclusive. Null or omitted "
            "means the provider default."
        ),
    )
    reasoning_effort: ReasoningEffort | None = Field(
        default=None,
        description=(
            "OpenRouter reasoning effort: minimal, low, medium, high, xhigh, "
            "or max. Null or omitted means no reasoning parameter is sent."
        ),
    )
    max_tokens: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Cap on output tokens. Null or omitted means no cap. When set, "
            "it is at least 1."
        ),
    )
    system_prompt_prefix: str = Field(
        default="",
        description=(
            "Standing text for every call that uses this config. Empty means no prefix."
        ),
    )


class ConfigView(BaseModel):
    """A config as the config routes return it, including whether it is a role."""

    model_config = _SENT_WHOLE

    id: str = Field(
        description=("Stable id. Node selections store this, not the model name.")
    )
    name: str = Field(description="Label shown to the user.")
    model: str = Field(
        description="OpenRouter model id, such as anthropic/claude-sonnet-5."
    )
    temperature: float | None = Field(
        description=(
            "Sampling temperature, from 0 to 2 inclusive. Null means the "
            "provider default."
        )
    )
    reasoning_effort: ReasoningEffort | None = Field(
        description=(
            "OpenRouter reasoning effort: minimal, low, medium, high, xhigh, "
            "or max. Null means no reasoning parameter is sent."
        )
    )
    max_tokens: int | None = Field(
        description=(
            "Cap on output tokens. Null means no cap. When set, it is at least 1."
        )
    )
    system_prompt_prefix: str = Field(
        description=(
            "Standing text for every call that uses this config. Empty means no prefix."
        )
    )
    is_role: bool = Field(
        description=(
            "True for the four roles. Deleting a role restores its seed; "
            "deleting any other config removes it."
        )
    )


class ConfigList(BaseModel):
    """`GET /configs`."""

    model_config = _SENT_WHOLE

    configs: list[ConfigView] = Field(
        description=(
            "The four roles in the order orchestration, writing, judgment, "
            "structure, then the other configs by name."
        )
    )


class NodeSelection(BaseModel):
    """`PUT /configs/nodes/{node_id}`."""

    model_config = _FORBID

    config_id: ConfigId = Field(description="The config this node should use.")


class NodeView(BaseModel):
    """One registered node and the config the acting user resolves it to."""

    model_config = _SENT_WHOLE

    node_id: str = Field(description="Stable id stored in the selections map.")
    label: str = Field(description="Name shown to the user.")
    description: str = Field(
        description="One sentence on what the node does, shown with the selector."
    )
    default_config_id: str = Field(
        description="Role used when the user has no selection for this node."
    )
    config_id: str = Field(
        description="The config this node resolves to for the acting user."
    )


class NodeList(BaseModel):
    """`GET /configs/nodes`."""

    model_config = _SENT_WHOLE

    nodes: list[NodeView] = Field(
        description="The registered nodes, in registry order."
    )


class KeyState(BaseModel):
    """Whether the acting user has an API key stored. Never the key."""

    model_config = _SENT_WHOLE

    set: bool = Field(
        description=(
            "True when an API key is stored for the acting user. The key "
            "itself is never returned."
        )
    )


class KeyUpdate(BaseModel):
    """`PUT /key`. The key is stored and never echoed."""

    model_config = _FORBID

    key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        description=(
            "The acting user's OpenRouter API key. Whitespace around it is "
            "removed, and it must then be non-empty. It is stored and is never "
            "returned, logged, or repeated in an error."
        ),
    )


class CatalogModelView(BaseModel):
    """One model in the catalog."""

    model_config = _SENT_WHOLE

    id: str = Field(description="The OpenRouter model id.")
    name: str = Field(description="The model's display name.")


class ModelCatalogView(BaseModel):
    """`GET /models`."""

    model_config = _SENT_WHOLE

    models: list[CatalogModelView] = Field(
        description="The catalog, each model's id and display name, sorted by name."
    )
    fetched_at: datetime = Field(
        description="When the service fetched this list from OpenRouter, in UTC."
    )


def config_view(config: ModelConfig) -> ConfigView:
    """The wire config, with `is_role` for the four role ids."""
    return ConfigView(
        id=config.id,
        name=config.name,
        model=config.model,
        temperature=config.temperature,
        reasoning_effort=config.reasoning_effort,
        max_tokens=config.max_tokens,
        system_prompt_prefix=config.system_prompt_prefix,
        is_role=is_role(config.id),
    )
