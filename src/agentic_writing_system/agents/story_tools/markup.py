"""Refuse a write whose string arguments contain tool-call markup.

Version 2 stored field values that still held the tool-call XML, including a
``<parameter>`` tag or the closing tag of a sibling argument concatenated into
an earlier string. The check runs in the write tool, before the commit. A
writer's edit is not checked: the writer can type these characters on purpose.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Substring markers, as leaked. An opening marker has no closing ``>`` so a tag
# with attributes (``<parameter name=...>``) still matches. The ``antml:``
# forms are the same tags with that prefix.
_MARKERS = (
    "<parameter",
    "</parameter>",
    "<invoke",
    "</invoke>",
    "<function_calls",
    "</function_calls>",
    "<tool_call",
    "</tool_call>",
)


def _antml(marker: str) -> str:
    if marker.startswith("</"):
        return "</antml:" + marker[2:]
    return "<antml:" + marker[1:]


_ALL_MARKERS = tuple(piece for marker in _MARKERS for piece in (marker, _antml(marker)))

_FORBID = ConfigDict(extra="forbid")


class MarkupProblem(BaseModel):
    """One leaked string. The keys match a commit refusal's problem."""

    model_config = _FORBID

    code: Literal["leaked_markup"] = "leaked_markup"
    message: str
    record_id: None = None
    field: str
    write_index: int = 0
    ids: list[str] = Field(default_factory=list)
    legal_ids: list[str] = Field(default_factory=list)
    referring: list[str] = Field(default_factory=list)


class MarkupRefusal(BaseModel):
    """The same shape as a commit refusal. Nothing was stored."""

    model_config = _FORBID

    message: str
    problems: list[MarkupProblem]


def _name_pattern(names: frozenset[str]) -> re.Pattern[str] | None:
    """An opening or closing tag whose name is exactly one argument name.

    ``<name>`` matches and ``<namespace>`` does not. The ``antml:`` prefix is
    included because a leaked sibling tag can carry it too.
    """
    if not names:
        return None
    body = "|".join(re.escape(name) for name in sorted(names))
    return re.compile(rf"</?(?:antml:)?(?:{body})(?=[\s>/])")


def contains_tool_tag(value: object) -> bool:
    """Whether a stored value contains a tool-call tag, at any nesting."""
    if isinstance(value, str):
        return any(marker in value for marker in _ALL_MARKERS)
    if isinstance(value, dict):
        return any(contains_tool_tag(item) for item in value.values())
    if isinstance(value, list):
        return any(contains_tool_tag(item) for item in value)
    return False


def _leaked(text: str, pattern: re.Pattern[str] | None) -> bool:
    if any(marker in text for marker in _ALL_MARKERS):
        return True
    return pattern is not None and pattern.search(text) is not None


def _walk(
    value: object,
    pattern: re.Pattern[str] | None,
    path: str,
    found: list[str],
) -> None:
    if isinstance(value, str):
        if path and _leaked(value, pattern):
            found.append(path)
        return
    if isinstance(value, BaseModel):
        for name in type(value).model_fields:
            child = f"{path}.{name}" if path else name
            _walk(getattr(value, name), pattern, child, found)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            child = f"{path}.{key}" if path else str(key)
            _walk(item, pattern, child, found)
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _walk(item, pattern, f"{path}.{index}", found)


def markup_refusal(payload: BaseModel) -> MarkupRefusal | None:
    """A refusal when any string in ``payload`` contains leaked markup.

    ``runtime`` is not an argument. The field named in the refusal is the path
    of the string, and the first write is the only write this tool would make.
    """
    fields = type(payload).model_fields
    names = frozenset(name for name in fields if name != "runtime")
    pattern = _name_pattern(names)
    found: list[str] = []
    for name in fields:
        if name == "runtime":
            continue
        _walk(getattr(payload, name), pattern, name, found)
    if not found:
        return None
    problems = [
        MarkupProblem(
            field=path,
            message=(
                f"{path} contains a tool-call tag. The value was not stored. "
                "Remove the tag and send the field again."
            ),
        )
        for path in found
    ]
    if len(problems) == 1:
        message = problems[0].message
    else:
        message = f"{len(problems)} problems. The first: {problems[0].message}"
    return MarkupRefusal(message=message, problems=problems)
