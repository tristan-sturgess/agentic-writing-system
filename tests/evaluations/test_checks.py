"""Structural checks against tool records and commits. No model."""

from __future__ import annotations

from datetime import UTC, datetime

from agentic_writing_system.call_log.records import (
    LoggedToolCall,
    ModelCallRecord,
    ToolCallRecord,
    ToolStatus,
)
from agentic_writing_system.evaluations.checks import (
    no_prose_check,
    prose_only_check,
    structural_checks,
    tool_summary,
)
from agentic_writing_system.stores.story_store import Change, CommitRecord
from agentic_writing_system.story_bible.records import (
    Entity,
    NarrativeUnit,
    Property,
    StoryDocument,
)


def _model(call_id: str = "m1") -> ModelCallRecord:
    return ModelCallRecord(
        call_id=call_id,
        status="success",
        started_at="2026-12-12T00:00:00+00:00",
        tools=["create_entity"],
        response_tool_calls=[LoggedToolCall(name="create_entity", id="t1")],
        run_id="turn-1",
    )


def _tool(
    *,
    status: ToolStatus = "success",
    result: object = None,
    error: str = "",
    tool_name: str = "create_entity",
) -> ToolCallRecord:
    return ToolCallRecord(
        call_id="tool-1",
        parent_call_id="m1",
        tool_call_id="t1",
        status=status,
        tool_name=tool_name,
        started_at="2026-12-12T00:00:01+00:00",
        result=result,
        error=error,
    )


def _commit(record_id: str = "mara", commit_id: str = "c1") -> CommitRecord:
    return CommitRecord(
        commit_id=commit_id,
        story_id="s",
        user_id="u",
        committed_at=datetime(2026, 12, 12, tzinfo=UTC),
        source="tool",
        thread_id="thread",
        run_id="turn-1",
        tool_call_id="t1",
        reverts=[],
        changes=[
            Change(
                record_id=record_id,
                kind="entity",
                op="create",
                before=None,
                after={"name": "Mara"},
            )
        ],
    )


def test_a_create_whose_commit_matches_the_result_passes() -> None:
    result = {
        "commit_id": "c1",
        "created": [{"kind": "entity", "id": "mara", "ref": None}],
    }
    checks = structural_checks(
        [_model()],
        [_tool(result=result)],
        [_commit()],
        StoryDocument(entities=[Entity(id="mara", name="Mara")]),
    )
    assert {check.name: check.status for check in checks} == {
        "tool_calls": "pass",
        "id_handling": "pass",
    }


def test_an_error_with_a_commit_fails_and_a_dangling_reference_fails() -> None:
    checks = structural_checks(
        [_model()],
        [
            _tool(
                status="error",
                error='{"problems": [{"code": "unknown_id", "ids": ["nope"]}]}',
            )
        ],
        [_commit()],
        StoryDocument(
            properties=[Property(id="p", entity_id="missing", statement="Gone.")]
        ),
    )
    by_name = {check.name: check for check in checks}
    assert by_name["tool_calls"].status == "fail"
    assert "has a commit" in by_name["tool_calls"].detail
    assert by_name["id_handling"].status == "fail"
    assert "legal ids" in by_name["id_handling"].detail
    assert "missing" in by_name["id_handling"].detail


def test_a_corrected_error_still_counts() -> None:
    summary = tool_summary(
        [_model()],
        [_tool(status="error", error="no")],
        message_count=2,
    )
    assert summary.errors == 1
    assert summary.tool_calls == 1
    assert summary.messages_without_tool_calls == 1


def _scene(prose: str = "", brief: str = "Mara leaves.") -> StoryDocument:
    return StoryDocument(
        entities=[Entity(id="mara", name="Mara")],
        units=[
            NarrativeUnit(
                id="dock",
                title="The dock",
                brief=brief,
                subject_ids=["mara"],
                prose=prose,
            )
        ],
        unit_ids=["dock"],
    )


def test_prose_only_passes_when_only_the_leaf_prose_changed() -> None:
    check = prose_only_check(_scene(), _scene("She left."))
    assert check.status == "pass"
    assert check.name == "prose_only"


def test_prose_only_fails_when_the_prose_is_empty_or_the_brief_changes() -> None:
    empty = prose_only_check(_scene(), _scene())
    assert empty.status == "fail"
    assert "empty" in empty.detail
    brief = prose_only_check(_scene("She left."), _scene("She left.", brief="Stay."))
    assert brief.status == "fail"
    tagged = prose_only_check(_scene(), _scene("She left <tool_call"))
    assert tagged.status == "fail"
    assert "tool-call" in tagged.detail


def test_prose_only_accepts_a_scene_written_as_sections() -> None:
    before = _sectioned()
    after = _sectioned(meet="They met.", fight="They fought.")
    assert prose_only_check(before, after).status == "pass"
    empty = prose_only_check(before, _sectioned(meet="They met."))
    assert empty.status == "fail"
    assert "empty" in empty.detail
    scene_prose = _sectioned(meet="They met.", fight="They fought.")
    scene_prose.units[0].prose = "joined by the run"
    changed = prose_only_check(before, scene_prose)
    assert changed.status == "fail"


def _sectioned(meet: str = "", fight: str = "") -> StoryDocument:
    return StoryDocument(
        units=[
            NarrativeUnit(
                id="gate",
                title="The gate",
                type="scene",
                brief="One stretch.",
                child_ids=["meet", "fight"],
            ),
            NarrativeUnit(
                id="meet",
                title="They meet",
                type="section",
                brief="They arrive.",
                prose=meet,
            ),
            NarrativeUnit(
                id="fight",
                title="They fight",
                type="section",
                brief="End it.",
                prose=fight,
            ),
        ],
        unit_ids=["gate"],
    )


def test_no_prose_fails_when_a_unit_has_prose() -> None:
    assert no_prose_check(_scene()).status == "pass"
    written = no_prose_check(_scene("She left."))
    assert written.status == "fail"
    assert "dock" in written.detail
