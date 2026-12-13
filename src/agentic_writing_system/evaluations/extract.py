"""The slice of a bible a presence probe is allowed to see.

Ids, spans, and prose stay out. The extract is recomputed. It is not stored.
"""

from __future__ import annotations

from agentic_writing_system.story_bible.records import StoryDocument


def bible_extract(document: StoryDocument) -> str:
    """Names, notes, statements, and titles, one line each."""
    lines: list[str] = []
    names = {entity.id: entity.name for entity in document.entities}
    event_titles = {event.id: event.title for event in document.events}
    arc_titles = {arc.id: arc.title for arc in document.arcs}
    for entity in document.entities:
        notes = f" — {entity.notes}" if entity.notes else ""
        lines.append(f"Entity: {entity.name}{notes}")
    for prop in document.properties:
        owner = names.get(prop.entity_id, prop.entity_id)
        lines.append(f"Property of {owner}: {prop.statement}")
    for assertion in document.assertions:
        participants = [
            *[names.get(item, item) for item in assertion.entity_ids],
            *[event_titles.get(item, item) for item in assertion.event_ids],
            *[arc_titles.get(item, item) for item in assertion.arc_ids],
        ]
        who = ", ".join(participants)
        lines.append(f"Assertion among {who}: {assertion.statement}")
    for event in document.events:
        lines.append(f"Event: {event.title}")
    for arc in document.arcs:
        lines.append(f"Arc: {arc.title}")
    if not lines:
        return "(The extract is empty. Nothing in it is present.)"
    return "\n".join(lines)
