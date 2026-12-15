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
    non-empty. A section also sees its scene and every sibling section.
    Reading order is the unit tree.
    """
    if unit.type == "section":
        return _gather_section(document, unit)
    return _gather_one(document, unit)


def gather_scene(document: StoryDocument, scene: NarrativeUnit) -> str:
    """The joined scene: the scene brief and every section, in order."""
    by_id = {item.id: item for item in document.units}
    previous, following = _siblings(document, scene.id)
    blocks = [
        _scene_block(scene),
        _section_blocks(document, scene),
        _above(document, scene.id),
        _story(document),
        _subjects(document, _scene_subject_ids(document, scene)),
        _previous(document, by_id.get(previous) if previous else None),
        _next(document, by_id.get(following) if following else None),
    ]
    return "\n\n".join(block for block in blocks if block)


def _gather_one(document: StoryDocument, unit: NarrativeUnit) -> str:
    by_id = {item.id: item for item in document.units}
    previous, following = _siblings(document, unit.id)
    sections = [
        _this_unit(unit),
        _above(document, unit.id),
        _story(document),
        _subjects(document, list(unit.subject_ids)),
        _previous(document, by_id.get(previous) if previous else None),
        _next(document, by_id.get(following) if following else None),
        _others(document, unit, previous, following, set()),
    ]
    return "\n\n".join(section for section in sections if section)


def _gather_section(document: StoryDocument, unit: NarrativeUnit) -> str:
    scene = _parent(document, unit.id)
    anchor_id = scene.id if scene is not None else unit.id
    by_id = {item.id: item for item in document.units}
    previous, following = _siblings(document, anchor_id)
    sibling_ids = set(scene.child_ids) if scene is not None else set()
    excluded = sibling_ids | {anchor_id}
    blocks = [
        _this_unit(unit),
        _scene_block(scene) if scene is not None else "",
        _sibling_sections(document, scene, unit.id) if scene is not None else "",
        _above(document, anchor_id),
        _story(document),
        _subjects(document, _section_subject_ids(unit, scene)),
        _previous(document, by_id.get(previous) if previous else None),
        _next(document, by_id.get(following) if following else None),
        _others(document, unit, previous, following, excluded),
    ]
    return "\n\n".join(block for block in blocks if block)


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


def _sectioned(unit: NarrativeUnit) -> bool:
    return unit.type == "scene" and bool(unit.child_ids)


def _parent(document: StoryDocument, unit_id: str) -> NarrativeUnit | None:
    for unit in document.units:
        if unit_id in unit.child_ids:
            return unit
    return None


def _scene_block(scene: NarrativeUnit) -> str:
    return "\n".join(
        [
            f"Scene {scene.id}",
            f"title: {scene.title}",
            f"summary: {scene.summary}",
            f"notes: {scene.notes}",
            f"brief: {scene.brief}",
        ]
    )


def _section_subject_ids(unit: NarrativeUnit, scene: NarrativeUnit | None) -> list[str]:
    found = list(unit.subject_ids)
    if scene is None:
        return found
    for subject_id in scene.subject_ids:
        if subject_id not in found:
            found.append(subject_id)
    return found


def _scene_subject_ids(document: StoryDocument, scene: NarrativeUnit) -> list[str]:
    found = list(scene.subject_ids)
    by_id = {unit.id: unit for unit in document.units}
    for child_id in scene.child_ids:
        child = by_id.get(child_id)
        if child is None:
            continue
        for subject_id in child.subject_ids:
            if subject_id not in found:
                found.append(subject_id)
    return found


def _sibling_sections(
    document: StoryDocument, scene: NarrativeUnit, unit_id: str
) -> str:
    by_id = {unit.id: unit for unit in document.units}
    blocks = ["Other sections of this scene"]
    any_sibling = False
    for child_id in scene.child_ids:
        if child_id == unit_id:
            continue
        sibling = by_id.get(child_id)
        if sibling is None:
            continue
        any_sibling = True
        if sibling.prose:
            blocks.append(
                "\n".join(
                    [
                        f"Section {sibling.id}",
                        f"title: {sibling.title}",
                        f"brief: {sibling.brief}",
                        "prose:",
                        sibling.prose,
                    ]
                )
            )
        else:
            blocks.append(_plan(f"Section {sibling.id}, a plan", sibling))
    if not any_sibling:
        return ""
    return "\n".join(blocks)


def _section_blocks(document: StoryDocument, scene: NarrativeUnit) -> str:
    by_id = {unit.id: unit for unit in document.units}
    blocks = ["Sections, in reading order"]
    for child_id in scene.child_ids:
        child = by_id.get(child_id)
        if child is None:
            continue
        lines = [
            f"Section {child.id}",
            f"title: {child.title}",
            f"summary: {child.summary}",
            f"brief: {child.brief}",
        ]
        if child.prose:
            lines.extend(["prose:", child.prose])
        else:
            lines.append("prose is empty. This section is a plan.")
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


def _sectioned_text(
    document: StoryDocument,
    unit: NarrativeUnit,
    heading: str,
    *,
    prose: bool,
    plan_when_empty: bool = False,
) -> str:
    by_id = {item.id: item for item in document.units}
    children = [child for child_id in unit.child_ids if (child := by_id.get(child_id))]
    has_prose = any(child.prose for child in children)
    if prose and has_prose:
        blocks = [heading]
        for child in children:
            if child.prose:
                blocks.append(f"Section {child.id}\nprose:\n{child.prose}")
            else:
                blocks.append(_plan(f"Section {child.id}, a plan", child))
        return "\n".join(blocks)
    # A next sibling is always a plan. An other unit is a plan when its
    # sections have no prose.
    as_plan = not (plan_when_empty and has_prose)
    label = f"{heading}, a plan" if as_plan else heading
    blocks = [_plan(label, unit)]
    for child in children:
        blocks.append(_plan(f"Section {child.id}, a plan", child))
    return "\n".join(blocks)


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


def _subjects(document: StoryDocument, subject_ids: list[str]) -> str:
    if not subject_ids:
        return ""
    blocks = ["Records this unit is about"]
    for record_id in subject_ids:
        record = _find(document, record_id)
        if record is None:
            blocks.append(f"{record_id} is not in the story.")
        else:
            blocks.append(_record_text(record))
    return "\n".join(blocks)


def _previous(document: StoryDocument, unit: NarrativeUnit | None) -> str:
    if unit is None:
        return ""
    if _sectioned(unit):
        return _sectioned_text(
            document, unit, f"Previous sibling {unit.id}", prose=True
        )
    if unit.prose:
        return "\n".join([f"Previous sibling {unit.id}", "prose:", unit.prose])
    return _plan(f"Previous sibling {unit.id}, a plan", unit)


def _next(document: StoryDocument, unit: NarrativeUnit | None) -> str:
    if unit is None:
        return ""
    if _sectioned(unit):
        return _sectioned_text(document, unit, f"Next sibling {unit.id}", prose=False)
    if unit.prose:
        return _plan(f"Next sibling {unit.id}", unit)
    return _plan(f"Next sibling {unit.id}, a plan", unit)


def _others(
    document: StoryDocument,
    unit: NarrativeUnit,
    previous: str | None,
    following: str | None,
    excluded: set[str],
) -> str:
    chosen = _nearest(document, unit, previous, following, excluded)
    if not chosen:
        return ""
    blocks = ["Other units that share a subject"]
    for other in chosen:
        if _sectioned(other):
            blocks.append(
                _sectioned_text(
                    document,
                    other,
                    f"Unit {other.id}",
                    prose=False,
                    plan_when_empty=True,
                )
            )
        elif other.prose:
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
    also_excluded: set[str],
) -> list[NarrativeUnit]:
    scene = _parent(document, unit.id) if unit.type == "section" else None
    subjects = set(_section_subject_ids(unit, scene))
    if not subjects:
        return []
    order = _reading_order(document)
    index = {unit_id: position for position, unit_id in enumerate(order)}
    if unit.id not in index:
        return []
    here = index[unit.id]
    excluded = {unit.id, previous, following} | also_excluded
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
