"""Apply an ordered list of writes to a story document."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Annotated, Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from agentic_writing_system.story_bible.ids import BlankPrimaryTextError, mint_id
from agentic_writing_system.story_bible.records import (
    DOCUMENT_LISTS,
    PRIMARY_TEXT_FIELDS,
    RECORD_MODELS,
    ArcFields,
    ArcPatch,
    AssertionFields,
    AssertionPatch,
    EntityFields,
    EntityPatch,
    EventFields,
    EventPatch,
    NarrativeUnitFields,
    NarrativeUnitPatch,
    PropertyFields,
    PropertyPatch,
    Record,
    RecordKind,
    StoryDocument,
    StoryPatch,
)
from agentic_writing_system.story_bible.rules import Problem, Refusal, check_document

_FORBID = ConfigDict(extra="forbid")
_REF_PATTERN = r"^[A-Za-z0-9_-]+$"


_REF = (
    "A label later writes in this body use as @label. The commit replaces it "
    "with the minted id before it checks the rules."
)


class CreateEntity(BaseModel):
    model_config = _FORBID

    op: Literal["create"] = Field(default="create", description="Creates one Entity.")
    kind: Literal["entity"] = Field(
        default="entity", description="The record kind. This write creates an Entity."
    )
    fields: EntityFields = Field(
        description=(
            "The Entity's fields, without an id. The commit mints the id from the name."
        ),
    )
    ref: str | None = Field(default=None, pattern=_REF_PATTERN, description=_REF)


class CreateProperty(BaseModel):
    model_config = _FORBID

    op: Literal["create"] = Field(default="create", description="Creates one Property.")
    kind: Literal["property"] = Field(
        default="property",
        description="The record kind. This write creates a Property.",
    )
    fields: PropertyFields = Field(
        description=(
            "The Property's fields, without an id. The commit mints the id "
            "from the statement."
        )
    )
    ref: str | None = Field(default=None, pattern=_REF_PATTERN, description=_REF)


class CreateAssertion(BaseModel):
    model_config = _FORBID

    op: Literal["create"] = Field(
        default="create", description="Creates one Assertion."
    )
    kind: Literal["assertion"] = Field(
        default="assertion",
        description="The record kind. This write creates an Assertion.",
    )
    fields: AssertionFields = Field(
        description=(
            "The Assertion's fields, without an id. The commit mints the id "
            "from the statement."
        )
    )
    ref: str | None = Field(default=None, pattern=_REF_PATTERN, description=_REF)


class CreateEvent(BaseModel):
    model_config = _FORBID

    op: Literal["create"] = Field(default="create", description="Creates one Event.")
    kind: Literal["event"] = Field(
        default="event", description="The record kind. This write creates an Event."
    )
    fields: EventFields = Field(
        description=(
            "The Event's fields, without an id. The commit mints the id from the title."
        )
    )
    ref: str | None = Field(default=None, pattern=_REF_PATTERN, description=_REF)


class CreateUnit(BaseModel):
    model_config = _FORBID

    op: Literal["create"] = Field(
        default="create", description="Creates one Narrative Unit."
    )
    kind: Literal["unit"] = Field(
        default="unit",
        description="The record kind. This write creates a Narrative Unit.",
    )
    fields: NarrativeUnitFields = Field(
        description=(
            "The Narrative Unit's fields, without an id. The commit mints the "
            "id from the title."
        )
    )
    ref: str | None = Field(default=None, pattern=_REF_PATTERN, description=_REF)


class CreateArc(BaseModel):
    model_config = _FORBID

    op: Literal["create"] = Field(default="create", description="Creates one Arc.")
    kind: Literal["arc"] = Field(
        default="arc", description="The record kind. This write creates an Arc."
    )
    fields: ArcFields = Field(
        description=(
            "The Arc's fields, without an id. The commit mints the id from the title."
        )
    )
    ref: str | None = Field(default=None, pattern=_REF_PATTERN, description=_REF)


type CreateWrite = Annotated[
    CreateEntity
    | CreateProperty
    | CreateAssertion
    | CreateEvent
    | CreateUnit
    | CreateArc,
    Field(discriminator="kind"),
]


_REVISION = (
    "The revision the caller loaded for this record. The commit conflicts when "
    "the stored revision is different, or the record is gone. An update or "
    "delete whose id is a ref carries none, because the record did not exist "
    "when the caller loaded."
)
_UPDATE_ID = (
    "The record to change. A later write may name a record an earlier create "
    "minted, as @label."
)


class UpdateEntity(BaseModel):
    model_config = _FORBID

    op: Literal["update"] = Field(
        default="update", description="Changes fields on one Entity."
    )
    kind: Literal["entity"] = Field(
        default="entity", description="The record kind. This write updates an Entity."
    )
    id: str = Field(description=_UPDATE_ID)
    revision: int | None = Field(default=None, description=_REVISION)
    fields: EntityPatch = Field(
        description="The Entity fields that change. A field left out keeps its value."
    )


class UpdateProperty(BaseModel):
    model_config = _FORBID

    op: Literal["update"] = Field(
        default="update", description="Changes fields on one Property."
    )
    kind: Literal["property"] = Field(
        default="property",
        description="The record kind. This write updates a Property.",
    )
    id: str = Field(description=_UPDATE_ID)
    revision: int | None = Field(default=None, description=_REVISION)
    fields: PropertyPatch = Field(
        description="The Property fields that change. A field left out keeps its value."
    )


class UpdateAssertion(BaseModel):
    model_config = _FORBID

    op: Literal["update"] = Field(
        default="update", description="Changes fields on one Assertion."
    )
    kind: Literal["assertion"] = Field(
        default="assertion",
        description="The record kind. This write updates an Assertion.",
    )
    id: str = Field(description=_UPDATE_ID)
    revision: int | None = Field(default=None, description=_REVISION)
    fields: AssertionPatch = Field(
        description=(
            "The Assertion fields that change. A field left out keeps its value."
        )
    )


class UpdateEvent(BaseModel):
    model_config = _FORBID

    op: Literal["update"] = Field(
        default="update", description="Changes fields on one Event."
    )
    kind: Literal["event"] = Field(
        default="event", description="The record kind. This write updates an Event."
    )
    id: str = Field(description=_UPDATE_ID)
    revision: int | None = Field(default=None, description=_REVISION)
    fields: EventPatch = Field(
        description="The Event fields that change. A field left out keeps its value."
    )


class UpdateUnit(BaseModel):
    model_config = _FORBID

    op: Literal["update"] = Field(
        default="update", description="Changes fields on one Narrative Unit."
    )
    kind: Literal["unit"] = Field(
        default="unit",
        description="The record kind. This write updates a Narrative Unit.",
    )
    id: str = Field(description=_UPDATE_ID)
    revision: int | None = Field(default=None, description=_REVISION)
    fields: NarrativeUnitPatch = Field(
        description=(
            "The Narrative Unit fields that change. A field left out keeps its value."
        )
    )


class UpdateArc(BaseModel):
    model_config = _FORBID

    op: Literal["update"] = Field(
        default="update", description="Changes fields on one Arc."
    )
    kind: Literal["arc"] = Field(
        default="arc", description="The record kind. This write updates an Arc."
    )
    id: str = Field(description=_UPDATE_ID)
    revision: int | None = Field(default=None, description=_REVISION)
    fields: ArcPatch = Field(
        description="The Arc fields that change. A field left out keeps its value."
    )


type UpdateWrite = Annotated[
    UpdateEntity
    | UpdateProperty
    | UpdateAssertion
    | UpdateEvent
    | UpdateUnit
    | UpdateArc,
    Field(discriminator="kind"),
]


class DeleteWrite(BaseModel):
    model_config = _FORBID

    op: Literal["delete"] = Field(
        default="delete",
        description="Deletes one record. Deleting an Entity deletes its Properties.",
    )
    id: str = Field(
        description=(
            "The record to delete. A later write may name a record an earlier "
            "create minted, as @label."
        )
    )
    revision: int | None = Field(default=None, description=_REVISION)


class SetStoryWrite(BaseModel):
    model_config = _FORBID

    op: Literal["set_story"] = Field(
        default="set_story",
        description="Changes the framing fields or unit_ids named in fields.",
    )
    revision: int | None = Field(
        default=None,
        description=(
            "The story's revision the caller loaded. The commit conflicts when "
            "the stored revision is different."
        ),
    )
    fields: StoryPatch = Field(
        description=(
            "The framing fields or unit_ids that change. A field left out keeps "
            "its value."
        )
    )


type Write = Annotated[
    CreateWrite | UpdateWrite | DeleteWrite | SetStoryWrite,
    Field(discriminator="op"),
]

WRITE_ADAPTER: TypeAdapter[Write] = TypeAdapter(Write)
WRITES_ADAPTER: TypeAdapter[list[Write]] = TypeAdapter(list[Write])


class CreatedRecord(BaseModel):
    model_config = _FORBID

    kind: RecordKind = Field(description="The kind of record this create minted.")
    id: str = Field(description="The id the commit minted for this create.")
    ref: str | None = Field(
        description="The label the create carried, or null when it carried none."
    )


class Applied(BaseModel):
    """The result of applying writes to a copy of a document.

    `touched` has each record id a write created, changed, or deleted, cascades
    included, in order of first touch. `None` is the story itself.
    """

    model_config = _FORBID

    document: StoryDocument = Field(
        description="The document after the writes, before it is saved."
    )
    created: list[CreatedRecord] = Field(
        description="The records the writes created, in order, with the minted ids."
    )
    touched: list[str | None] = Field(
        description=(
            "Each record id a write created, changed, or deleted, cascades "
            "included, in order of first touch. None is the story itself."
        )
    )
    deleted_ids: list[str] = Field(
        description=(
            "The ids the writes deleted, including a deleted Entity's Properties."
        ),
    )


# --- Refs -------------------------------------------------------------------

# The fields that hold an id, by name. A text field never has one of these
# names, so text that starts with "@" is left alone.
_ID_FIELDS = frozenset({"entity_id", "caused_by"})
_ID_LIST_FIELDS = frozenset(
    {"entity_ids", "event_ids", "arc_ids", "child_ids", "subject_ids", "unit_ids"}
)
_TIME_POINT_KEYS = ("at", "start", "end", "after", "before")


class _UnknownRefError(Exception):
    def __init__(self, label: str) -> None:
        super().__init__(label)
        self.label = label


def _resolve_refs(write: Write, refs: Mapping[str, str]) -> Write:
    """The write with each `@label` in an id position replaced by its minted id."""

    def resolve(value: str) -> str:
        if not value.startswith("@"):
            return value
        label = value[1:]
        if label not in refs:
            raise _UnknownRefError(label)
        return refs[label]

    data = write.model_dump()
    if "id" in data:
        data["id"] = resolve(data["id"])
    if write.op != "delete":
        fields: dict[str, Any] = data["fields"]
        if write.op != "create":
            # A patch: keep only the fields the caller supplied.
            fields = {name: fields[name] for name in write.fields.model_fields_set}
        for name, value in fields.items():
            if name in _ID_FIELDS and isinstance(value, str):
                fields[name] = resolve(value)
            elif name in _ID_LIST_FIELDS:
                fields[name] = [resolve(item) for item in value]
            elif name == "when":
                for span in value:
                    for key in _TIME_POINT_KEYS:
                        point = span.get(key)
                        if point and "event_id" in point:
                            point["event_id"] = resolve(point["event_id"])
        data["fields"] = fields
    return WRITE_ADAPTER.validate_python(data)


# --- Apply ------------------------------------------------------------------


def _records_of(document: StoryDocument, kind: RecordKind) -> list[Any]:
    records: list[Any] = getattr(document, DOCUMENT_LISTS[kind])
    return records


def _all_records(document: StoryDocument) -> Iterator[tuple[RecordKind, int, Record]]:
    for kind in DOCUMENT_LISTS:
        for position, record in enumerate(_records_of(document, kind)):
            yield kind, position, record


def _find(document: StoryDocument, record_id: str) -> tuple[RecordKind, int] | None:
    for kind, position, record in _all_records(document):
        if record.id == record_id:
            return kind, position
    return None


def _ids(document: StoryDocument, kind: RecordKind | None = None) -> list[str]:
    return [
        record.id
        for record_kind, _, record in _all_records(document)
        if kind is None or record_kind == kind
    ]


def _refuse(index: int, problem: Problem) -> Refusal:
    problem = problem.model_copy(update={"write_index": index})
    return Refusal(message=problem.message, problems=[problem])


def apply_writes(document: StoryDocument, writes: Sequence[Write]) -> Applied | Refusal:
    """Apply the writes, in order, to a copy of the document.

    A failure that can only be found while applying is a `Refusal` with one
    problem carrying the position of the write. The rules that judge the
    resulting document are in `check_document`.
    """
    working = document.model_copy(deep=True)
    refs: dict[str, str] = {}
    created: list[CreatedRecord] = []
    touched: list[str | None] = []
    deleted_ids: list[str] = []

    def touch(row: str | None) -> None:
        if row not in touched:
            touched.append(row)

    for index, unresolved in enumerate(writes):
        try:
            write = _resolve_refs(unresolved, refs)
        except _UnknownRefError as exc:
            return _refuse(
                index,
                Problem(
                    code="unknown_ref",
                    message=(
                        f"Write {index} names @{exc.label}, and no earlier create "
                        "in this commit has that ref."
                    ),
                    ids=[exc.label],
                ),
            )

        if write.op == "create":
            if write.ref is not None and write.ref in refs:
                return _refuse(
                    index,
                    Problem(
                        code="duplicate_ref",
                        message=(
                            f"Write {index} uses the ref {write.ref}, which an "
                            "earlier create in this commit already has."
                        ),
                        ids=[write.ref],
                    ),
                )
            primary_field = PRIMARY_TEXT_FIELDS[write.kind]
            try:
                record_id = mint_id(
                    write.kind, getattr(write.fields, primary_field), _ids(working)
                )
            except BlankPrimaryTextError:
                return _refuse(
                    index,
                    Problem(
                        code="blank_primary_text",
                        message=(
                            f"Write {index} creates a record with a blank "
                            f"{primary_field}."
                        ),
                        field=primary_field,
                    ),
                )
            record = RECORD_MODELS[write.kind].model_validate(
                {**write.fields.model_dump(), "id": record_id}
            )
            _records_of(working, write.kind).append(record)
            created.append(CreatedRecord(kind=write.kind, id=record_id, ref=write.ref))
            if write.ref is not None:
                refs[write.ref] = record_id
            touch(record_id)

        elif write.op == "update":
            found = _find(working, write.id)
            if found is None:
                return _refuse(
                    index,
                    Problem(
                        code="unknown_id",
                        message=(
                            f"Write {index} updates {write.id}, which does not exist."
                        ),
                        field="id",
                        ids=[write.id],
                        legal_ids=_ids(working, write.kind),
                    ),
                )
            kind, position = found
            if kind != write.kind:
                return _refuse(
                    index,
                    Problem(
                        code="kind_mismatch",
                        message=(
                            f"Write {index} updates {write.id} as kind "
                            f"{write.kind}, and it is kind {kind}."
                        ),
                        record_id=write.id,
                        field="kind",
                    ),
                )
            records = _records_of(working, kind)
            patch = write.fields
            records[position] = records[position].model_copy(
                update={name: getattr(patch, name) for name in patch.model_fields_set}
            )
            touch(write.id)

        elif write.op == "delete":
            found = _find(working, write.id)
            if found is None:
                return _refuse(
                    index,
                    Problem(
                        code="unknown_id",
                        message=(
                            f"Write {index} deletes {write.id}, which does not exist."
                        ),
                        field="id",
                        ids=[write.id],
                        legal_ids=_ids(working),
                    ),
                )
            kind, position = found
            del _records_of(working, kind)[position]
            deleted_ids.append(write.id)
            touch(write.id)
            if kind == "entity":
                # An Entity owns its Properties.
                owned = [p.id for p in working.properties if p.entity_id == write.id]
                working.properties = [
                    p for p in working.properties if p.entity_id != write.id
                ]
                for property_id in owned:
                    deleted_ids.append(property_id)
                    touch(property_id)

        else:
            story_patch = write.fields
            for name in story_patch.model_fields_set:
                setattr(working, name, getattr(story_patch, name))
            if story_patch.model_fields_set:
                touch(None)

    return Applied(
        document=working,
        created=created,
        touched=touched,
        deleted_ids=deleted_ids,
    )


def refusal_message(problems: Sequence[Problem]) -> str:
    """A one-line summary of a list of problems."""
    if len(problems) == 1:
        return problems[0].message
    return f"{len(problems)} problems. The first: {problems[0].message}"


class _Minted(NamedTuple):
    id: str
    ref: str | None
    write_index: int
    primary: str

    def label(self) -> str:
        if self.ref is not None:
            return f"@{self.ref}"
        return f"write {self.write_index} ({self.primary})"


def _minted_records(
    writes: Sequence[Write], created: Sequence[CreatedRecord]
) -> list[_Minted]:
    creates = [index for index, write in enumerate(writes) if write.op == "create"]
    minted: list[_Minted] = []
    for index, made in zip(creates, created, strict=True):
        write = writes[index]
        assert write.op == "create"
        primary = getattr(write.fields, PRIMARY_TEXT_FIELDS[write.kind])
        minted.append(
            _Minted(id=made.id, ref=made.ref, write_index=index, primary=primary)
        )
    return minted


def _problem_key(problem: Problem) -> str:
    # legal_ids is the ids that exist for that kind. A later create changes the
    # list without changing which id is wrong, so it is not part of the match.
    return problem.model_dump_json(exclude={"write_index", "legal_ids"})


def _attribute_write_indexes(
    document: StoryDocument, writes: Sequence[Write], problems: Sequence[Problem]
) -> list[Problem]:
    """The first write after which each problem is present and stays present.

    The document is checked after each prefix. A problem on a record the commit
    did not write still belongs to the write that made it true.
    """
    if not writes:
        return list(problems)
    present_after: list[set[str]] = []
    for count in range(1, len(writes) + 1):
        applied = apply_writes(document, writes[:count])
        if isinstance(applied, Refusal):
            present_after.append(set())
            continue
        found = check_document(applied.document, applied.deleted_ids)
        present_after.append({_problem_key(item) for item in found})
    attributed: list[Problem] = []
    for problem in problems:
        key = _problem_key(problem)
        index: int | None = None
        for candidate in range(len(writes)):
            if all(
                key in present_after[later] for later in range(candidate, len(writes))
            ):
                index = candidate
                break
        attributed.append(problem.model_copy(update={"write_index": index}))
    return attributed


def _hide_unstored_ids(
    writes: Sequence[Write],
    created: Sequence[CreatedRecord],
    problems: Sequence[Problem],
) -> list[Problem]:
    """A refused create was never stored, so its minted id is not in the refusal.

    A create that carried a ref is named `@ref`. One that did not is left out of
    the id lists, and the message names the write's position and primary text.
    """
    minted = _minted_records(writes, created)
    if not minted:
        return list(problems)
    by_id = {row.id: row for row in minted}
    longest_first = sorted(minted, key=lambda row: len(row.id), reverse=True)

    def rewrite_ids(values: list[str]) -> list[str]:
        rewritten: list[str] = []
        for value in values:
            row = by_id.get(value)
            if row is None:
                rewritten.append(value)
            elif row.ref is not None:
                rewritten.append(row.label())
        return rewritten

    hidden: list[Problem] = []
    for problem in problems:
        message = problem.message
        for row in longest_first:
            message = message.replace(row.id, row.label())
        record_id = None if problem.record_id in by_id else problem.record_id
        hidden.append(
            problem.model_copy(
                update={
                    "message": message,
                    "record_id": record_id,
                    "ids": rewrite_ids(list(problem.ids)),
                    "legal_ids": rewrite_ids(list(problem.legal_ids)),
                    "referring": rewrite_ids(list(problem.referring)),
                }
            )
        )
    return hidden


def apply_and_check(
    document: StoryDocument, writes: Sequence[Write]
) -> Applied | Refusal:
    """Apply the writes, then check the resulting document against the rules."""
    applied = apply_writes(document, writes)
    if isinstance(applied, Refusal):
        return applied
    problems = check_document(applied.document, applied.deleted_ids)
    if not problems:
        return applied
    attributed = _attribute_write_indexes(document, writes, problems)
    hidden = _hide_unstored_ids(writes, applied.created, attributed)
    return Refusal(message=refusal_message(hidden), problems=hidden)
