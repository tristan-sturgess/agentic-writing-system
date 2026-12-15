"""Expectation predicates against a story document. No model, no store."""

from __future__ import annotations

from agentic_writing_system.evaluations.expectations import evaluate_expectations
from agentic_writing_system.evaluations.models import Expectation
from agentic_writing_system.evaluations.normalize import normalize_text
from agentic_writing_system.story_bible.records import (
    Assertion,
    Entity,
    Event,
    NarrativeUnit,
    Property,
    StoryDocument,
)


def _cast() -> StoryDocument:
    return StoryDocument(
        entities=[
            Entity(id="mara", name="Mara"),
            Entity(id="elias", name="ELIAS"),
            Entity(id="senna", name="Senna."),
        ],
        properties=[
            Property(
                id="job",
                entity_id="mara",
                statement="Mara is a cartographer.",
            )
        ],
        assertions=[
            Assertion(
                id="trust",
                statement="Mara trusts Elias.",
                entity_ids=["mara", "elias"],
            )
        ],
    )


def test_normalization_folds_case_accents_and_punctuation() -> None:
    assert normalize_text("Mara") == normalize_text("MARA")
    assert normalize_text("Mara") == normalize_text("Mara.")
    assert normalize_text("Élias") == normalize_text("elias")
    assert normalize_text("Mara") != normalize_text("Maria")


def test_named_cast_passes_when_the_normalized_records_exist() -> None:
    checks = evaluate_expectations(
        [
            Expectation(entity_named="Mara"),
            Expectation(entity_named="Elias"),
            Expectation(
                property_entity="Mara",
                property_containing="Mara is a cartographer",
            ),
            Expectation(assertion_linking=["Mara", "Elias"]),
        ],
        _cast(),
        after_message=None,
    )
    assert [check.status for check in checks] == ["pass", "pass", "pass", "pass"]
    assert all(check.detail == "" for check in checks)


def test_a_missing_name_and_a_short_count_fail_with_what_was_found() -> None:
    document = StoryDocument(entities=[Entity(id="mara", name="Mara")])
    checks = evaluate_expectations(
        [
            Expectation(entity_named="Senna"),
            Expectation(min_entities=3),
        ],
        document,
        after_message=None,
    )
    assert checks[0].status == "fail"
    assert "Senna" in checks[0].detail
    assert "Mara" in checks[0].detail
    assert checks[1].status == "fail"
    assert "Found 1" in checks[1].detail


def test_two_entities_that_normalize_together_are_ambiguous() -> None:
    document = StoryDocument(
        entities=[
            Entity(id="a", name="Mara"),
            Entity(id="b", name="MARA"),
        ]
    )
    checks = evaluate_expectations(
        [Expectation(entity_named="Mara")],
        document,
        after_message=None,
    )
    assert checks[0].status == "fail"
    assert "More than one" in checks[0].detail


def test_a_predicate_runs_only_after_the_message_it_names() -> None:
    early = evaluate_expectations(
        [
            Expectation(after_message=1, entity_named="Mara"),
            Expectation(after_message=2, entity_named="Senna"),
        ],
        _cast(),
        after_message=1,
    )
    assert len(early) == 1
    assert early[0].name == "entity_named:Mara"
    assert early[0].after_message == 1
    assert early[0].status == "pass"


def test_a_leaf_depicts_a_subject_and_a_brief_can_contain_a_phrase() -> None:
    document = StoryDocument(
        entities=[Entity(id="mara", name="Mara")],
        events=[Event(id="departure", title="The departure", entity_ids=["mara"])],
        units=[
            NarrativeUnit(
                id="act",
                title="Act",
                child_ids=["dock"],
            ),
            NarrativeUnit(
                id="dock",
                title="The dock",
                brief="Mara must not name the ship.",
                subject_ids=["departure"],
            ),
        ],
        unit_ids=["act"],
    )
    checks = evaluate_expectations(
        [
            Expectation(leaf_depicts="The departure"),
            Expectation(min_units=2),
            Expectation(unit_brief_containing="must not name the ship"),
            Expectation(leaf_depicts="The letter"),
        ],
        document,
        after_message=None,
    )
    assert [check.status for check in checks] == ["pass", "pass", "pass", "fail"]
    assert checks[0].name == "leaf_depicts:The departure"
    assert "The letter" in checks[3].detail
