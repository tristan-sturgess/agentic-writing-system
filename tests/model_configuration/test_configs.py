"""The config document: roles, order, delete, select, import, and ids."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from agentic_writing_system.model_configuration.configs import (
    ROLE_IDS,
    ConfigDocument,
    ModelConfig,
    UnknownConfigError,
    UnknownNodeError,
    delete_config,
    import_document,
    normalize,
    save_config,
    seeded_document,
    select_config,
)
from agentic_writing_system.model_configuration.resolution import resolve


def test_missing_roles_are_filled_and_a_present_role_keeps_its_edits() -> None:
    edited = ModelConfig(
        id="orchestration",
        name="Mine",
        model="custom/model",
        reasoning_effort="high",
        system_prompt_prefix="Be brief.",
    )
    result = normalize(ConfigDocument(configs=[edited], selections={}))
    by_id = {config.id: config for config in result.configs}
    assert list(by_id) == list(ROLE_IDS)
    assert by_id["orchestration"] == edited
    assert by_id["writing"].name == "Writing"
    assert by_id["writing"].model == "z-ai/glm-5.3"
    assert by_id["writing"].reasoning_effort == "low"
    assert by_id["judgment"].model == "anthropic/claude-opus-5.5"
    assert by_id["judgment"].reasoning_effort == "medium"
    assert by_id["structure"].model == "google/gemini-3.5-flash-lite"
    assert by_id["structure"].reasoning_effort == "low"


def test_roles_come_first_then_custom_configs_by_name() -> None:
    edited = ModelConfig(id="orchestration", name="ZZZ", model="custom/model")
    alpha = ModelConfig(id="alpha", name="Alpha", model="m/a")
    bravo = ModelConfig(id="bravo", name="Bravo", model="m/b")
    result = normalize(
        ConfigDocument(configs=[bravo, edited, alpha], selections={"chat": "alpha"})
    )
    assert [config.id for config in result.configs] == [
        "orchestration",
        "writing",
        "judgment",
        "structure",
        "alpha",
        "bravo",
    ]
    assert result.configs[0] == edited
    assert result.selections == {
        "chat": "alpha",
        "narrative": "orchestration",
        "scene_outline": "structure",
        "scene_draft": "writing",
        "scene_critique": "judgment",
        "scene_rewrite": "judgment",
        "judge": "judgment",
        "probe": "structure",
    }


def test_delete_role_restores_the_seed() -> None:
    edited = ModelConfig(
        id="writing",
        name="My writing",
        model="other/model",
        reasoning_effort="high",
    )
    document = delete_config(save_config(seeded_document(), edited), "writing")
    writing = next(config for config in document.configs if config.id == "writing")
    assert writing.name == "Writing"
    assert writing.model == "z-ai/glm-5.3"
    assert writing.reasoning_effort == "low"
    assert writing.system_prompt_prefix == ""


def test_delete_custom_config_drops_selections_and_uses_the_default() -> None:
    custom = ModelConfig(id="drafting", name="Drafting", model="m/d")
    document = select_config(save_config(seeded_document(), custom), "chat", "drafting")
    assert resolve(document, "chat").id == "drafting"
    document = delete_config(document, "drafting")
    assert all(config.id != "drafting" for config in document.configs)
    assert "drafting" not in document.selections.values()
    assert resolve(document, "chat").id == "orchestration"
    with pytest.raises(UnknownConfigError):
        delete_config(document, "drafting")


def test_select_rejects_an_unknown_node_and_an_unknown_config() -> None:
    document = seeded_document()
    with pytest.raises(UnknownNodeError):
        select_config(document, "scene", "orchestration")
    with pytest.raises(UnknownConfigError):
        select_config(document, "chat", "missing")


def test_import_fills_roles_keeps_values_and_drops_bad_selections() -> None:
    imported = ConfigDocument(
        configs=[
            ModelConfig(
                id="judgment",
                name="Harsh",
                model="custom/judge",
                reasoning_effort="high",
            )
        ],
        selections={
            "scene": "orchestration",
            "chat": "missing",
            "judge": "judgment",
        },
    )
    result = import_document(imported)
    by_id = {config.id: config for config in result.configs}
    assert set(ROLE_IDS) <= set(by_id)
    assert by_id["judgment"].name == "Harsh"
    assert by_id["judgment"].model == "custom/judge"
    assert by_id["writing"].model == "z-ai/glm-5.3"
    assert by_id["orchestration"].model == "anthropic/claude-sonnet-5.5"
    assert "scene" not in result.selections
    assert result.selections["chat"] == "orchestration"
    assert result.selections["judge"] == "judgment"
    assert result.selections["probe"] == "structure"


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"configs": [], "selections": {}, "extra": True},
        {
            "configs": [
                {
                    "id": "orchestration",
                    "name": "Orchestration",
                    "model": "m",
                    "temperature": 3,
                }
            ],
            "selections": {},
        },
        {
            "configs": [
                {"id": "dup", "name": "A", "model": "m"},
                {"id": "dup", "name": "B", "model": "m"},
            ],
            "selections": {},
        },
        {"configs": [{"id": "nodes", "name": "N", "model": "m"}], "selections": {}},
        {"configs": [{"id": "ok", "name": " ", "model": "m"}], "selections": {}},
    ],
)
def test_import_rejects_a_schema_violation(payload: object) -> None:
    with pytest.raises(ValidationError):
        ConfigDocument.model_validate(payload)


def test_import_rejects_invalid_json() -> None:
    with pytest.raises(ValidationError):
        ConfigDocument.model_validate_json("{")


@pytest.mark.parametrize("config_id", ["a", "1", "a-b_c", "a" * 64, "orchestration"])
def test_config_id_accepts_the_rule(config_id: str) -> None:
    ModelConfig(id=config_id, name="N", model="m")


@pytest.mark.parametrize(
    "config_id",
    ["", "A", "aB", "-ab", "_ab", "has space", "a" * 65, "nodes", "export", "import"],
)
def test_config_id_rejects_the_rule(config_id: str) -> None:
    with pytest.raises(ValidationError):
        ModelConfig(id=config_id, name="N", model="m")
