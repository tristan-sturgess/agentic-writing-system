"""The commit: load, apply, check, save."""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.stores.story_store import (
    CommitSource,
    Conflict,
    ConflictRow,
    CreateRow,
    DeleteRow,
    GuardRow,
    RowOp,
    Saved,
    StoredStory,
    StoryStore,
    UpdateRow,
)
from agentic_writing_system.story_bible.document import (
    document_from_stored,
    record_fields,
    record_from_row,
    record_kind,
    story_fields,
)
from agentic_writing_system.story_bible.records import (
    DOCUMENT_LISTS,
    SCHEMA_VERSION,
    Assertion,
    Event,
    Property,
    Record,
    RecordKind,
    Span,
    StoryDocument,
)
from agentic_writing_system.story_bible.rules import (
    Problem,
    Refusal,
    check_document,
    event_ids_in_spans,
    events_on_order_chain,
    events_reached_by_time_points,
    named_ids,
    story_named_ids,
    unit_and_units_below,
)
from agentic_writing_system.story_bible.writes import (
    Applied,
    CreatedRecord,
    Write,
    apply_and_check,
    refusal_message,
)

_FORBID = ConfigDict(extra="forbid")


class Committed(BaseModel):
    model_config = _FORBID

    commit_id: str | None = Field(
        description=(
            "The commit that was written. Null when the writes left the story "
            "as it was, so nothing was stored."
        )
    )
    story_revision: int | None = Field(
        description=(
            "The story's new revision when the commit changed the story's own "
            "fields. Null when it did not."
        )
    )
    revisions: dict[str, int] = Field(
        description="The new revision of each record the commit created or updated."
    )
    deleted: list[str] = Field(
        description=(
            "The ids the commit deleted. Deleting an Entity includes its Properties."
        )
    )
    created: list[CreatedRecord] = Field(
        description=(
            "Each create, in order: the kind, the minted id, and the ref the "
            "create carried."
        )
    )


class CommitPlan(BaseModel):
    model_config = _FORBID

    changeset: list[RowOp]
    created: list[CreatedRecord]
    deleted: list[str]


def _find_record(document: StoryDocument, record_id: str) -> Record | None:
    for attr in DOCUMENT_LISTS.values():
        records: list[Record] = getattr(document, attr)
        for record in records:
            if record.id == record_id:
                return record
    return None


def _check_write_revisions(
    stored: StoredStory, writes: Sequence[Write]
) -> Conflict | None:
    by_id = {r.record_id: r for r in stored.records}
    rows: dict[str | None, ConflictRow] = {}

    for write in writes:
        if write.op == "set_story":
            if write.revision is None:
                continue
            if write.revision != stored.story.revision:
                if None not in rows:
                    rows[None] = ConflictRow(
                        record_id=None,
                        reason="revision_mismatch",
                        current=stored.story,
                    )
        elif write.op in ("update", "delete"):
            if write.revision is None:
                continue
            row = by_id.get(write.id)
            if row is None:
                if write.id not in rows:
                    rows[write.id] = ConflictRow(
                        record_id=write.id,
                        reason="missing",
                        current=None,
                    )
            elif row.revision != write.revision:
                if write.id not in rows:
                    rows[write.id] = ConflictRow(
                        record_id=write.id,
                        reason="revision_mismatch",
                        current=row,
                    )

    if not rows:
        return None
    return Conflict(rows=list(rows.values()))


def build_changeset(
    stored: StoredStory,
    snapshot_doc: StoryDocument,
    applied: Applied,
) -> tuple[list[RowOp], list[str]] | Refusal:
    snapshot_by_id = {r.record_id: r for r in stored.records}
    result_doc = applied.document
    changeset: list[RowOp] = []
    deleted: list[str] = []

    for touched in applied.touched:
        if touched is None:
            before = story_fields(snapshot_doc)
            after = story_fields(result_doc)
            if before != after:
                changeset.append(
                    UpdateRow(
                        record_id=None,
                        expected_revision=stored.story.revision,
                        fields=after,
                        names=story_named_ids(result_doc),
                    )
                )
            continue

        snap_row = snapshot_by_id.get(touched)
        result_record = _find_record(result_doc, touched)

        if snap_row is None and result_record is not None:
            kind = record_kind(result_record)
            changeset.append(
                CreateRow(
                    record_id=touched,
                    kind=kind,
                    fields=record_fields(result_record),
                    names=named_ids(result_record),
                )
            )
        elif snap_row is not None and result_record is None:
            changeset.append(
                DeleteRow(record_id=touched, expected_revision=snap_row.revision)
            )
            deleted.append(touched)
        elif snap_row is not None and result_record is not None:
            snap_kind = cast(RecordKind, snap_row.kind)
            result_kind = record_kind(result_record)
            if snap_kind != result_kind:
                return Refusal(
                    message=(
                        f"Record {touched} cannot change kind from "
                        f"{snap_kind} to {result_kind}."
                    ),
                    problems=[
                        Problem(
                            code="kind_changed",
                            message=(
                                f"Record {touched} cannot change kind from "
                                f"{snap_kind} to {result_kind}."
                            ),
                            record_id=touched,
                        )
                    ],
                )
            before_fields = record_fields(record_from_row(snap_row))
            after_fields = record_fields(result_record)
            if before_fields != after_fields:
                changeset.append(
                    UpdateRow(
                        record_id=touched,
                        expected_revision=snap_row.revision,
                        fields=after_fields,
                        names=named_ids(result_record),
                    )
                )

    # An update or a delete is already the guard for that row. A second
    # operation on the same row is a caller bug, so a row already in the
    # changeset is not guarded again. A create has no snapshot row to pin.
    written = {op.record_id for op in changeset}
    for record_id in _records_to_guard(snapshot_doc, result_doc):
        if record_id in written:
            continue
        snap_row = snapshot_by_id.get(record_id)
        if snap_row is None:
            continue
        changeset.append(
            GuardRow(record_id=record_id, expected_revision=snap_row.revision)
        )

    return changeset, deleted


def _placements(document: StoryDocument) -> dict[str, tuple[str, ...]]:
    """Where each unit sits, as a sorted multiset of list owners.

    ``story`` is the story's ``unit_ids``. Anything else is the parent unit.
    Order inside one list is not placement: a reorder does not move a unit
    into or out of a list.
    """
    found: dict[str, list[str]] = {}
    for unit_id in document.unit_ids:
        found.setdefault(unit_id, []).append("story")
    for unit in document.units:
        for child_id in unit.child_ids:
            found.setdefault(child_id, []).append(unit.id)
    return {unit_id: tuple(sorted(owners)) for unit_id, owners in found.items()}


def _units_whose_placement_changed(
    snapshot: StoryDocument, result: StoryDocument
) -> list[str]:
    before = _placements(snapshot)
    after = _placements(result)
    present = {unit.id for unit in snapshot.units}
    changed: list[str] = []
    for unit_id in [*before, *after]:
        if unit_id in changed or unit_id not in present:
            continue
        if before.get(unit_id) != after.get(unit_id):
            changed.append(unit_id)
    return changed


def _whens(document: StoryDocument) -> dict[str, list[Span]]:
    found: dict[str, list[Span]] = {}
    timed: Sequence[Property | Assertion | Event] = [
        *document.properties,
        *document.assertions,
        *document.events,
    ]
    for record in timed:
        found[record.id] = list(record.when)
    return found


def _events_named_by_added_spans(
    snapshot: StoryDocument, result: StoryDocument
) -> list[str]:
    """Events a span in the result names that the same record did not name before.

    A span that was already on the record is not added, including one that
    only moved within the list. A new record's spans are all added.
    """
    before = _whens(snapshot)
    named: list[str] = []
    seen: set[str] = set()
    for record_id, spans in _whens(result).items():
        remaining = list(before.get(record_id, []))
        for span in spans:
            if span in remaining:
                remaining.remove(span)
                continue
            for event_id in event_ids_in_spans([span]):
                if event_id not in seen:
                    seen.add(event_id)
                    named.append(event_id)
    return named


def _events_whose_when_changed(
    snapshot: StoryDocument, result: StoryDocument
) -> list[str]:
    before = {event.id: event.when for event in snapshot.events}
    return [
        event.id
        for event in result.events
        if event.id in before and before[event.id] != event.when
    ]


def _records_to_guard(snapshot: StoryDocument, result: StoryDocument) -> list[str]:
    """Records a rule reads that this commit did not itself write.

    The three sets from the persistence doc, in that order, without duplicates.
    """
    ordered: list[str] = []
    seen: set[str] = set()

    def add(record_id: str) -> None:
        if record_id not in seen:
            seen.add(record_id)
            ordered.append(record_id)

    for unit_id in _units_whose_placement_changed(snapshot, result):
        for below in unit_and_units_below(snapshot, unit_id):
            add(below)
    for event_id in _events_named_by_added_spans(snapshot, result):
        for reached in events_reached_by_time_points(snapshot, event_id):
            add(reached)
    # The chain as the snapshot has it and as this commit leaves it. The spans
    # the write adds can be the first order span on a chain of time spans.
    for event_id in _events_whose_when_changed(snapshot, result):
        for connected in events_on_order_chain(snapshot, event_id):
            add(connected)
        for connected in events_on_order_chain(result, event_id):
            add(connected)
    return ordered


def plan_commit(
    stored: StoredStory, writes: Sequence[Write]
) -> CommitPlan | Refusal | Conflict:
    snapshot_doc = document_from_stored(stored)
    conflict = _check_write_revisions(stored, writes)
    if conflict is not None:
        return conflict
    applied = apply_and_check(snapshot_doc, writes)
    if isinstance(applied, Refusal):
        return applied
    built = build_changeset(stored, snapshot_doc, applied)
    if isinstance(built, Refusal):
        return built
    changeset, deleted = built
    return CommitPlan(changeset=changeset, created=applied.created, deleted=deleted)


def _committed(plan: CommitPlan, saved: Saved) -> Committed:
    """The commit result the caller sees.

    The store's revisions include every guarded row, because the guard moved
    that row's revision. The result reports a record the commit created or
    updated, and the story's revision when the commit changed the story's own
    fields. A guard is not one of those.
    """
    wrote_story = False
    written: set[str] = set()
    for op in plan.changeset:
        if isinstance(op, UpdateRow) and op.record_id is None:
            wrote_story = True
        elif isinstance(op, CreateRow | UpdateRow) and op.record_id is not None:
            written.add(op.record_id)
    return Committed(
        commit_id=saved.commit_id,
        story_revision=saved.story_revision if wrote_story else None,
        revisions={
            record_id: revision
            for record_id, revision in saved.revisions.items()
            if record_id in written
        },
        deleted=plan.deleted,
        created=plan.created,
    )


async def commit_stored(
    store: StoryStore,
    user_id: str,
    story_id: str,
    writes: Sequence[Write],
    source: CommitSource,
    stored: StoredStory,
) -> Committed | Refusal | Conflict:
    """Plan and save against a snapshot the caller already loaded.

    ``commit`` loads its own snapshot. A tool that loaded in order to stamp
    revisions uses this, so the plan and the save are that same snapshot.
    """
    plan = plan_commit(stored, writes)
    if isinstance(plan, Refusal | Conflict):
        return plan
    if not plan.changeset:
        return Committed(
            commit_id=None,
            story_revision=None,
            revisions={},
            deleted=plan.deleted,
            created=plan.created,
        )
    outcome = await store.save(user_id, story_id, plan.changeset, source)
    if isinstance(outcome, Conflict):
        return outcome
    assert isinstance(outcome, Saved)
    return _committed(plan, outcome)


async def commit(
    store: StoryStore,
    user_id: str,
    story_id: str,
    writes: Sequence[Write],
    source: CommitSource,
) -> Committed | Refusal | Conflict:
    stored = await store.load(user_id, story_id)
    return await commit_stored(store, user_id, story_id, writes, source, stored)


def check_import(document: StoryDocument) -> Refusal | None:
    if document.schema_version != SCHEMA_VERSION:
        return Refusal(
            message=(
                f"The file's schema version is {document.schema_version}; "
                f"this application reads version {SCHEMA_VERSION}."
            ),
            problems=[
                Problem(
                    code="schema_version",
                    message=(
                        f"The file's schema version is {document.schema_version}; "
                        f"this application reads version {SCHEMA_VERSION}."
                    ),
                )
            ],
        )
    problems = check_document(document)
    if problems:
        return Refusal(message=refusal_message(problems), problems=problems)
    return None


def import_changeset(story_revision: int, document: StoryDocument) -> list[RowOp]:
    ops: list[RowOp] = []
    for kind in DOCUMENT_LISTS:
        for record in getattr(document, DOCUMENT_LISTS[kind]):
            ops.append(
                CreateRow(
                    record_id=record.id,
                    kind=kind,
                    fields=record_fields(record),
                    names=named_ids(record),
                )
            )
    if story_fields(document) != story_fields(StoryDocument()):
        ops.append(
            UpdateRow(
                record_id=None,
                expected_revision=story_revision,
                fields=story_fields(document),
                names=story_named_ids(document),
            )
        )
    return ops


async def import_story(
    store: StoryStore,
    user_id: str,
    document: StoryDocument,
    run_id: str | None = None,
) -> str | Refusal:
    refusal = check_import(document)
    if refusal is not None:
        return refusal
    story_row = await store.create(user_id)
    changeset = import_changeset(story_row.revision, document)
    if changeset:
        outcome = await store.save(
            user_id,
            story_row.story_id,
            changeset,
            CommitSource(source="import", run_id=run_id),
        )
        if isinstance(outcome, Conflict):
            await store.delete(user_id, story_row.story_id)
            msg = "import conflict on an otherwise unused story"
            raise RuntimeError(msg)
    return story_row.story_id
