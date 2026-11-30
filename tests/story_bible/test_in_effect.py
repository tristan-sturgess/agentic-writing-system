"""Which commits a later revert has undone.

The walk is the one the history view states: newest first, and a revert that
a still-later revert undid no longer undoes anything.
"""

from __future__ import annotations

from datetime import UTC, datetime

from agentic_writing_system.agents.story_tools.history import history_summary
from agentic_writing_system.stores.story_store import CommitRecord
from agentic_writing_system.story_bible.revert import undone_ids


def _commit(commit_id: str, reverts: list[str] | None = None) -> CommitRecord:
    return CommitRecord(
        commit_id=commit_id,
        story_id="story",
        user_id="user",
        committed_at=datetime(2026, 1, 1, tzinfo=UTC),
        source="revert" if reverts else "user",
        thread_id=None,
        run_id=None,
        tool_call_id=None,
        reverts=list(reverts or []),
        changes=[],
    )


def test_a_revert_marks_what_it_undid() -> None:
    edit = _commit("edit")
    undo = _commit("undo", ["edit"])
    assert undone_ids([undo, edit]) == {"edit"}


def test_reverting_a_revert_puts_the_original_back() -> None:
    edit = _commit("edit")
    undo = _commit("undo", ["edit"])
    redo = _commit("redo", ["undo"])
    assert undone_ids([redo, undo, edit]) == {"undo"}

    undo_again = _commit("undo-again", ["redo"])
    assert undone_ids([undo_again, redo, undo, edit]) == {"redo", "edit"}


def test_a_reverted_revert_does_not_hide_an_older_one() -> None:
    """Undoing the middle revert leaves the oldest revert in effect."""
    original = _commit("original")
    first = _commit("first", ["original"])
    middle = _commit("middle", ["first"])
    latest = _commit("latest", ["middle"])
    assert undone_ids([latest, middle, first, original]) == {"middle", "original"}


def test_a_revert_that_is_being_taken_back_undoes_nothing() -> None:
    edit = _commit("edit")
    undo = _commit("undo", ["edit"])
    assert undone_ids([undo, edit], taken_back={"undo", "edit"}) == set()

    outside = _commit("outside", ["undo"])
    assert undone_ids([outside, undo, edit], taken_back={"undo", "edit"}) == {"undo"}


def test_the_history_tool_uses_the_same_rule() -> None:
    summary = history_summary(
        [_commit("redo", ["undo"]), _commit("undo", ["edit"]), _commit("edit")],
        limit=10,
        record_id=None,
        thread_id=None,
    )
    flags = {item.commit_id: item.reverted for item in summary.commits}
    assert flags == {"redo": False, "undo": True, "edit": False}
