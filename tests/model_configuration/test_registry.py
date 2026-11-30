"""Resolution: selection, registry default, orchestration, unknown node."""

from __future__ import annotations

from agentic_writing_system.model_configuration.configs import (
    ConfigDocument,
    ModelConfig,
)
from agentic_writing_system.model_configuration.resolution import resolve

_ORCHESTRATION = ModelConfig(
    id="orchestration",
    name="Orchestration",
    model="anthropic/claude-sonnet-5",
    reasoning_effort="medium",
)
_WRITING = ModelConfig(
    id="writing", name="Writing", model="openai/gpt-5.6-luna", reasoning_effort="low"
)
_JUDGMENT = ModelConfig(
    id="judgment",
    name="Judgment",
    model="anthropic/claude-sonnet-5",
    reasoning_effort="medium",
)
_CUSTOM = ModelConfig(id="drafting", name="Drafting", model="custom/draft")


def test_resolution_uses_selection_then_default_then_orchestration() -> None:
    selected = ConfigDocument(
        configs=[_ORCHESTRATION, _WRITING, _JUDGMENT, _CUSTOM],
        selections={"chat": "drafting"},
    )
    assert resolve(selected, "chat") == _CUSTOM

    defaulted = ConfigDocument(
        configs=[_ORCHESTRATION, _WRITING, _JUDGMENT],
        selections={},
    )
    assert resolve(defaulted, "judge") == _JUDGMENT

    missing_default = ConfigDocument(
        configs=[_ORCHESTRATION, _WRITING],
        selections={"judge": "judgment"},
    )
    assert resolve(missing_default, "judge") == _ORCHESTRATION


def test_unknown_node_resolves_to_orchestration() -> None:
    document = ConfigDocument(
        configs=[_ORCHESTRATION, _WRITING],
        selections={"scene": "writing"},
    )
    assert resolve(document, "scene") == _ORCHESTRATION
