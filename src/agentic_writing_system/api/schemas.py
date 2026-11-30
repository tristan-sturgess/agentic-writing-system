"""Response models for story endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from agentic_writing_system.stores.story_store import (
    CommitRecord,
    Conflict,
    ConflictReason,
    ConflictRow,
    RecordRow,
    SourceKind,
    StoredStory,
    StoryRow,
)
from agentic_writing_system.story_bible.document import (
    document_from_stored,
    record_from_row,
)
from agentic_writing_system.story_bible.reads import (
    ArcView,
    AssertionView,
    EntityView,
    EventView,
    NarrativeUnitView,
    PropertyView,
)
from agentic_writing_system.story_bible.records import RecordKind
from agentic_writing_system.story_bible.writes import Write

_FORBID = ConfigDict(extra="forbid")

# A story response carries every field, the ones with a default included. This
# makes the OpenAPI document say so. Without it the document lists a defaulted
# field as optional, as it is in a request, and the frontend's generated types
# would have to guard for a field that is always there.
_SENT_WHOLE = ConfigDict(
    extra="forbid", json_schema_serialization_defaults_required=True
)


class StorySummary(BaseModel):
    model_config = _FORBID

    id: str = Field(
        description="The story's id. The store assigns it, and it may be opaque."
    )
    title: str = Field(
        description="The name of the work. Empty when the story has none."
    )
    created_at: datetime = Field(description="When the story was created, in UTC.")
    updated_at: datetime = Field(
        description="When the story's records or framing last changed, in UTC."
    )


type RecordView = (
    EntityView | PropertyView | AssertionView | EventView | NarrativeUnitView | ArcView
)

_RECORD_VIEWS: dict[RecordKind, type[RecordView]] = {
    "entity": EntityView,
    "property": PropertyView,
    "assertion": AssertionView,
    "event": EventView,
    "unit": NarrativeUnitView,
    "arc": ArcView,
}


def record_view(row: RecordRow) -> RecordView:
    kind = cast(RecordKind, row.kind)
    view_cls = _RECORD_VIEWS[kind]
    record = record_from_row(row)
    return view_cls(**record.model_dump(), revision=row.revision)


class StoryView(BaseModel):
    model_config = _SENT_WHOLE

    id: str = Field(
        description="The story's id. The store assigns it, and it may be opaque."
    )
    schema_version: int = Field(
        description="The version of the story document shape. 1."
    )
    revision: int = Field(
        description="The story's revision. A set_story write carries this."
    )
    created_at: datetime = Field(description="When the story was created, in UTC.")
    updated_at: datetime = Field(
        description="When the story's records or framing last changed, in UTC."
    )
    title: str = Field(default="", description="The name of the work.")
    description: str = Field(default="", description="A short account of the project.")
    premise: str = Field(default="", description="What the story is about.")
    tone: str = Field(default="", description="The intended feeling.")
    themes: str = Field(default="", description="The ideas the story is turning over.")
    writing_style: str = Field(
        default="",
        description="How the prose should sound, once prose exists.",
    )
    unit_ids: list[str] = Field(
        default_factory=list,
        description="The top-level Narrative Units in reading order.",
    )
    entities: list[EntityView] = Field(
        default_factory=list,
        description=(
            "The story's Entities, in the order they were created, each with "
            "its revision."
        ),
    )
    properties: list[PropertyView] = Field(
        default_factory=list,
        description=(
            "The story's Properties, in the order they were created. A Property "
            "carries its entity_id and its revision."
        ),
    )
    assertions: list[AssertionView] = Field(
        default_factory=list,
        description=(
            "The story's Assertions, in the order they were created, each with "
            "its revision."
        ),
    )
    events: list[EventView] = Field(
        default_factory=list,
        description=(
            "The story's Events, in the order they were created, each with its "
            "revision."
        ),
    )
    units: list[NarrativeUnitView] = Field(
        default_factory=list,
        description=(
            "The story's Narrative Units, in the order they were created, each "
            "with its revision."
        ),
    )
    arcs: list[ArcView] = Field(
        default_factory=list,
        description=(
            "The story's Arcs, in the order they were created, each with its revision."
        ),
    )


def story_summary(row: StoryRow) -> StorySummary:
    raw_title = row.fields.get("title", "")
    title = raw_title if isinstance(raw_title, str) else ""
    return StorySummary(
        id=row.story_id,
        title=title,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class TurnTarget(BaseModel):
    """One group to undo: a turn, or one piece of a client's work."""

    model_config = _FORBID

    thread_id: str = Field(
        default="",
        description=(
            "The conversation the turn belongs to. Empty, or left out, for "
            "one piece of a client's work, which has no thread."
        ),
    )
    run_id: str = Field(
        min_length=1,
        description=(
            "The turn's run, or the id the client gave that piece of work. "
            "Required, and not empty. This is not the run_id that marks the "
            "revert itself."
        ),
    )


class RevertRequest(BaseModel):
    """The commits to undo, or one turn. Exactly one of those."""

    model_config = _FORBID

    commit_ids: list[str] | None = Field(
        default=None,
        min_length=1,
        description=(
            "The commits to undo. At least one. They are undone newest first, "
            "whatever order the ids are given in. Omit this when the body "
            "names a turn."
        ),
    )
    turn: TurnTarget | None = Field(
        default=None,
        description=(
            "Undo the commits of this turn that are still in effect, as one "
            "revert. Omit this when the body names commit_ids."
        ),
    )
    run_id: str | None = Field(
        default=None,
        min_length=1,
        description=(
            "The id a client that is not the app's screens gives this revert. "
            "It marks the revert itself and does not choose what is undone. "
            "The source stays revert. An empty id is rejected."
        ),
    )

    @model_validator(mode="after")
    def one_target(self) -> Self:
        if self.commit_ids is not None and self.turn is not None:
            raise PydanticCustomError(
                "revert_target",
                "Give commit_ids or turn, not both",
            )
        if self.commit_ids is None and self.turn is None:
            raise PydanticCustomError(
                "revert_target",
                "Give commit_ids or turn",
            )
        return self


class CommitRequest(BaseModel):
    model_config = _FORBID

    writes: list[Write] = Field(
        min_length=1,
        description=(
            "The writes to apply, in order. At least one. A later write may "
            "name what an earlier one created."
        ),
    )
    run_id: str | None = Field(
        default=None,
        min_length=1,
        description=(
            "The id a client that is not the app's screens gives this commit. "
            "A commit that carries one is recorded with source api. An empty "
            "id is rejected. The body cannot set another source."
        ),
    )

    @model_validator(mode="after")
    def check_write_revisions(self) -> Self:
        for index, write in enumerate(self.writes):
            if write.op == "set_story":
                if write.revision is None:
                    raise PydanticCustomError(
                        "missing_revision",
                        "Write {index}: set_story must carry a revision",
                        {"index": index},
                    )
            elif write.op in ("update", "delete"):
                if write.id.startswith("@"):
                    if write.revision is not None:
                        raise PydanticCustomError(
                            "ref_revision",
                            (
                                "Write {index}: update or delete whose id is a ref "
                                "must not carry a revision"
                            ),
                            {"index": index},
                        )
                elif write.revision is None:
                    raise PydanticCustomError(
                        "missing_revision",
                        "Write {index}: update or delete must carry a revision",
                        {"index": index},
                    )
        return self


class ConflictRowView(BaseModel):
    model_config = _FORBID

    id: str | None = Field(
        description="The record that moved. Null when the row is the story itself."
    )
    kind: str | None = Field(
        description=(
            "The record's kind, or story for the story row. Null when the row is gone."
        )
    )
    reason: ConflictReason = Field(
        description=(
            "Why the row is in the way: its revision moved, or the record is gone."
        )
    )
    revision: int | None = Field(
        default=None,
        description="The revision stored now. Null when the row is gone.",
    )
    fields: dict[str, Any] | None = Field(
        default=None,
        description="The fields stored now. Null when the row is gone.",
    )
    missing_names: list[str] = Field(
        default_factory=list,
        description=(
            "Ids a list field still names that the revert's before-image does "
            "not. Empty when the conflict is not a list merge."
        ),
    )


class ConflictResponse(BaseModel):
    model_config = _FORBID

    rows: list[ConflictRowView] = Field(
        description=(
            "The rows that moved since the revisions the request carries. "
            "Nothing was written."
        ),
    )


def conflict_row_view(row: ConflictRow) -> ConflictRowView:
    current = row.current
    if current is None:
        return ConflictRowView(
            id=row.record_id,
            kind=None,
            reason=row.reason,
            revision=None,
            fields=None,
            missing_names=list(row.missing_names),
        )
    if isinstance(current, StoryRow):
        return ConflictRowView(
            id=None,
            kind="story",
            reason=row.reason,
            revision=current.revision,
            fields=dict(current.fields),
            missing_names=list(row.missing_names),
        )
    assert isinstance(current, RecordRow)
    return ConflictRowView(
        id=row.record_id,
        kind=current.kind,
        reason=row.reason,
        revision=current.revision,
        fields=dict(current.fields),
        missing_names=list(row.missing_names),
    )


def conflict_response(conflict: Conflict) -> ConflictResponse:
    return ConflictResponse(rows=[conflict_row_view(r) for r in conflict.rows])


class ChangeView(BaseModel):
    """One change in a commit record. A create has no before; a delete has no after."""

    model_config = _SENT_WHOLE

    record_id: str | None = Field(
        description="The record that changed. Null when the change is the story row."
    )
    kind: str = Field(
        description="The record's kind, or story for a change on the story row."
    )
    op: Literal["create", "update", "delete"] = Field(
        description="Whether the commit created, updated, or deleted the row."
    )
    before: dict[str, Any] | None = Field(
        description="The fields before the change. Null on a create."
    )
    after: dict[str, Any] | None = Field(
        description="The fields after the change. Null on a delete."
    )


class CommitView(BaseModel):
    """A commit record without `user_id` and `story_id`."""

    model_config = _SENT_WHOLE

    commit_id: str = Field(description="The commit.")
    committed_at: datetime = Field(description="When the commit was written, in UTC.")
    source: SourceKind = Field(
        description=(
            "Where the change came from: a hand edit, a tool, a client of the "
            "API, an import, a draft, a revert, or an evaluation."
        )
    )
    thread_id: str | None = Field(
        description=(
            "The conversation, when a tool or a draft made the commit. Otherwise null."
        ),
    )
    run_id: str | None = Field(
        description=(
            "The agent run, the evaluation run, or the id a client of the API "
            "gave for the piece of work. Null on a hand edit."
        )
    )
    tool_call_id: str | None = Field(
        description=(
            "The id the model gave the tool call, when a tool made the commit. "
            "Otherwise null."
        )
    )
    reverts: list[str] = Field(
        description="The commits this one undid. Empty when it is not a revert."
    )
    changes: list[ChangeView] = Field(
        description="What the commit changed, each change with its before and after."
    )


def commit_view(record: CommitRecord) -> CommitView:
    return CommitView.model_validate(record.model_dump(exclude={"user_id", "story_id"}))


def story_view(stored: StoredStory) -> StoryView:
    doc = document_from_stored(stored)
    story = stored.story
    entities: list[EntityView] = []
    properties: list[PropertyView] = []
    assertions: list[AssertionView] = []
    events: list[EventView] = []
    units: list[NarrativeUnitView] = []
    arcs: list[ArcView] = []
    for row in stored.records:
        kind = cast(RecordKind, row.kind)
        view = record_view(row)
        match kind:
            case "entity":
                entities.append(cast(EntityView, view))
            case "property":
                properties.append(cast(PropertyView, view))
            case "assertion":
                assertions.append(cast(AssertionView, view))
            case "event":
                events.append(cast(EventView, view))
            case "unit":
                units.append(cast(NarrativeUnitView, view))
            case "arc":
                arcs.append(cast(ArcView, view))
    return StoryView(
        id=story.story_id,
        schema_version=story.schema_version,
        revision=story.revision,
        created_at=story.created_at,
        updated_at=story.updated_at,
        title=doc.title,
        description=doc.description,
        premise=doc.premise,
        tone=doc.tone,
        themes=doc.themes,
        writing_style=doc.writing_style,
        unit_ids=list(doc.unit_ids),
        entities=entities,
        properties=properties,
        assertions=assertions,
        events=events,
        units=units,
        arcs=arcs,
    )
