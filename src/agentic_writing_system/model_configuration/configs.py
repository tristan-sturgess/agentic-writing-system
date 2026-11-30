"""Config documents, the four roles, and the edits applied to a document.

This module does not touch storage. Load and save put the four roles back,
order the configs, and fill default selections; the store calls these functions
and writes the result.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Annotated, Literal, Self

if TYPE_CHECKING:
    from agentic_writing_system.model_configuration.registry import Node

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.functional_validators import AfterValidator

ReasoningEffort = Literal["minimal", "low", "medium", "high", "xhigh", "max"]

# 1 to 64 characters, starting with a letter or a digit. The path names under
# /configs are reserved so a config id cannot shadow them.
CONFIG_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"
_CONFIG_ID_RE = re.compile(CONFIG_ID_PATTERN)
RESERVED_CONFIG_IDS: frozenset[str] = frozenset({"nodes", "export", "import"})

ROLE_IDS: tuple[str, ...] = ("orchestration", "writing", "judgment", "structure")


def validate_config_id(value: str) -> str:
    """Reject an id the config routes could not address."""
    if value in RESERVED_CONFIG_IDS or _CONFIG_ID_RE.fullmatch(value) is None:
        msg = (
            "A config id is 1 to 64 characters, lowercase letters, digits, "
            "'-' and '_', starting with a letter or a digit, and is not "
            "nodes, export, or import."
        )
        raise ValueError(msg)
    return value


def _non_blank(value: str) -> str:
    if value.strip() == "":
        msg = "must not be blank"
        raise ValueError(msg)
    return value


ConfigId = Annotated[str, AfterValidator(validate_config_id)]
NonBlank = Annotated[str, AfterValidator(_non_blank)]


class UnknownConfigError(Exception):
    """The document has no config with this id."""

    def __init__(self, config_id: str) -> None:
        self.config_id = config_id
        super().__init__(f"No config '{config_id}'.")


class UnknownNodeError(Exception):
    """The node id is not in the registry."""

    def __init__(self, node_id: str) -> None:
        self.node_id = node_id
        super().__init__(f"No registered node '{node_id}'.")


class ModelConfig(BaseModel):
    """One model config. Node selections store `id`, not the model name."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: ConfigId = Field(
        description=(
            "Stable id. Node selections store this, not the model name. "
            "1 to 64 characters: lowercase letters, digits, '-' and '_', "
            "starting with a letter or a digit. nodes, export, and import "
            "are reserved."
        )
    )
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


class ConfigDocument(BaseModel):
    """One user's configs and node selections.

    This is the export and import file: one JSON object, with no key in it.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    configs: list[ModelConfig] = Field(
        description=(
            "The user's configs. The four roles come first, in the order "
            "orchestration, writing, judgment, structure, then other configs "
            "by name."
        )
    )
    selections: dict[str, str] = Field(
        description=(
            "Node id to the config id that node uses. A selection whose node "
            "is not registered, or whose config is not in configs, is dropped "
            "on load and save. A registered node with no selection is filled "
            "with that node's default."
        )
    )

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        seen: set[str] = set()
        for config in self.configs:
            if config.id in seen:
                msg = "config ids must be unique"
                raise ValueError(msg)
            seen.add(config.id)
        return self


def _role(
    role_id: str,
    name: str,
    model: str,
    reasoning_effort: ReasoningEffort,
) -> ModelConfig:
    return ModelConfig(
        id=role_id,
        name=name,
        model=model,
        reasoning_effort=reasoning_effort,
    )


# The models version 2 settled on. They give the store a starting value.
_SEEDS: dict[str, ModelConfig] = {
    "orchestration": _role(
        "orchestration",
        "Orchestration",
        "anthropic/claude-sonnet-5",
        "medium",
    ),
    "writing": _role(
        "writing",
        "Writing",
        "openai/gpt-5.6-luna",
        "low",
    ),
    "judgment": _role(
        "judgment",
        "Judgment",
        "anthropic/claude-sonnet-5",
        "medium",
    ),
    "structure": _role(
        "structure",
        "Structure",
        "google/gemini-3.5-flash-lite",
        "low",
    ),
}


def seed_for(role_id: str) -> ModelConfig:
    """The seed config for a role id."""
    try:
        return _SEEDS[role_id]
    except KeyError as exc:
        msg = f"{role_id} is not a role"
        raise ValueError(msg) from exc


def is_role(config_id: str) -> bool:
    """True for the four role ids."""
    return config_id in ROLE_IDS


def _nodes() -> tuple[Node, ...]:
    # Imported lazily: the registry imports this module for the document types.
    from agentic_writing_system.model_configuration.registry import NODES

    return NODES


def normalize(document: ConfigDocument) -> ConfigDocument:
    """Put the four roles back, order configs, and fill default selections.

    A role that is present keeps its edits. Custom configs follow, ordered by
    name and then id. A selection whose node is not registered, or whose config
    does not exist, is dropped. Each registered node then has a selection: the
    one in the document when that config exists, otherwise the node's registry
    default.
    """
    by_id = {config.id: config for config in document.configs}
    roles: list[ModelConfig] = []
    for role_id in ROLE_IDS:
        present = by_id.pop(role_id, None)
        roles.append(seed_for(role_id) if present is None else present)
    custom = sorted(by_id.values(), key=lambda config: (config.name, config.id))
    configs = roles + custom
    existing = {config.id for config in configs}

    selections: dict[str, str] = {}
    for node in _nodes():
        chosen = document.selections.get(node.node_id)
        if chosen is not None and chosen in existing:
            selections[node.node_id] = chosen
        else:
            selections[node.node_id] = node.default_config_id
    return ConfigDocument(configs=configs, selections=selections)


def seeded_document() -> ConfigDocument:
    """The document a user has before they change anything."""
    return normalize(ConfigDocument(configs=[], selections={}))


def _with_roles(document: ConfigDocument) -> ConfigDocument:
    """The normalized document edits are applied to.

    Roles are filled first, so a role id is never an unknown config.
    """
    return normalize(document)


def save_config(document: ConfigDocument, config: ModelConfig) -> ConfigDocument:
    """Create or update one config by id. Saving a role id edits that role."""
    current = _with_roles(document)
    configs = [config if item.id == config.id else item for item in current.configs]
    if config.id not in {item.id for item in current.configs}:
        configs.append(config)
    return normalize(ConfigDocument(configs=configs, selections=current.selections))


def delete_config(document: ConfigDocument, config_id: str) -> ConfigDocument:
    """Restore a role's seed, or remove another config and the selections on it.

    A role id is always present after the document is normalized. Any other id
    the document does not have raises `UnknownConfigError`.
    """
    current = _with_roles(document)
    if config_id not in {item.id for item in current.configs}:
        raise UnknownConfigError(config_id)
    if is_role(config_id):
        configs = [
            seed_for(config_id) if item.id == config_id else item
            for item in current.configs
        ]
        selections = dict(current.selections)
    else:
        configs = [item for item in current.configs if item.id != config_id]
        selections = {
            node_id: chosen
            for node_id, chosen in current.selections.items()
            if chosen != config_id
        }
    return normalize(ConfigDocument(configs=configs, selections=selections))


def select_config(
    document: ConfigDocument, node_id: str, config_id: str
) -> ConfigDocument:
    """Point a registered node at a config that is in the document."""
    from agentic_writing_system.model_configuration.registry import node_by_id

    current = _with_roles(document)
    if node_by_id(node_id) is None:
        raise UnknownNodeError(node_id)
    if config_id not in {item.id for item in current.configs}:
        raise UnknownConfigError(config_id)
    selections = dict(current.selections)
    selections[node_id] = config_id
    return normalize(
        ConfigDocument(configs=list(current.configs), selections=selections)
    )


def import_document(document: ConfigDocument) -> ConfigDocument:
    """Replace a document: the caller discards the previous one, then this runs.

    Missing roles are filled from the seeds. Roles in the import keep the
    imported values. A bad selection is dropped.
    """
    return normalize(document)
