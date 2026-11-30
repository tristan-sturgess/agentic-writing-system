"""The history summary a turn can read without the before and after.

Built from the commit records the store already returns. ``read_commit`` is the
one that returns a commit the way the history endpoint does.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.stores.story_store import Change, CommitRecord, SourceKind

_FORBID = ConfigDict(extra="forbid")

_PRIMARY = {
    "entity": "name",
    "property": "statement",
    "assertion": "statement",
    "event": "title",
    "unit": "title",
    "arc": "title",
    "story": "title",
}


class HistoryChange(BaseModel):
    """One record a commit created, updated, or deleted, without the values."""

    model_config = _FORBID

    operation: Literal["create", "update", "delete"] = Field(
        description="Whether the commit created, updated, or deleted the record."
    )
    kind: str = Field(
        description="The record's kind, or story for a change on the story itself."
    )
    id: str | None = Field(
        description="The record. Null when the change is the story itself."
    )
    text: str = Field(
        description=(
            "The primary text after the change, or before it when the change "
            "deleted the record. The story's text is its title."
        )
    )
    fields: list[str] = Field(
        description="The names of the fields that differ. Not their values."
    )


class HistoryCommit(BaseModel):
    """One commit in the summary. The before and after are not here."""

    model_config = _FORBID

    commit_id: str = Field(
        description="The commit. Pass this to read_commit or revert_commits."
    )
    committed_at: datetime = Field(description="When the commit was stored, in UTC.")
    source: SourceKind = Field(
        description=(
            "Where it came from: user, tool, api, import, draft, revert, or eval."
        )
    )
    by_this_conversation: bool = Field(
        description="True when this conversation's thread made the commit."
    )
    reverts: list[str] = Field(
        description="The commits this one undid. Empty when it is not a revert."
    )
    reverted: bool = Field(
        description=(
            "True when a later commit lists this one in its reverts. The later "
            "commit stays in the history too."
        )
    )
    changes: list[HistoryChange] = Field(
        description="What the commit changed, without the before and after."
    )


class HistorySummary(BaseModel):
    """Commits, newest first, up to the asked limit."""

    model_config = _FORBID

    commits: list[HistoryCommit]


def _text(kind: str, fields: dict[str, Any] | None) -> str:
    if not fields:
        return ""
    key = _PRIMARY.get(kind)
    if key is None:
        return ""
    value = fields.get(key, "")
    return value if isinstance(value, str) else ""


def _fields(change: Change) -> list[str]:
    before = change.before or {}
    after = change.after or {}
    if change.op == "create":
        return list(after)
    if change.op == "delete":
        return list(before)
    names = list(after)
    names.extend(key for key in before if key not in after)
    return [key for key in names if before.get(key) != after.get(key)]


def _change(change: Change) -> HistoryChange:
    image = change.before if change.op == "delete" else change.after
    return HistoryChange(
        operation=change.op,
        kind=change.kind,
        id=change.record_id,
        text=_text(change.kind, image),
        fields=_fields(change),
    )


def _reverted(commits: list[CommitRecord]) -> set[str]:
    """Commit ids some commit lists in ``reverts``.

    A revert names commits that already exist, so a listing is a later revert.
    Undoing that revert does not clear the mark: the original id is still in
    the first revert's list.
    """
    undone: set[str] = set()
    for commit in commits:
        undone.update(commit.reverts)
    return undone


def history_summary(
    commits: list[CommitRecord],
    *,
    limit: int,
    record_id: str | None,
    thread_id: str | None,
) -> HistorySummary:
    """``limit`` matching commits, newest first.

    ``record_id``, when given, is applied before the limit, so the count is of
    commits that changed that record. A thread id matches this conversation
    only when it is non-empty: a hand edit has none.
    """
    undone = _reverted(commits)
    matched = commits
    if record_id is not None:
        matched = [
            commit
            for commit in commits
            if any(change.record_id == record_id for change in commit.changes)
        ]
    this_thread = thread_id is not None and thread_id != ""
    chosen = [
        HistoryCommit(
            commit_id=commit.commit_id,
            committed_at=commit.committed_at,
            source=commit.source,
            by_this_conversation=this_thread and commit.thread_id == thread_id,
            reverts=list(commit.reverts),
            reverted=commit.commit_id in undone,
            changes=[_change(change) for change in commit.changes],
        )
        for commit in matched[:limit]
    ]
    return HistorySummary(commits=chosen)
