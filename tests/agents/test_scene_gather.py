"""The gather step: reading order, siblings, and the four nearest units."""

from agentic_writing_system.agents.scene.gather import gather_material
from agentic_writing_system.story_bible.records import (
    Entity,
    NarrativeUnit,
    StoryDocument,
)


def _unit(unit_id: str, title: str, **fields: object) -> NarrativeUnit:
    return NarrativeUnit(id=unit_id, title=title, **fields)


def test_gather_uses_reading_order_and_keeps_four_neighbors() -> None:
    leaf = _unit(
        "unit_leaf",
        "The Gate",
        summary="Mara reaches the gate.",
        notes="Keep it short.",
        brief="Mara leaves. She does not stay.",
        subject_ids=["entity_mara"],
    )
    document = StoryDocument(
        writing_style="Plain and close.",
        tone="Quiet.",
        unit_ids=["unit_act"],
        entities=[Entity(id="entity_mara", name="Mara")],
        units=[
            _unit(
                "unit_act",
                "Act One",
                summary="The first act.",
                brief="Begin.",
                child_ids=["unit_chapter", "unit_mid", "unit_tail", "unit_dropped"],
            ),
            _unit(
                "unit_chapter",
                "The Chapter",
                summary="The departure.",
                brief="One night.",
                child_ids=[
                    "unit_far",
                    "unit_before",
                    "unit_leaf",
                    "unit_after",
                    "unit_near",
                ],
            ),
            _unit(
                "unit_far",
                "Far Left",
                summary="Earlier.",
                brief="A memory.",
                subject_ids=["entity_mara"],
            ),
            _unit(
                "unit_before",
                "Before",
                summary="The night.",
                brief="Wait.",
                prose="The night before.",
            ),
            leaf,
            _unit(
                "unit_after",
                "After",
                summary="The road ahead.",
                brief="She walks.",
                prose="SECRET NEXT PROSE",
            ),
            _unit(
                "unit_near",
                "Near Right",
                summary="Just after.",
                brief="A glance.",
                subject_ids=["entity_mara"],
            ),
            _unit(
                "unit_mid",
                "Mid Hour",
                summary="Another hour.",
                brief="Remember.",
                subject_ids=["entity_mara"],
            ),
            _unit(
                "unit_tail",
                "Tail Hour",
                summary="Later.",
                brief="Still her.",
                subject_ids=["entity_mara"],
            ),
            _unit(
                "unit_dropped",
                "Dropped Hour",
                summary="Too far.",
                brief="Not this one.",
                subject_ids=["entity_mara"],
            ),
        ],
    )

    text = gather_material(document, leaf)

    assert "brief: Mara leaves. She does not stay." in text
    assert "notes: Keep it short." in text
    assert text.index("title: The Chapter") < text.index("title: Act One")
    assert "writing_style: Plain and close." in text
    assert "tone: Quiet." in text
    assert "name: Mara" in text
    assert "Previous sibling unit_before" in text
    assert "The night before." in text
    assert "Previous sibling unit_before, a plan" not in text
    assert "Next sibling unit_after\n" in text
    assert "Next sibling unit_after, a plan" not in text
    assert "summary: The road ahead." in text
    assert "SECRET NEXT PROSE" not in text
    for title in ("Far Left", "Near Right", "Mid Hour", "Tail Hour"):
        assert f"title: {title}" in text
        assert f"{title}" in text
    assert "Dropped Hour" not in text
    assert "Unit unit_far, a plan" in text
    assert "prose:" not in text.split("Previous sibling unit_before", 1)[0]


def test_a_section_sees_the_scene_and_a_sibling_already_written() -> None:
    document = StoryDocument(
        writing_style="Plain and close.",
        tone="Quiet.",
        unit_ids=["unit_scene", "unit_next"],
        units=[
            _unit(
                "unit_scene",
                "The gate",
                type="scene",
                brief="One stretch at the gate.",
                prose="DO NOT USE SCENE PROSE",
                child_ids=["unit_meet", "unit_banter", "unit_fight"],
            ),
            _unit(
                "unit_meet",
                "They meet",
                type="section",
                brief="They arrive.",
                prose="They met.",
            ),
            _unit(
                "unit_banter",
                "They banter",
                type="section",
                brief="Keep the joke.",
            ),
            _unit(
                "unit_fight",
                "They fight",
                type="section",
                brief="End it.",
                prose="They fought.",
            ),
            _unit(
                "unit_next",
                "After",
                type="scene",
                brief="The road.",
                child_ids=["unit_walk"],
            ),
            _unit(
                "unit_walk",
                "The walk",
                type="section",
                brief="She walks.",
                prose="SECRET NEXT PROSE",
            ),
        ],
    )
    banter = next(unit for unit in document.units if unit.id == "unit_banter")
    text = gather_material(document, banter)

    assert "Scene unit_scene" in text
    assert "brief: One stretch at the gate." in text
    assert "DO NOT USE SCENE PROSE" not in text
    assert "They met." in text
    assert "They fought." in text
    assert "brief: Keep the joke." in text
    assert "Write this section." not in text
    assert "SECRET NEXT PROSE" not in text
    assert "Next sibling unit_next, a plan" in text
    assert "title: The walk" in text
