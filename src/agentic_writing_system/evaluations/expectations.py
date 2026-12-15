"""Evaluate a fixture's predicates against a story document.

The checker calls no model. A miss is a check row. It does not stop the run.
"""

from __future__ import annotations

from uuid import uuid4

from agentic_writing_system.evaluations.models import Check, Expectation
from agentic_writing_system.evaluations.normalize import normalize_text
from agentic_writing_system.story_bible.records import Entity, StoryDocument


def check_name(expectation: Expectation) -> str:
    """The stable name two runs line a predicate up on."""
    if expectation.entity_named is not None:
        return f"entity_named:{expectation.entity_named}"
    if expectation.min_entities is not None:
        return f"min_entities:{expectation.min_entities}"
    if expectation.min_assertions is not None:
        return f"min_assertions:{expectation.min_assertions}"
    if expectation.min_events is not None:
        return f"min_events:{expectation.min_events}"
    if expectation.min_arcs is not None:
        return f"min_arcs:{expectation.min_arcs}"
    if expectation.min_units is not None:
        return f"min_units:{expectation.min_units}"
    if expectation.leaf_depicts is not None:
        return f"leaf_depicts:{expectation.leaf_depicts}"
    if expectation.unit_brief_containing is not None:
        return f"unit_brief_containing:{expectation.unit_brief_containing}"
    if expectation.assertion_linking is not None:
        joined = "+".join(expectation.assertion_linking)
        return f"assertion_linking:{joined}"
    if expectation.property_containing is not None:
        entity = expectation.property_entity or ""
        return f"property_containing:{entity}:{expectation.property_containing}"
    if expectation.event_titled is not None:
        return f"event_titled:{expectation.event_titled}"
    if expectation.arc_titled is not None:
        return f"arc_titled:{expectation.arc_titled}"
    msg = "an expectation has no predicate"
    raise ValueError(msg)


def evaluate_expectations(
    expectations: list[Expectation],
    document: StoryDocument,
    *,
    after_message: int | None,
) -> list[Check]:
    """The predicates that follow this message, against the story as it is now.

    ``after_message`` none selects the predicates that name no message, which
    follow the last one. A predicate that names another message is skipped.
    """
    selected = [item for item in expectations if item.after_message == after_message]
    return [_one(item, document) for item in selected]


def _one(expectation: Expectation, document: StoryDocument) -> Check:
    detail = _detail(expectation, document)
    return Check(
        check_id=str(uuid4()),
        name=check_name(expectation),
        after_message=expectation.after_message,
        status="pass" if detail == "" else "fail",
        detail=detail,
    )


def _detail(expectation: Expectation, document: StoryDocument) -> str:
    if expectation.entity_named is not None:
        return _named_entity(document, expectation.entity_named)
    if expectation.min_entities is not None:
        return _at_least("entities", len(document.entities), expectation.min_entities)
    if expectation.min_assertions is not None:
        return _at_least(
            "assertions", len(document.assertions), expectation.min_assertions
        )
    if expectation.min_events is not None:
        return _at_least("events", len(document.events), expectation.min_events)
    if expectation.min_arcs is not None:
        return _at_least("arcs", len(document.arcs), expectation.min_arcs)
    if expectation.min_units is not None:
        return _at_least("units", len(document.units), expectation.min_units)
    if expectation.leaf_depicts is not None:
        return _leaf_depicts(document, expectation.leaf_depicts)
    if expectation.unit_brief_containing is not None:
        return _brief_containing(document, expectation.unit_brief_containing)
    if expectation.assertion_linking is not None:
        return _linking(document, expectation.assertion_linking)
    if expectation.property_containing is not None:
        return _property(
            document,
            expectation.property_entity or "",
            expectation.property_containing,
        )
    if expectation.event_titled is not None:
        return _titled(
            "event",
            [event.title for event in document.events],
            expectation.event_titled,
        )
    if expectation.arc_titled is not None:
        return _titled(
            "arc",
            [arc.title for arc in document.arcs],
            expectation.arc_titled,
        )
    return "The expectation has no predicate."


def _named_entity(document: StoryDocument, name: str) -> str:
    wanted = normalize_text(name)
    matches = [
        entity for entity in document.entities if normalize_text(entity.name) == wanted
    ]
    if len(matches) > 1:
        ids = ", ".join(entity.id for entity in matches)
        return f"More than one entity normalizes to {name!r}: {ids}."
    if not matches:
        found = ", ".join(entity.name for entity in document.entities) or "none"
        return f"No entity named {name!r}. Entities: {found}."
    return ""


def _subject_label(document: StoryDocument, record_id: str) -> str:
    for entity in document.entities:
        if entity.id == record_id:
            return normalize_text(entity.name)
    for event in document.events:
        if event.id == record_id:
            return normalize_text(event.title)
    for arc in document.arcs:
        if arc.id == record_id:
            return normalize_text(arc.title)
    for unit in document.units:
        if unit.id == record_id:
            return normalize_text(unit.title)
    return ""


def _leaf_depicts(document: StoryDocument, name: str) -> str:
    wanted = normalize_text(name)
    for unit in document.units:
        if unit.child_ids:
            continue
        labels = [
            _subject_label(document, subject_id) for subject_id in unit.subject_ids
        ]
        if wanted in labels:
            return ""
    return f"No leaf depicts {name!r}."


def _brief_containing(document: StoryDocument, phrase: str) -> str:
    wanted = normalize_text(phrase)
    briefs = [unit.brief for unit in document.units]
    if any(wanted in normalize_text(brief) for brief in briefs):
        return ""
    found = "; ".join(brief for brief in briefs if brief) or "none"
    return f"No unit brief contains {phrase!r}. Briefs: {found}."


def _at_least(kind: str, found: int, minimum: int) -> str:
    if found >= minimum:
        return ""
    return f"Expected at least {minimum} {kind}. Found {found}."


def _entities_by_name(document: StoryDocument, name: str) -> list[Entity]:
    wanted = normalize_text(name)
    return [
        entity for entity in document.entities if normalize_text(entity.name) == wanted
    ]


def _linking(document: StoryDocument, names: list[str]) -> str:
    groups: list[set[str]] = []
    for name in names:
        matches = _entities_by_name(document, name)
        if len(matches) > 1:
            return f"More than one entity normalizes to {name!r}."
        if not matches:
            return f"No entity named {name!r} to link."
        groups.append({matches[0].id})
    needed = set().union(*groups) if groups else set()
    for assertion in document.assertions:
        if needed <= set(assertion.entity_ids):
            return ""
    listed = ", ".join(names)
    return f"No assertion names {listed}."


def _property(document: StoryDocument, entity_name: str, phrase: str) -> str:
    matches = _entities_by_name(document, entity_name)
    if len(matches) > 1:
        return f"More than one entity normalizes to {entity_name!r}."
    if not matches:
        return f"No entity named {entity_name!r} to carry the property."
    entity_id = matches[0].id
    wanted = normalize_text(phrase)
    statements = [
        prop.statement for prop in document.properties if prop.entity_id == entity_id
    ]
    if any(wanted in normalize_text(statement) for statement in statements):
        return ""
    found = "; ".join(statements) or "none"
    return f"No property of {entity_name!r} contains {phrase!r}. Properties: {found}."


def _titled(kind: str, titles: list[str], title: str) -> str:
    wanted = normalize_text(title)
    matches = [item for item in titles if normalize_text(item) == wanted]
    if len(matches) > 1:
        return f"More than one {kind} normalizes to {title!r}."
    if not matches:
        found = ", ".join(titles) or "none"
        return f"No {kind} titled {title!r}. Titles: {found}."
    return ""
