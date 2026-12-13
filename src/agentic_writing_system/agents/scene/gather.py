"""The material a scene run shows its nodes. No model is called."""

from __future__ import annotations

from agentic_writing_system.story_bible.records import (
    NarrativeUnit,
    Record,
    StoryDocument,
)

_OTHERS = 4


def gather_material(document: StoryDocument, unit: NarrativeUnit) -> str:
    """The text the outline, the draft, and the critique are given.

    The unit's own prose is not included. A neighboring unit's prose is
    included only for the previous sibling, and only when that prose is
    non-empty. Reading order is the unit tree.
    """
    by_id = {item.id: item for item in document.units}
    previous, following = _siblings(document, unit.id)
    sections = [
        _this_unit(unit),
        _above(document, unit.id),
        _story(document),
        _subjects(document, unit),
        _previous(by_id.get(previous) if previous else None),
        _next(by_id.get(following) if following else None),
        _others(document, unit, previous, following),
    ]
    return "\n\n".join(section for section in sections if section)


def _this_unit(unit: NarrativeUnit) -> str:
    return "\n".join(
        [
            f"This unit {unit.id}",
            f"title: {unit.title}",
            f"summary: {unit.summary}",
            f"notes: {unit.notes}",
            f"brief: {unit.brief}",
        ]
    )


def _above(document: StoryDocument, unit_id: str) -> str:
    ancestors = _ancestors(document, unit_id)
    if not ancestors:
        return ""
    blocks = ["Units above this one, parent first"]
    for unit in ancestors:
        blocks.append(
            "\n".join(
                [
                    f"Unit {unit.id}",
                    f"title: {unit.title}",
                    f"summary: {unit.summary}",
                    f"brief: {unit.brief}",
                ]
            )
        )
    return "\n".join(blocks)


def _story(document: StoryDocument) -> str:
    return "\n".join(
        [
            "Story",
            f"writing_style: {document.writing_style}",
            f"tone: {document.tone}",
        ]
    )


def _subjects(document: StoryDocument, unit: NarrativeUnit) -> str:
    if not unit.subject_ids:
        return ""
    blocks = ["Records this unit is about"]
    for record_id in unit.subject_ids:
        record = _find(document, record_id)
        if record is None:
            blocks.append(f"{record_id} is not in the story.")
        else:
            blocks.append(_record_text(record))
    return "\n".join(blocks)


def _previous(unit: NarrativeUnit | None) -> str:
    if unit is None:
        return ""
    if unit.prose:
        return "\n".join([f"Previous sibling {unit.id}", "prose:", unit.prose])
    return _plan(f"Previous sibling {unit.id}, a plan", unit)


def _next(unit: NarrativeUnit | None) -> str:
    if unit is None:
        return ""
    if unit.prose:
        return _plan(f"Next sibling {unit.id}", unit)
    return _plan(f"Next sibling {unit.id}, a plan", unit)


def _others(
    document: StoryDocument,
    unit: NarrativeUnit,
    previous: str | None,
    following: str | None,
) -> str:
    chosen = _nearest(document, unit, previous, following)
    if not chosen:
        return ""
    blocks = ["Other units that share a subject"]
    for other in chosen:
        if other.prose:
            blocks.append(_plan(f"Unit {other.id}", other))
        else:
            blocks.append(_plan(f"Unit {other.id}, a plan", other))
    return "\n".join(blocks)


def _plan(heading: str, unit: NarrativeUnit) -> str:
    return "\n".join(
        [
            heading,
            f"title: {unit.title}",
            f"summary: {unit.summary}",
            f"brief: {unit.brief}",
        ]
    )


def _nearest(
    document: StoryDocument,
    unit: NarrativeUnit,
    previous: str | None,
    following: str | None,
) -> list[NarrativeUnit]:
    if not unit.subject_ids:
        return []
    order = _reading_order(document)
    index = {unit_id: position for position, unit_id in enumerate(order)}
    if unit.id not in index:
        return []
    here = index[unit.id]
    subjects = set(unit.subject_ids)
    excluded = {unit.id, previous, following}
    candidates = [
        other
        for other in document.units
        if other.id in index
        and other.id not in excluded
        and not subjects.isdisjoint(other.subject_ids)
    ]
    candidates.sort(key=lambda other: (abs(index[other.id] - here), index[other.id]))
    return candidates[:_OTHERS]


def _reading_order(document: StoryDocument) -> list[str]:
    by_id = {unit.id: unit for unit in document.units}
    order: list[str] = []

    def walk(unit_id: str) -> None:
        order.append(unit_id)
        unit = by_id.get(unit_id)
        if unit is None:
            return
        for child_id in unit.child_ids:
            walk(child_id)

    for root_id in document.unit_ids:
        walk(root_id)
    return order


def _siblings(document: StoryDocument, unit_id: str) -> tuple[str | None, str | None]:
    lists = [list(document.unit_ids)]
    lists.extend(list(unit.child_ids) for unit in document.units)
    for ids in lists:
        if unit_id not in ids:
            continue
        index = ids.index(unit_id)
        previous = ids[index - 1] if index > 0 else None
        following = ids[index + 1] if index + 1 < len(ids) else None
        return previous, following
    return None, None


def _ancestors(document: StoryDocument, unit_id: str) -> list[NarrativeUnit]:
    parent_of = {
        child_id: unit for unit in document.units for child_id in unit.child_ids
    }
    found: list[NarrativeUnit] = []
    current = parent_of.get(unit_id)
    while current is not None:
        found.append(current)
        current = parent_of.get(current.id)
    return found


def _find(document: StoryDocument, record_id: str) -> Record | None:
    for records in (
        document.entities,
        document.properties,
        document.assertions,
        document.events,
        document.arcs,
        document.units,
    ):
        for record in records:
            if record.id == record_id:
                return record
    return None


def _record_text(record: Record) -> str:
    lines = [f"{type(record).__name__} {record.id}"]
    for name, value in record.model_dump().items():
        if name == "id" or value in ("", [], None):
            continue
        lines.append(f"{name}: {value}")
    return "\n".join(lines)
