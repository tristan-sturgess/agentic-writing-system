"""Plan the narrative planner's unit writes.

A create, a move, and a delete each touch the list that places a unit, and
that list update is part of the same commit as the unit itself. A unit outside
every list is refused, and a unit in two lists is refused, so the list change
cannot be a later call. The model does not pass ``prose`` or ``child_ids``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.story_bible.records import (
    NarrativeUnit,
    NarrativeUnitFields,
    NarrativeUnitPatch,
    StoryDocument,
    StoryPatch,
)
from agentic_writing_system.story_bible.rules import Problem, Refusal
from agentic_writing_system.story_bible.writes import (
    CreateUnit,
    DeleteWrite,
    SetStoryWrite,
    UpdateUnit,
    Write,
)

# The create's ref. The list write names it as ``@new``, and the commit
# replaces that with the minted id. The model never sees the ref.
_NEW = "new"

_FORBID = ConfigDict(extra="forbid")

type UnitPlan = list[Write] | Refusal | UnitToolRefusal


class UnitToolProblem(BaseModel):
    """One problem a unit tool found before the commit.

    The keys match a commit refusal's problem, so the model reads both the
    same way. These are not Story Bible rules: the writer can still delete a
    unit that has prose, from the screen.
    """

    model_config = _FORBID

    code: Literal["unit_has_prose", "unit_has_children", "index_out_of_range"]
    message: str
    record_id: str | None = None
    field: str | None = None
    write_index: int | None = None
    ids: list[str] = Field(default_factory=list)
    legal_ids: list[str] = Field(default_factory=list)
    referring: list[str] = Field(default_factory=list)


class UnitToolRefusal(BaseModel):
    """The same shape as a commit refusal. Nothing was stored."""

    model_config = _FORBID

    message: str
    problems: list[UnitToolProblem]


def written_list_fields(writes: list[Write]) -> dict[str | None, frozenset[str]]:
    """The list fields these writes replace, keyed by the record that holds them.

    ``None`` is the story's ``unit_ids``. A retry ignores these fields and no
    others, so a sibling's insert into the same list is reapplied and a change
    to any other field of that record is not.
    """
    found: dict[str | None, set[str]] = {}
    for write in writes:
        if write.op == "set_story" and "unit_ids" in write.fields.model_fields_set:
            found.setdefault(None, set()).add("unit_ids")
        elif (
            write.op == "update"
            and write.kind == "unit"
            and "child_ids" in write.fields.model_fields_set
        ):
            found.setdefault(write.id, set()).add("child_ids")
    return {record_id: frozenset(names) for record_id, names in found.items()}


def plan_create(
    document: StoryDocument,
    *,
    title: str,
    summary: str,
    notes: str,
    brief: str,
    subject_ids: list[str],
    parent_id: str | None,
    index: int | None,
    type: Literal["", "scene", "section"] = "",
) -> UnitPlan:
    """The new unit, then the list update that places ``@new`` in it."""
    parent = _parent_list(document, parent_id)
    if isinstance(parent, Refusal):
        return parent
    owner, current = parent
    placed = _inserted(current, f"@{_NEW}", index, record_id=owner)
    if isinstance(placed, UnitToolRefusal):
        return placed
    create = CreateUnit(
        ref=_NEW,
        fields=NarrativeUnitFields(
            title=title,
            type=type,
            summary=summary,
            notes=notes,
            brief=brief,
            subject_ids=list(subject_ids),
        ),
    )
    return [create, _replace_list(owner, placed)]


def plan_move(
    document: StoryDocument,
    *,
    unit_id: str,
    parent_id: str | None,
    index: int | None,
) -> UnitPlan:
    """Take the unit out of its list and put it in the destination list.

    The same parent and a new index reorders it, as one update. A different
    parent is two updates: the list it leaves, then the list it joins. Removing
    it first is what keeps the final document from listing it twice.
    """
    unit = _require_unit(document, unit_id, field="id")
    if isinstance(unit, Refusal):
        return unit
    source = _where(document, unit_id)
    if isinstance(source, Refusal):
        return source
    destination = _parent_list(document, parent_id)
    if isinstance(destination, Refusal):
        return destination
    source_owner, source_ids = source
    dest_owner, dest_ids = destination
    if source_owner == dest_owner:
        placed = _inserted(
            _without(source_ids, unit_id), unit_id, index, record_id=dest_owner
        )
        if isinstance(placed, UnitToolRefusal):
            return placed
        return [_replace_list(dest_owner, placed)]
    leaving = _without(source_ids, unit_id)
    placed = _inserted(list(dest_ids), unit_id, index, record_id=dest_owner)
    if isinstance(placed, UnitToolRefusal):
        return placed
    return [_replace_list(source_owner, leaving), _replace_list(dest_owner, placed)]


def plan_delete(document: StoryDocument, unit_id: str) -> UnitPlan:
    """Take the unit out of its list and delete it.

    A unit that still has units inside it is refused with those units. A unit
    whose prose is non-empty is refused: the writer deletes that unit, and the
    model tells the writer and does not retry.
    """
    unit = _require_unit(document, unit_id, field="id")
    if isinstance(unit, Refusal):
        return unit
    if unit.prose != "":
        message = (
            f"{unit.id} has prose. The writer deletes a unit that has prose. "
            "Tell the writer and do not retry the delete."
        )
        return UnitToolRefusal(
            message=message,
            problems=[
                UnitToolProblem(
                    code="unit_has_prose",
                    message=message,
                    record_id=unit.id,
                    field="prose",
                )
            ],
        )
    if unit.child_ids:
        listed = ", ".join(unit.child_ids)
        message = (
            f"{unit.id} still has units inside it: {listed}. Delete those units first."
        )
        return UnitToolRefusal(
            message=message,
            problems=[
                UnitToolProblem(
                    code="unit_has_children",
                    message=message,
                    record_id=unit.id,
                    field="child_ids",
                    ids=list(unit.child_ids),
                    referring=list(unit.child_ids),
                )
            ],
        )
    source = _where(document, unit_id)
    if isinstance(source, Refusal):
        return source
    owner, ids = source
    return [_replace_list(owner, _without(ids, unit_id)), DeleteWrite(id=unit_id)]


def _unit(document: StoryDocument, unit_id: str) -> NarrativeUnit | None:
    for unit in document.units:
        if unit.id == unit_id:
            return unit
    return None


def _legal_units(document: StoryDocument) -> list[str]:
    return [unit.id for unit in document.units]


def _missing(unit_id: str, legal: list[str], *, field: str) -> Refusal:
    listed = ", ".join(legal) if legal else "none"
    message = f"{unit_id} does not exist. Narrative Units: {listed}."
    return Refusal(
        message=message,
        problems=[
            Problem(
                code="unknown_id",
                message=message,
                field=field,
                ids=[unit_id],
                legal_ids=legal,
            )
        ],
    )


def _require_unit(
    document: StoryDocument, unit_id: str, *, field: str
) -> NarrativeUnit | Refusal:
    found = _unit(document, unit_id)
    if found is None:
        return _missing(unit_id, _legal_units(document), field=field)
    return found


def _parent_list(
    document: StoryDocument, parent_id: str | None
) -> tuple[str | None, list[str]] | Refusal:
    """The list a new or moved unit joins. ``None`` is the story."""
    if parent_id is None:
        return None, list(document.unit_ids)
    parent = _require_unit(document, parent_id, field="parent_id")
    if isinstance(parent, Refusal):
        return parent
    return parent.id, list(parent.child_ids)


def _where(
    document: StoryDocument, unit_id: str
) -> tuple[str | None, list[str]] | Refusal:
    """The list that currently holds ``unit_id``."""
    if unit_id in document.unit_ids:
        return None, list(document.unit_ids)
    for unit in document.units:
        if unit_id in unit.child_ids:
            return unit.id, list(unit.child_ids)
    message = (
        f"{unit_id} is in no list. A Narrative Unit is in the story's "
        "unit_ids or in one unit's child_ids."
    )
    return Refusal(
        message=message,
        problems=[
            Problem(
                code="unit_not_placed",
                message=message,
                record_id=unit_id,
            )
        ],
    )


def _without(ids: list[str], unit_id: str) -> list[str]:
    return [item for item in ids if item != unit_id]


def _inserted(
    ids: list[str], item: str, index: int | None, *, record_id: str | None
) -> list[str] | UnitToolRefusal:
    if index is None:
        return [*ids, item]
    if index > len(ids):
        if len(ids) == 0:
            bounds = "The list is empty; use 0, or leave index out to add at the end."
        else:
            bounds = (
                f"The list has {len(ids)} entries; use 0 through {len(ids)}, "
                "or leave index out to add at the end."
            )
        message = f"index {index} is outside this list. {bounds}"
        return UnitToolRefusal(
            message=message,
            problems=[
                UnitToolProblem(
                    code="index_out_of_range",
                    message=message,
                    record_id=record_id,
                    field="index",
                )
            ],
        )
    return [*ids[:index], item, *ids[index:]]


def _replace_list(owner: str | None, ids: list[str]) -> Write:
    if owner is None:
        return SetStoryWrite(fields=StoryPatch(unit_ids=ids))
    return UpdateUnit(id=owner, fields=NarrativeUnitPatch(child_ids=ids))
