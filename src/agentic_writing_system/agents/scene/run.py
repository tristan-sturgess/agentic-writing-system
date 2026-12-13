"""The scene-writing graph: outline, draft, critique, rewrite, apply.

Each model node is an agent from the shared builder. The draft's reply is the
prose. It is committed only when the model finishes it. A quote that does not
occur exactly once, or that overlaps a quote already applied, is left as the
draft wrote it.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, ValidationError

from agentic_writing_system.agents.binding import ModelBinding, ModelBindings
from agentic_writing_system.agents.scene.gather import gather_material
from agentic_writing_system.agents.scene.prompts import (
    CRITIQUE_PROMPT,
    DRAFT_PROMPT,
    OUTLINE_PROMPT,
    REWRITE_PROMPT,
)
from agentic_writing_system.agents.scene.schemas import (
    SceneAnnotation,
    SceneCritique,
    SceneOutline,
    SceneRewrite,
)
from agentic_writing_system.agents.stop import StopCheckMiddleware, TurnControl
from agentic_writing_system.agents.story_tools.markup import contains_tool_tag
from agentic_writing_system.stores.story_store import (
    CommitSource,
    Conflict,
    StoredStory,
    StoryStore,
)
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.story_bible.records import NarrativeUnitPatch
from agentic_writing_system.story_bible.rules import Refusal
from agentic_writing_system.story_bible.writes import UpdateUnit

OUTLINE_NODE = "scene_outline"
DRAFT_NODE = "scene_draft"
CRITIQUE_NODE = "scene_critique"
REWRITE_NODE = "scene_rewrite"
SCENE_WORKFLOW = "scene"

NOT_A_LEAF = "Prose is written on a leaf. This unit has units inside it."
WOULD_REPLACE = "This run would replace the prose already on this unit."
UNIT_MISSING = "Unit not found."
CUT_OFF = "The reply was cut off by the length limit."
EMPTY_REPLY = "The reply was empty."
TOOL_TAG = "The reply contained a tool-call tag."
UNIT_CHANGED = "The unit changed since this run read it."
STOPPED = "The scene run was stopped."
OUTLINE_FAILED = "The outline did not finish."
CRITIQUE_FAILED = "The critique did not finish."

_KEPT_ANNOTATIONS = 4

SceneStatus = Literal[
    "finished",
    "error",
    "cancelled",
    "not_a_leaf",
    "would_replace",
    "missing",
]


@dataclass(frozen=True)
class SceneResult:
    """What one scene run left on the unit, and why it stopped."""

    status: SceneStatus
    prose: str
    message: str = ""
    dropped: int = 0
    rewritten: int = 0
    skipped: int = 0


class SceneHooks(Protocol):
    """What the scene task hears while the graph runs. The command uses none."""

    async def on_step(
        self,
        name: str,
        status: str,
        *,
        dropped: int | None = None,
        skipped: bool | int | None = None,
        rewritten: int | None = None,
    ) -> None:
        """A node started or finished.

        ``skipped`` is a bool on a rewrite and a count on apply.
        """
        ...

    async def on_commit(self, commit_id: str, record_ids: list[str]) -> None:
        """A prose commit landed."""
        ...


@dataclass(frozen=True)
class _Ready:
    revision: int
    prose: str
    brief: str
    material: str


async def run_scene(
    bindings: ModelBindings,
    story_store: StoryStore,
    *,
    user_id: str,
    story_id: str,
    unit_id: str,
    run_id: UUID,
    turn_id: str,
    replace: bool = False,
    workflow_run_id: str = "",
    control: TurnControl | None = None,
    hooks: SceneHooks | None = None,
    key_user_id: str | None = None,
    draft_config_id: str | None = None,
) -> SceneResult:
    """Run the scene graph on one unit.

    A unit with children, or prose that this run was not told to replace, is
    refused before any model is resolved. ``turn_id`` is the scene turn id
    stored on each prose commit as ``thread_id``. ``run_id`` is passed to
    every node so the call list groups them. ``key_user_id`` is whose saved
    key and model selection the nodes use, when that is not the story's owner.
    """
    stored = await story_store.load(user_id, story_id)
    ready = _ready(stored, unit_id, replace=replace)
    if isinstance(ready, SceneResult):
        return ready
    if control is None:
        control = TurnControl(None, user_id)

    key_user = key_user_id or user_id
    owner_id = user_id if key_user != user_id else ""
    outline_binding = await bindings.resolve(key_user, OUTLINE_NODE)
    if draft_config_id:
        draft_binding = await bindings.resolve_config(
            key_user, DRAFT_NODE, draft_config_id
        )
    else:
        draft_binding = await bindings.resolve(key_user, DRAFT_NODE)
    critique_binding = await bindings.resolve(key_user, CRITIQUE_NODE)
    rewrite_binding = await bindings.resolve(key_user, REWRITE_NODE)
    config: RunnableConfig = {"run_id": run_id}
    source = CommitSource(
        source="workflow",
        thread_id=turn_id,
        run_id=str(run_id),
    )

    if await _stopped(control):
        return _cancelled(ready.prose)

    await _step(hooks, "outline", "started")
    outline, outline_error = await _structured(
        outline_binding,
        OUTLINE_PROMPT,
        SceneOutline,
        _outline_message(ready.material),
        story_id=story_id,
        workflow_run_id=workflow_run_id,
        config=config,
        control=control,
        owner_id=owner_id,
    )
    if outline is None:
        if await _stopped(control):
            return _cancelled(ready.prose)
        return _failed(outline_error or OUTLINE_FAILED, ready.prose)
    await _step(hooks, "outline", "finished")
    if await _stopped(control):
        return _cancelled(ready.prose)

    await _step(hooks, "draft", "started")
    draft, draft_error = await _draft_text(
        draft_binding,
        _draft_message(ready.material, outline.outline),
        story_id=story_id,
        workflow_run_id=workflow_run_id,
        config=config,
        control=control,
        owner_id=owner_id,
    )
    if draft_error is not None or draft is None:
        if await _stopped(control):
            return _cancelled(ready.prose)
        return _failed(draft_error or EMPTY_REPLY, ready.prose)

    revision, commit_error, commit_id = await _commit_prose(
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=unit_id,
        revision=ready.revision,
        prose=draft,
        source=source,
    )
    if commit_error is not None:
        return _failed(commit_error, ready.prose)
    await _landed(hooks, commit_id, unit_id)
    await _step(hooks, "draft", "finished")
    if await _stopped(control):
        return _cancelled(draft)

    await _step(hooks, "critique", "started")
    critique, critique_error = await _structured(
        critique_binding,
        CRITIQUE_PROMPT,
        SceneCritique,
        _critique_message(ready.material, outline.outline, draft),
        story_id=story_id,
        workflow_run_id=workflow_run_id,
        config=config,
        control=control,
        owner_id=owner_id,
    )
    if critique is None:
        if await _stopped(control):
            return _cancelled(draft)
        return _failed(critique_error or CRITIQUE_FAILED, draft)
    kept = critique.annotations[:_KEPT_ANNOTATIONS]
    dropped = len(critique.annotations) - len(kept)
    await _step(hooks, "critique", "finished", dropped=dropped)
    if not kept or await _stopped(control):
        if await _stopped(control):
            return _cancelled(draft, dropped=dropped)
        return SceneResult(status="finished", prose=draft, dropped=dropped)

    replacements = await _rewrites(
        rewrite_binding,
        brief=ready.brief,
        outline=critique.outline,
        draft=draft,
        annotations=kept,
        story_id=story_id,
        workflow_run_id=workflow_run_id,
        config=config,
        control=control,
        hooks=hooks,
        owner_id=owner_id,
    )
    planned: list[str | None] = []
    prose = draft
    spans: list[tuple[int, int]] = []
    for annotation, replacement in zip(kept, replacements, strict=True):
        if replacement is None:
            planned.append(None)
            continue
        prose, spans, applied = _apply_one(prose, annotation.quote, replacement, spans)
        planned.append(prose if applied else None)
    for prose_after in planned:
        await _step(hooks, "rewrite", "finished", skipped=prose_after is None)
    await _step(hooks, "apply", "started")
    committed = draft
    current = revision
    rewritten = 0
    skipped = 0
    for prose_after in planned:
        if prose_after is None:
            skipped += 1
            continue
        current, commit_error, commit_id = await _commit_prose(
            story_store,
            user_id=user_id,
            story_id=story_id,
            unit_id=unit_id,
            revision=current,
            prose=prose_after,
            source=source,
        )
        if commit_error is not None:
            return SceneResult(
                status="error",
                prose=committed,
                message=commit_error,
                dropped=dropped,
                rewritten=rewritten,
                skipped=skipped,
            )
        await _landed(hooks, commit_id, unit_id)
        committed = prose_after
        rewritten += 1
    await _step(hooks, "apply", "finished", rewritten=rewritten, skipped=skipped)
    if await _stopped(control):
        return _cancelled(
            committed, dropped=dropped, rewritten=rewritten, skipped=skipped
        )
    return SceneResult(
        status="finished",
        prose=committed,
        dropped=dropped,
        rewritten=rewritten,
        skipped=skipped,
    )


def _ready(stored: StoredStory, unit_id: str, *, replace: bool) -> _Ready | SceneResult:
    row = next(
        (
            record
            for record in stored.records
            if record.record_id == unit_id and record.kind == "unit"
        ),
        None,
    )
    if row is None:
        return SceneResult(status="missing", prose="", message=UNIT_MISSING)
    document = document_from_stored(stored)
    unit = next(item for item in document.units if item.id == unit_id)
    if unit.child_ids:
        return SceneResult(status="not_a_leaf", prose=unit.prose, message=NOT_A_LEAF)
    if unit.prose and not replace:
        return SceneResult(
            status="would_replace", prose=unit.prose, message=WOULD_REPLACE
        )
    return _Ready(
        revision=row.revision,
        prose=unit.prose,
        brief=unit.brief,
        material=gather_material(document, unit),
    )


def _outline_message(material: str) -> str:
    return f"{material}\n\nWrite the outline for this scene."


def _draft_message(material: str, outline: str) -> str:
    return (
        f"{material}\n\n"
        "Outline:\n"
        f"{outline}\n\n"
        "Write the scene. The reply is only the prose."
    )


def _critique_message(material: str, outline: str, draft: str) -> str:
    return f"{material}\n\nOutline:\n{outline}\n\nDraft:\n{draft}"


def _rewrite_message(
    *,
    brief: str,
    outline: str,
    draft: str,
    annotations: list[SceneAnnotation],
    index: int,
) -> str:
    listed = "\n\n".join(
        f"{number}. quote: {item.quote}\ninstruction: {item.instruction}"
        for number, item in enumerate(annotations, start=1)
    )
    yours = annotations[index]
    return (
        f"Brief:\n{brief}\n\n"
        f"Outline:\n{outline}\n\n"
        f"Draft:\n{draft}\n\n"
        f"Annotations:\n{listed}\n\n"
        "Your annotation:\n"
        f"quote: {yours.quote}\n"
        f"instruction: {yours.instruction}"
    )


async def _structured[SchemaT: BaseModel](
    binding: ModelBinding,
    prompt: str,
    schema: type[SchemaT],
    message: str,
    *,
    story_id: str,
    workflow_run_id: str,
    config: RunnableConfig,
    control: TurnControl,
    owner_id: str = "",
) -> tuple[SchemaT | None, str | None]:
    agent = binding.build_agent(
        base_prompt=prompt,
        response_format=schema,
        stop_check=StopCheckMiddleware(control),
    )
    try:
        state = await agent.ainvoke(
            {"messages": [HumanMessage(content=message)]},
            context=binding.context(
                story_id=story_id,
                workflow=SCENE_WORKFLOW,
                workflow_run_id=workflow_run_id,
                owner_id=owner_id,
            ),
            config=config,
        )
    except Exception as exc:  # noqa: BLE001 - a node that raises does not commit
        return None, f"{type(exc).__name__}: {exc}"
    parsed = _read_structured(state, schema)
    if parsed is None:
        return None, None
    return parsed, None


async def _draft_text(
    binding: ModelBinding,
    message: str,
    *,
    story_id: str,
    workflow_run_id: str,
    config: RunnableConfig,
    control: TurnControl,
    owner_id: str = "",
) -> tuple[str | None, str | None]:
    """The finished reply, or an error. A partial reply is not returned."""
    agent = binding.build_agent(
        base_prompt=DRAFT_PROMPT,
        stop_check=StopCheckMiddleware(control),
    )
    chunks: list[str] = []
    whole: str | None = None
    finish: str | None = None
    try:
        async for item in agent.astream(
            {"messages": [HumanMessage(content=message)]},
            context=binding.context(
                story_id=story_id,
                workflow=SCENE_WORKFLOW,
                workflow_run_id=workflow_run_id,
                owner_id=owner_id,
            ),
            config=config,
            stream_mode="messages",
        ):
            incoming = item[0] if isinstance(item, tuple) else item
            if not isinstance(incoming, AIMessage):
                continue
            if isinstance(incoming, AIMessageChunk):
                piece = _message_text(incoming)
                if piece:
                    chunks.append(piece)
            else:
                whole = _message_text(incoming)
            reason = _finish_reason(incoming)
            if reason:
                finish = reason
    except Exception as exc:  # noqa: BLE001 - a dropped stream is not a partial save
        return None, f"The reply did not finish. {type(exc).__name__}: {exc}"
    if finish is not None and finish.lower() == "length":
        return None, CUT_OFF
    text = "".join(chunks) if chunks else (whole or "")
    if text.strip() == "":
        return None, EMPTY_REPLY
    if contains_tool_tag(text):
        return None, TOOL_TAG
    return text, None


async def _rewrites(
    binding: ModelBinding,
    *,
    brief: str,
    outline: str,
    draft: str,
    annotations: list[SceneAnnotation],
    story_id: str,
    workflow_run_id: str,
    config: RunnableConfig,
    control: TurnControl,
    hooks: SceneHooks | None = None,
    owner_id: str = "",
) -> list[str | None]:
    agent = binding.build_agent(
        base_prompt=REWRITE_PROMPT,
        response_format=SceneRewrite,
        stop_check=StopCheckMiddleware(control),
    )

    async def one(index: int) -> str | None:
        if await _stopped(control):
            return None
        await _step(hooks, "rewrite", "started")
        message = _rewrite_message(
            brief=brief,
            outline=outline,
            draft=draft,
            annotations=annotations,
            index=index,
        )
        try:
            state = await agent.ainvoke(
                {"messages": [HumanMessage(content=message)]},
                context=binding.context(
                    story_id=story_id,
                    workflow=SCENE_WORKFLOW,
                    workflow_run_id=workflow_run_id,
                    owner_id=owner_id,
                ),
                config=config,
            )
        except Exception:  # noqa: BLE001 - one rewrite that raises is skipped
            return None
        parsed = _read_structured(state, SceneRewrite)
        if parsed is None:
            return None
        return parsed.replacement

    return list(
        await asyncio.gather(*(one(index) for index in range(len(annotations))))
    )


async def _commit_prose(
    story_store: StoryStore,
    *,
    user_id: str,
    story_id: str,
    unit_id: str,
    revision: int,
    prose: str,
    source: CommitSource,
) -> tuple[int, str | None, str | None]:
    """The new revision, an error, and the commit id when one was written.

    A conflict is not retried. The revision the run read is the guard.
    """
    outcome = await commit(
        story_store,
        user_id,
        story_id,
        [
            UpdateUnit(
                id=unit_id,
                revision=revision,
                fields=NarrativeUnitPatch(prose=prose),
            )
        ],
        source,
    )
    if isinstance(outcome, Conflict):
        return revision, UNIT_CHANGED, None
    if isinstance(outcome, Refusal):
        return revision, outcome.message, None
    if not isinstance(outcome, Committed):
        return revision, UNIT_CHANGED, None
    return outcome.revisions.get(unit_id, revision), None, outcome.commit_id


def _apply_one(
    prose: str,
    quote: str,
    replacement: str,
    spans: list[tuple[int, int]],
) -> tuple[str, list[tuple[int, int]], bool]:
    """Replace ``quote`` when it occurs once and overlaps nothing applied."""
    if quote == "" or prose.count(quote) != 1:
        return prose, spans, False
    start = prose.find(quote)
    end = start + len(quote)
    if any(start < span_end and end > span_start for span_start, span_end in spans):
        return prose, spans, False
    updated = prose[:start] + replacement + prose[end:]
    delta = len(replacement) - (end - start)
    shifted = [
        (span_start + delta, span_end + delta)
        if span_start >= end
        else (span_start, span_end)
        for span_start, span_end in spans
    ]
    shifted.append((start, start + len(replacement)))
    return updated, shifted, True


def _read_structured[SchemaT: BaseModel](
    state: object, schema: type[SchemaT]
) -> SchemaT | None:
    if not isinstance(state, dict):
        return None
    raw = state.get("structured_response")
    if isinstance(raw, schema):
        return raw
    if isinstance(raw, dict):
        try:
            return schema.model_validate(raw)
        except ValidationError:
            return None
    return None


def _message_text(message: AIMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict):
            text = block.get("text")
            if isinstance(text, str):
                parts.append(text)
    return "".join(parts)


def _finish_reason(message: AIMessage) -> str | None:
    meta = message.response_metadata
    if not isinstance(meta, dict):
        return None
    reason = meta.get("finish_reason")
    if isinstance(reason, str) and reason:
        return reason
    return None


async def _stopped(control: TurnControl) -> bool:
    if await control.stopped():
        control.note("stop")
        return True
    return control.ended_by == "stop"


async def _step(
    hooks: SceneHooks | None,
    name: str,
    status: str,
    *,
    dropped: int | None = None,
    skipped: bool | int | None = None,
    rewritten: int | None = None,
) -> None:
    if hooks is None:
        return
    await hooks.on_step(
        name,
        status,
        dropped=dropped,
        skipped=skipped,
        rewritten=rewritten,
    )


async def _landed(
    hooks: SceneHooks | None, commit_id: str | None, unit_id: str
) -> None:
    if hooks is None or not commit_id:
        return
    await hooks.on_commit(commit_id, [unit_id])


def _cancelled(
    prose: str, *, dropped: int = 0, rewritten: int = 0, skipped: int = 0
) -> SceneResult:
    return SceneResult(
        status="cancelled",
        prose=prose,
        message=STOPPED,
        dropped=dropped,
        rewritten=rewritten,
        skipped=skipped,
    )


def _failed(message: str, prose: str) -> SceneResult:
    return SceneResult(status="error", prose=prose, message=message)
