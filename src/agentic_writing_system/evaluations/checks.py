"""Deterministic checks and the tool summary. None of this calls a model.

`tool_calls` and `id_handling` read the cited model calls, their tool
records, and the story's commits. Expectations are a separate checker.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any
from uuid import uuid4

from agentic_writing_system.agents.story_tools.markup import contains_tool_tag
from agentic_writing_system.call_log.records import (
    ModelCallRecord,
    ToolCallRecord,
)
from agentic_writing_system.evaluations.models import Check, ToolSummary
from agentic_writing_system.stores.story_store import CommitRecord
from agentic_writing_system.story_bible.records import StoryDocument

# Tools whose success result is a commit outcome. A read does not report one.
WRITE_TOOLS = frozenset(
    {
        "set_framing",
        "create_entity",
        "create_property",
        "create_assertion",
        "create_event",
        "create_arc",
        "update_entity",
        "update_property",
        "update_assertion",
        "update_event",
        "update_arc",
        "delete_record",
        "revert_commits",
    }
)

_ID_LISTS = (
    "entity_ids",
    "event_ids",
    "arc_ids",
    "unit_ids",
    "child_ids",
    "subject_ids",
)
_POINT_KEYS = ("at", "start", "end", "after", "before")


def tool_summary(
    model_calls: list[ModelCallRecord],
    tool_calls: list[ToolCallRecord],
    *,
    message_count: int,
) -> ToolSummary:
    """Counts. A corrected error is still counted. It does not fail a check."""
    parents_with_tools = {record.parent_call_id for record in tool_calls}
    runs_with_tools = {
        record.run_id
        for record in model_calls
        if record.call_id in parents_with_tools and record.run_id
    }
    return ToolSummary(
        tool_calls=len(tool_calls),
        errors=sum(1 for record in tool_calls if record.status == "error"),
        messages_without_tool_calls=max(0, message_count - len(runs_with_tools)),
    )


def structural_checks(
    model_calls: list[ModelCallRecord],
    tool_calls: list[ToolCallRecord],
    commits: list[CommitRecord],
    bible_after: StoryDocument,
) -> list[Check]:
    """`tool_calls` and `id_handling`, in that order."""
    return [
        _check("tool_calls", _tool_call_problems(model_calls, tool_calls, commits)),
        _check(
            "id_handling",
            _id_problems(tool_calls, commits, bible_after),
        ),
    ]


def no_prose_check(bible_after: StoryDocument) -> Check:
    """`no_prose`: the narrative planner wrote no scene text."""
    filled = [unit.id for unit in bible_after.units if unit.prose]
    detail = ""
    if filled:
        detail = f"Prose was written on {', '.join(filled)}."
    return _check("no_prose", [detail] if detail else [])


def prose_only_check(before: StoryDocument, after: StoryDocument) -> Check:
    """`prose_only`: only the prose a scene run may write changed.

    A scene with sections writes those sections. Any other story writes its one
    leaf. The two built fixtures are each one leaf.
    """
    return _check("prose_only", _prose_only_problems(before, after))


def _prose_only_problems(before: StoryDocument, after: StoryDocument) -> list[str]:
    writable = _writable_ids(after)
    if writable is None:
        leaves = [unit for unit in after.units if not unit.child_ids]
        return [f"Expected one leaf. Found {len(leaves)}."]
    by_id = {unit.id: unit for unit in after.units}
    for unit_id in writable:
        unit = by_id[unit_id]
        if not unit.prose.strip():
            return ["A unit the run writes has empty prose."]
        if contains_tool_tag(unit.prose):
            return ["A unit the run writes contains a tool-call tag."]
    before_rest = _without_prose(before, writable)
    after_rest = _without_prose(after, writable)
    if before_rest != after_rest:
        return ["The story changed outside the prose the run writes."]
    return []


def _writable_ids(document: StoryDocument) -> list[str] | None:
    """The units a scene run may write, in reading order, or None."""
    sectioned = [
        unit for unit in document.units if unit.type == "scene" and unit.child_ids
    ]
    leaves = [unit for unit in document.units if not unit.child_ids]
    if len(sectioned) == 1:
        children = list(sectioned[0].child_ids)
        known = {unit.id for unit in document.units}
        if children and {unit.id for unit in leaves} <= set(children):
            return [child_id for child_id in children if child_id in known]
        return None
    if len(leaves) == 1:
        return [leaves[0].id]
    return None


def _without_prose(document: StoryDocument, unit_ids: list[str]) -> dict[str, Any]:
    dumped = document.model_dump(mode="json")
    units = dumped.get("units")
    clearing = set(unit_ids)
    if isinstance(units, list):
        for unit in units:
            if isinstance(unit, dict) and unit.get("id") in clearing:
                unit["prose"] = ""
    return dumped


def _check(name: str, problems: list[str]) -> Check:
    return Check(
        check_id=str(uuid4()),
        name=name,
        status="pass" if not problems else "fail",
        detail="" if not problems else " ".join(problems),
    )


def _tool_call_problems(
    model_calls: list[ModelCallRecord],
    tool_calls: list[ToolCallRecord],
    commits: list[CommitRecord],
) -> list[str]:
    problems: list[str] = []
    by_parent = {record.call_id: record for record in model_calls}
    for record in model_calls:
        offered = set(record.tools)
        for requested in record.response_tool_calls:
            if requested.name not in offered:
                problems.append(
                    f"{record.call_id} requested {requested.name}, "
                    "which that call did not offer."
                )
    by_tool_call: dict[str, list[CommitRecord]] = defaultdict(list)
    for commit in commits:
        if commit.tool_call_id:
            by_tool_call[commit.tool_call_id].append(commit)
    for tool in tool_calls:
        if tool.parent_call_id not in by_parent:
            continue
        matched = by_tool_call.get(tool.tool_call_id, [])
        if tool.status == "error":
            if matched:
                problems.append(
                    f"{tool.tool_name} {tool.tool_call_id} failed "
                    "and still has a commit."
                )
            continue
        if tool.tool_name not in WRITE_TOOLS:
            continue
        reported = _commit_id(tool.result)
        if reported is None:
            if matched:
                problems.append(
                    f"{tool.tool_name} {tool.tool_call_id} reported no commit "
                    "and has one."
                )
            continue
        if len(matched) != 1 or matched[0].commit_id != reported:
            problems.append(
                f"{tool.tool_name} {tool.tool_call_id} reported commit "
                f"{reported}, and the history does not have exactly that commit."
            )
            continue
        mismatch = _changes_mismatch(matched[0], tool.result)
        if mismatch:
            problems.append(mismatch)
        if any(contains_tool_tag(change.after) for change in matched[0].changes):
            problems.append(
                f"Commit {reported} stores a tool-call tag in an after-image."
            )
    return problems


def _id_problems(
    tool_calls: list[ToolCallRecord],
    commits: list[CommitRecord],
    bible_after: StoryDocument,
) -> list[str]:
    problems: list[str] = []
    by_tool_call: dict[str, list[CommitRecord]] = defaultdict(list)
    for commit in commits:
        if commit.tool_call_id:
            by_tool_call[commit.tool_call_id].append(commit)
    for tool in tool_calls:
        if tool.status != "error":
            continue
        body = _object(tool.error if tool.error else tool.result)
        for problem in _unknown_id_problems(body):
            if "legal_ids" not in problem:
                problems.append(
                    f"{tool.tool_name} {tool.tool_call_id} reported an unknown "
                    "id and did not name the legal ids."
                )
        if _unknown_id_problems(body) and by_tool_call.get(tool.tool_call_id):
            problems.append(
                f"{tool.tool_name} {tool.tool_call_id} reported an unknown "
                "id and has a commit."
            )
    problems.extend(_replay(commits))
    for create_problem in _create_ids(tool_calls, by_tool_call):
        problems.append(create_problem)
    missing = unresolved_references(bible_after)
    if missing:
        listed = ", ".join(sorted(missing))
        problems.append(f"bible_after names ids that are not records: {listed}.")
    return problems


def _create_ids(
    tool_calls: list[ToolCallRecord],
    by_tool_call: dict[str, list[CommitRecord]],
) -> list[str]:
    problems: list[str] = []
    for tool in tool_calls:
        if tool.status != "success" or tool.tool_name not in WRITE_TOOLS:
            continue
        body = _object(tool.result)
        created = body.get("created")
        if not isinstance(created, list):
            continue
        matched = by_tool_call.get(tool.tool_call_id, [])
        if len(matched) != 1:
            continue
        stored = {
            change.record_id
            for change in matched[0].changes
            if change.op == "create" and change.record_id
        }
        supplied = _supplied_id(tool.arguments)
        for item in created:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                continue
            minted = item["id"]
            if minted not in stored:
                problems.append(
                    f"{tool.tool_name} returned id {minted}, which the commit "
                    "did not create."
                )
            if supplied is not None and supplied in stored and supplied != minted:
                problems.append(
                    f"{tool.tool_name} stored the supplied id {supplied} "
                    f"instead of {minted}."
                )
    return problems


def _replay(commits: list[CommitRecord]) -> list[str]:
    """Walk commits oldest first. An update or a reference must name a live id."""
    problems: list[str] = []
    live: set[str] = set()
    oldest_first = list(reversed(commits))
    for commit in oldest_first:
        for change in commit.changes:
            known = set(live)
            if change.op == "create" and change.record_id:
                known.add(change.record_id)
            if change.op in {"update", "delete"} and change.record_id not in live:
                problems.append(
                    f"Commit {commit.commit_id} {change.op}s {change.record_id}, "
                    "which did not exist."
                )
            for ref in _ref_ids(change.after):
                if ref not in known:
                    problems.append(
                        f"Commit {commit.commit_id} names {ref}, which did not exist."
                    )
            if change.op == "create" and change.record_id:
                live.add(change.record_id)
            elif change.op == "delete" and change.record_id:
                live.discard(change.record_id)
    return problems


def unresolved_references(document: StoryDocument) -> set[str]:
    """Ids the document names that are not ids of its records."""
    defined = {
        record.id
        for group in (
            document.entities,
            document.properties,
            document.assertions,
            document.events,
            document.units,
            document.arcs,
        )
        for record in group
    }
    named: set[str] = set(document.unit_ids)
    for prop in document.properties:
        named.add(prop.entity_id)
        if prop.caused_by:
            named.add(prop.caused_by)
        named.update(_span_ids(prop.when))
    for assertion in document.assertions:
        named.update(assertion.entity_ids)
        named.update(assertion.event_ids)
        named.update(assertion.arc_ids)
        if assertion.caused_by:
            named.add(assertion.caused_by)
        named.update(_span_ids(assertion.when))
    for event in document.events:
        named.update(event.entity_ids)
        named.update(_span_ids(event.when))
    for unit in document.units:
        named.update(unit.child_ids)
        named.update(unit.subject_ids)
    for arc in document.arcs:
        named.update(arc.event_ids)
    named.discard("")
    return named - defined


def _span_ids(spans: list[Any]) -> set[str]:
    found: set[str] = set()
    for span in spans:
        dumped = span.model_dump(mode="json") if hasattr(span, "model_dump") else span
        if isinstance(dumped, dict):
            found.update(_point_ids(dumped))
    return found


def _point_ids(span: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for key in _POINT_KEYS:
        point = span.get(key)
        if isinstance(point, dict) and isinstance(point.get("event_id"), str):
            found.add(point["event_id"])
    return found


def _ref_ids(after: dict[str, Any] | None) -> set[str]:
    if not after:
        return set()
    found: set[str] = set()
    for key in ("entity_id", "caused_by"):
        value = after.get(key)
        if isinstance(value, str) and value:
            found.add(value)
    for key in _ID_LISTS:
        value = after.get(key)
        if isinstance(value, list):
            found.update(item for item in value if isinstance(item, str) and item)
    when = after.get("when")
    if isinstance(when, list):
        for span in when:
            if isinstance(span, dict):
                found.update(_point_ids(span))
    return found


def _commit_id(result: object) -> str | None:
    body = _object(result)
    value = body.get("commit_id")
    if isinstance(value, str) and value:
        return value
    return None


def _changes_mismatch(commit: CommitRecord, result: object) -> str:
    body = _object(result)
    created = {
        item["id"]
        for item in body.get("created", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    deleted = {
        item for item in body.get("deleted", []) if isinstance(item, str) and item
    }
    stored_created = {
        change.record_id
        for change in commit.changes
        if change.op == "create" and change.record_id
    }
    stored_deleted = {
        change.record_id
        for change in commit.changes
        if change.op == "delete" and change.record_id
    }
    if created != stored_created or deleted != stored_deleted:
        return (
            f"Commit {commit.commit_id} does not match the created and "
            "deleted ids the tool reported."
        )
    return ""


def _unknown_id_problems(body: dict[str, Any]) -> list[dict[str, Any]]:
    problems = body.get("problems")
    if not isinstance(problems, list):
        return []
    found: list[dict[str, Any]] = []
    for item in problems:
        if isinstance(item, dict) and item.get("code") == "unknown_id":
            found.append(item)
    return found


def _object(value: object) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value:
        try:
            loaded = json.loads(value)
        except json.JSONDecodeError:
            return {}
        if isinstance(loaded, dict):
            return loaded
    return {}


def _supplied_id(arguments: object) -> str | None:
    body = _object(arguments)
    value = body.get("id")
    if isinstance(value, str) and value:
        return value
    return None
