"""Whether a commit that conflicted may run again.

The screen does not reapply. The writer sees the conflict. A write tool calls
this with the snapshot its first attempt loaded and the story as reloaded.
When the answer is yes, the tool runs the commit again against that reloaded
story, which stamps the new revisions and, for a create, mints the next slug.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from agentic_writing_system.stores.story_store import (
    Conflict,
    ConflictRow,
    CreateRow,
    DeleteRow,
    RecordRow,
    StoredStory,
    StoryRow,
    UpdateRow,
)
from agentic_writing_system.story_bible.commit import CommitPlan, plan_commit
from agentic_writing_system.story_bible.writes import Write


def may_reapply(
    writes: Sequence[Write],
    first: StoredStory,
    current: StoredStory,
) -> Conflict | None:
    """None when the commit may run again.

    A conflict names the update or delete whose fields differ from the first
    snapshot, or whose record is gone, each with its current state. Nothing
    was written. A create is reapplied. So is an update or delete whose fields
    are unchanged, even when the revision moved. The comparison is against
    ``first``, not against a later attempt.

    A record the commit only guards is not compared. The write does not
    overwrite it, so nothing of the other writer's is lost by running again,
    and the rules are checked against the reloaded story. Two calls that date
    two Events of one order chain each guard the Event the other writes: the
    second must run again, not come back as changed.

    For a record, the compared value is the row's ``fields``. For the story
    row it is the same: ``fields``, the framing dict, which includes
    ``unit_ids``. Revision, names, owner, schema version, and the timestamps
    are not compared.
    """
    planned = plan_commit(first, writes)
    if not isinstance(planned, CommitPlan):
        msg = "reapply was asked about writes the first snapshot does not accept"
        raise RuntimeError(msg)
    rows: list[ConflictRow] = []
    for op in planned.changeset:
        if isinstance(op, CreateRow):
            continue
        if not isinstance(op, UpdateRow | DeleteRow):
            continue
        first_fields = _fields(first, op.record_id)
        current_row = _row(current, op.record_id)
        current_fields = None if current_row is None else dict(current_row.fields)
        if current_row is not None and current_fields == first_fields:
            continue
        rows.append(
            ConflictRow(
                record_id=op.record_id,
                reason="missing" if current_row is None else "revision_mismatch",
                current=current_row,
            )
        )
    if not rows:
        return None
    return Conflict(rows=rows)


def _row(stored: StoredStory, record_id: str | None) -> RecordRow | StoryRow | None:
    if record_id is None:
        return stored.story
    for row in stored.records:
        if row.record_id == record_id:
            return row
    return None


def _fields(stored: StoredStory, record_id: str | None) -> dict[str, Any] | None:
    row = _row(stored, record_id)
    if row is None:
        return None
    return dict(row.fields)
