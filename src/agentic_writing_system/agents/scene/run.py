"""The scene-writing graph: outline, draft, critique, rewrite, apply.

Each model node is an agent from the shared builder. The draft's reply is the
prose, and a rewrite's reply is the prose that replaces one marked passage.
Either is committed only when the model finishes it. A quote that does not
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
from agentic_writing_system.agents.scene.gather import gather_material, gather_scene
from agentic_writing_system.agents.scene.prompts import (
    CRITIQUE_PROMPT,
    DRAFT_PROMPT,
    OUTLINE_PROMPT,
    REWRITE_PROMPT,
    SCENE_PASS_PROMPT,
)
from agentic_writing_system.agents.scene.schemas import (
    SceneAnnotation,
    SceneCritique,
    SceneOutline,
    ScenePassAnnotation,
    ScenePassCritique,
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
from agentic_writing_system.story_bible.records import (
    NarrativeUnit,
    NarrativeUnitPatch,
    StoryDocument,
)
from agentic_writing_system.story_bible.rules import Refusal
from agentic_writing_system.story_bible.writes import UpdateUnit

OUTLINE_NODE = "scene_outline"
DRAFT_NODE = "scene_draft"
CRITIQUE_NODE = "scene_critique"
REWRITE_NODE = "scene_rewrite"
SCENE_WORKFLOW = "scene"

NOT_A_LEAF = "Prose is written on a scene or a section."
WOULD_REPLACE = "This run would replace the prose already on this unit."
WOULD_EDIT = "This run would edit a section that already has prose."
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
    "would_edit",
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
        unit_id: str = "",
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


async def _node_binding(
    bindings: ModelBindings,
    user_id: str,
    node_id: str,
    config_id: str | None,
    *,
    use_defaults: bool,
) -> ModelBinding:
    """A named config, the registry default, or the saved selection."""
    if config_id:
        return await bindings.resolve_config(user_id, node_id, config_id)
    if use_defaults:
        return await bindings.resolve_default(user_id, node_id)
    return await bindings.resolve(user_id, node_id)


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
    use_defaults: bool = False,
    outline_config_id: str | None = None,
    critique_config_id: str | None = None,
    rewrite_config_id: str | None = None,
) -> SceneResult:
    """Run the scene graph on one unit.

    An ordinary unit with children, or prose this run was not told it may
    change, is refused before any model is resolved. A scene with sections
    fills each empty section and then critiques the stretch. ``turn_id`` is
    the scene turn id stored on each prose commit as ``thread_id``. ``run_id``
    is passed to every node so the call list groups them. ``key_user_id`` is
    whose saved key and model selection the nodes use, when that is not the
    story's owner. ``use_defaults`` resolves an unnamed node from the registry
    role. The scene command and an interactive scene leave it unset, so those
    keep the saved selections.
    """
    stored = await story_store.load(user_id, story_id)
    document = document_from_stored(stored)
    unit = _find_unit(document, unit_id)
    if unit is None:
        return SceneResult(status="missing", prose="", message=UNIT_MISSING)
    refused = refuse_start(unit, document, replace=replace)
    if refused is not None:
        return refused
    if control is None:
        control = TurnControl(None, user_id)

    key_user = key_user_id or user_id
    owner_id = user_id if key_user != user_id else ""
    outline_binding = await _node_binding(
        bindings,
        key_user,
        OUTLINE_NODE,
        outline_config_id,
        use_defaults=use_defaults,
    )
    draft_binding = await _node_binding(
        bindings,
        key_user,
        DRAFT_NODE,
        draft_config_id,
        use_defaults=use_defaults,
    )
    critique_binding = await _node_binding(
        bindings,
        key_user,
        CRITIQUE_NODE,
        critique_config_id,
        use_defaults=use_defaults,
    )
    rewrite_binding = await _node_binding(
        bindings,
        key_user,
        REWRITE_NODE,
        rewrite_config_id,
        use_defaults=use_defaults,
    )
    config: RunnableConfig = {"run_id": run_id}
    source = CommitSource(
        source="workflow",
        thread_id=turn_id,
        run_id=str(run_id),
    )
    if _is_sectioned(unit, document):
        return await _write_sections(
            bindings,
            story_store,
            scene_id=unit_id,
            user_id=user_id,
            story_id=story_id,
            run_id=run_id,
            turn_id=turn_id,
            workflow_run_id=workflow_run_id,
            key_user_id=key_user_id,
            draft_config_id=draft_config_id,
            use_defaults=use_defaults,
            outline_config_id=outline_config_id,
            critique_config_id=critique_config_id,
            rewrite_config_id=rewrite_config_id,
            critique_binding=critique_binding,
            rewrite_binding=rewrite_binding,
            config=config,
            control=control,
            hooks=hooks,
            owner_id=owner_id,
            source=source,
        )
    ready = _Ready(
        revision=_revision(stored, unit_id),
        prose=unit.prose,
        brief=unit.brief,
        material=gather_material(document, unit),
    )
    kind = "section" if unit.type == "section" else "scene"

    if await _stopped(control):
        return _cancelled(ready.prose)

    await _step(hooks, "outline", "started", unit_id=unit_id)
    outline, outline_error = await _structured(
        outline_binding,
        OUTLINE_PROMPT,
        SceneOutline,
        _outline_message(ready.material, kind=kind),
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
    await _step(hooks, "outline", "finished", unit_id=unit_id)
    if await _stopped(control):
        return _cancelled(ready.prose)

    await _step(hooks, "draft", "started", unit_id=unit_id)
    draft, draft_error = await _draft_text(
        draft_binding,
        _draft_message(ready.material, outline.outline, kind=kind),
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
    await _step(hooks, "draft", "finished", unit_id=unit_id)
    if await _stopped(control):
        return _cancelled(draft)

    await _step(hooks, "critique", "started", unit_id=unit_id)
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
    await _step(hooks, "critique", "finished", unit_id=unit_id, dropped=dropped)
    if not kept or await _stopped(control):
        if await _stopped(control):
            return _cancelled(draft, dropped=dropped)
        return SceneResult(status="finished", prose=draft, dropped=dropped)

    replacements = await _rewrites(
        rewrite_binding,
        brief=ready.brief,
        outline=critique.outline,
        draft=_mark_spans(draft, _span_marks(kept)),
        annotations=kept,
        story_id=story_id,
        workflow_run_id=workflow_run_id,
        config=config,
        control=control,
        hooks=hooks,
        owner_id=owner_id,
        unit_id=unit_id,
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
        await _step(
            hooks, "rewrite", "finished", unit_id=unit_id, skipped=prose_after is None
        )
    await _step(hooks, "apply", "started", unit_id=unit_id)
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
    await _step(
        hooks,
        "apply",
        "finished",
        unit_id=unit_id,
        rewritten=rewritten,
        skipped=skipped,
    )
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


def refuse_start(
    unit: NarrativeUnit, document: StoryDocument, *, replace: bool
) -> SceneResult | None:
    """Why this run must not start, or none when it may.

    The prose endpoint uses the same check as the graph.
    """
    if unit.child_ids and not _is_sectioned(unit, document):
        return SceneResult(status="not_a_leaf", prose=unit.prose, message=NOT_A_LEAF)
    if _is_sectioned(unit, document):
        by_id = {item.id: item for item in document.units}
        sections = [by_id[child_id] for child_id in unit.child_ids if child_id in by_id]
        if any(section.prose for section in sections) and not replace:
            return SceneResult(
                status="would_edit", prose=unit.prose, message=WOULD_EDIT
            )
        return None
    if unit.prose and not replace:
        return SceneResult(
            status="would_replace", prose=unit.prose, message=WOULD_REPLACE
        )
    return None


def _is_sectioned(unit: NarrativeUnit, document: StoryDocument) -> bool:
    if unit.type != "scene" or not unit.child_ids:
        return False
    by_id = {item.id: item for item in document.units}
    return all(
        (child := by_id.get(child_id)) is not None and child.type == "section"
        for child_id in unit.child_ids
    )


def _find_unit(document: StoryDocument, unit_id: str) -> NarrativeUnit | None:
    return next((item for item in document.units if item.id == unit_id), None)


def _revision(stored: StoredStory, unit_id: str) -> int:
    row = next(
        record
        for record in stored.records
        if record.record_id == unit_id and record.kind == "unit"
    )
    return row.revision


def _outline_message(material: str, *, kind: str) -> str:
    label = "section" if kind == "section" else "scene"
    return f"{material}\n\nWrite the outline for this {label}."


def _draft_message(material: str, outline: str, *, kind: str) -> str:
    if kind == "section":
        closing = (
            "Write this section. The reply is only this section's prose. "
            "Fit the prose of the sections that are already written. "
            "Do not rewrite those sections."
        )
    else:
        closing = "Write the scene. The reply is only the prose."
    return f"{material}\n\nOutline:\n{outline}\n\n{closing}"


async def _write_sections(
    bindings: ModelBindings,
    story_store: StoryStore,
    *,
    scene_id: str,
    user_id: str,
    story_id: str,
    run_id: UUID,
    turn_id: str,
    workflow_run_id: str,
    key_user_id: str | None,
    draft_config_id: str | None,
    use_defaults: bool,
    outline_config_id: str | None,
    critique_config_id: str | None,
    rewrite_config_id: str | None,
    critique_binding: ModelBinding,
    rewrite_binding: ModelBinding,
    config: RunnableConfig,
    control: TurnControl,
    hooks: SceneHooks | None,
    owner_id: str,
    source: CommitSource,
) -> SceneResult:
    """Fill empty sections in order, then critique the stretch as one scene."""
    stored = await story_store.load(user_id, story_id)
    scene = _find_unit(document_from_stored(stored), scene_id)
    if scene is None:
        return SceneResult(status="missing", prose="", message=UNIT_MISSING)
    for child_id in list(scene.child_ids):
        if await _stopped(control):
            return _cancelled("")
        stored = await story_store.load(user_id, story_id)
        section = _find_unit(document_from_stored(stored), child_id)
        if section is None or section.prose:
            continue
        result = await run_scene(
            bindings,
            story_store,
            user_id=user_id,
            story_id=story_id,
            unit_id=section.id,
            run_id=run_id,
            turn_id=turn_id,
            replace=False,
            workflow_run_id=workflow_run_id,
            control=control,
            hooks=hooks,
            key_user_id=key_user_id,
            draft_config_id=draft_config_id,
            use_defaults=use_defaults,
            outline_config_id=outline_config_id,
            critique_config_id=critique_config_id,
            rewrite_config_id=rewrite_config_id,
        )
        if result.status != "finished":
            return result
    if await _stopped(control):
        return _cancelled("")
    return await _critique_scene(
        story_store,
        scene_id=scene_id,
        user_id=user_id,
        story_id=story_id,
        critique_binding=critique_binding,
        rewrite_binding=rewrite_binding,
        workflow_run_id=workflow_run_id,
        config=config,
        control=control,
        hooks=hooks,
        owner_id=owner_id,
        source=source,
    )


async def _critique_scene(
    story_store: StoryStore,
    *,
    scene_id: str,
    user_id: str,
    story_id: str,
    critique_binding: ModelBinding,
    rewrite_binding: ModelBinding,
    workflow_run_id: str,
    config: RunnableConfig,
    control: TurnControl,
    hooks: SceneHooks | None,
    owner_id: str,
    source: CommitSource,
) -> SceneResult:
    """One critique of the joined scene. It may edit any section."""
    stored = await story_store.load(user_id, story_id)
    document = document_from_stored(stored)
    scene = _find_unit(document, scene_id)
    if scene is None:
        return SceneResult(status="missing", prose="", message=UNIT_MISSING)
    material = gather_scene(document, scene)
    await _step(hooks, "critique", "started", unit_id=scene_id)
    critique, critique_error = await _structured(
        critique_binding,
        SCENE_PASS_PROMPT,
        ScenePassCritique,
        f"{material}\n\nRead these sections as one scene.",
        story_id=story_id,
        workflow_run_id=workflow_run_id,
        config=config,
        control=control,
        owner_id=owner_id,
    )
    if critique is None:
        if await _stopped(control):
            return _cancelled("")
        return _failed(critique_error or CRITIQUE_FAILED, "")
    kept = critique.annotations[:_KEPT_ANNOTATIONS]
    dropped = len(critique.annotations) - len(kept)
    await _step(hooks, "critique", "finished", unit_id=scene_id, dropped=dropped)
    if not kept or await _stopped(control):
        if await _stopped(control):
            return _cancelled("", dropped=dropped)
        return SceneResult(status="finished", prose="", dropped=dropped)

    by_id = {item.id: item for item in document.units}
    drafts = {
        section_id: by_id[section_id].prose
        for section_id in scene.child_ids
        if section_id in by_id
    }
    revisions = {section_id: _revision(stored, section_id) for section_id in drafts}
    context = _scene_context(scene, by_id)
    replacements = await _rewrites(
        rewrite_binding,
        brief=context,
        outline=critique.outline,
        draft=_marked_sections(scene, by_id, kept),
        annotations=[
            SceneAnnotation(
                quote=item.quote,
                commentary=item.commentary,
                instruction=item.instruction,
            )
            for item in kept
        ],
        story_id=story_id,
        workflow_run_id=workflow_run_id,
        config=config,
        control=control,
        hooks=hooks,
        owner_id=owner_id,
        unit_ids=[item.unit_id for item in kept],
    )
    current = dict(drafts)
    spans: dict[str, list[tuple[int, int]]] = {section_id: [] for section_id in drafts}
    planned: list[tuple[str, str | None]] = []
    for annotation, replacement in zip(kept, replacements, strict=True):
        prose = current.get(annotation.unit_id)
        if replacement is None or prose is None:
            planned.append((annotation.unit_id, None))
            continue
        updated, section_spans, applied = _apply_one(
            prose, annotation.quote, replacement, spans[annotation.unit_id]
        )
        if not applied:
            planned.append((annotation.unit_id, None))
            continue
        current[annotation.unit_id] = updated
        spans[annotation.unit_id] = section_spans
        planned.append((annotation.unit_id, updated))
    for section_id, prose_after in planned:
        await _step(
            hooks,
            "rewrite",
            "finished",
            unit_id=section_id,
            skipped=prose_after is None,
        )
    await _step(hooks, "apply", "started", unit_id=scene_id)
    rewritten = 0
    skipped = 0
    for section_id, prose_after in planned:
        if prose_after is None:
            skipped += 1
            continue
        revision, commit_error, commit_id = await _commit_prose(
            story_store,
            user_id=user_id,
            story_id=story_id,
            unit_id=section_id,
            revision=revisions[section_id],
            prose=prose_after,
            source=source,
        )
        if commit_error is not None:
            return SceneResult(
                status="error",
                prose="",
                message=commit_error,
                dropped=dropped,
                rewritten=rewritten,
                skipped=skipped,
            )
        revisions[section_id] = revision
        await _landed(hooks, commit_id, section_id)
        rewritten += 1
    await _step(
        hooks,
        "apply",
        "finished",
        unit_id=scene_id,
        rewritten=rewritten,
        skipped=skipped,
    )
    if await _stopped(control):
        return _cancelled("", dropped=dropped, rewritten=rewritten, skipped=skipped)
    return SceneResult(
        status="finished",
        prose="",
        dropped=dropped,
        rewritten=rewritten,
        skipped=skipped,
    )


def _scene_context(scene: NarrativeUnit, by_id: dict[str, NarrativeUnit]) -> str:
    lines = [f"Scene brief:\n{scene.brief}"]
    for child_id in scene.child_ids:
        child = by_id.get(child_id)
        if child is None:
            continue
        lines.append(f"Section {child.id} brief:\n{child.brief}")
    return "\n\n".join(lines)


def _marked_sections(
    scene: NarrativeUnit,
    by_id: dict[str, NarrativeUnit],
    annotations: list[ScenePassAnnotation],
) -> str:
    """Each section's prose, with that section's annotations marked in place."""
    parts: list[str] = []
    for child_id in scene.child_ids:
        child = by_id.get(child_id)
        if child is None:
            continue
        marks = [
            (str(index), item.quote, item.commentary)
            for index, item in enumerate(annotations, start=1)
            if item.unit_id == child.id
        ]
        parts.append(f"Section {child.id}\n{_mark_spans(child.prose, marks)}")
    return "\n\n".join(parts)


def _span_marks(annotations: list[SceneAnnotation]) -> list[tuple[str, str, str]]:
    return [
        (str(index), item.quote, item.commentary)
        for index, item in enumerate(annotations, start=1)
    ]


def _mark_spans(prose: str, marks: list[tuple[str, str, str]]) -> str:
    """Wrap each quote that occurs once and does not overlap an earlier wrap.

    ``marks`` is ``(id, quote, commentary)`` in critique order. The commentary
    follows the passage it describes. A quote that is empty, repeated, or
    overlapping is left unmarked.
    """
    placed: list[tuple[int, int, str, str]] = []
    for mark_id, quote, commentary in marks:
        if quote == "" or prose.count(quote) != 1:
            continue
        start = prose.find(quote)
        end = start + len(quote)
        if any(
            start < span_end and end > span_start
            for span_start, span_end, _, _ in placed
        ):
            continue
        placed.append((start, end, mark_id, commentary))
    updated = prose
    for start, end, mark_id, commentary in sorted(placed, reverse=True):
        wrapped = (
            f'<passage id="{mark_id}">{prose[start:end]}</passage>\n'
            f'<commentary id="{mark_id}">{_xml_text(commentary)}</commentary>'
        )
        updated = updated[:start] + wrapped + updated[end:]
    return updated


def _xml_text(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _critique_message(material: str, outline: str, draft: str) -> str:
    return f"{material}\n\nOutline:\n{outline}\n\nDraft:\n{draft}"


def _rewrite_message(
    *,
    brief: str,
    outline: str,
    draft: str,
    mark_id: str,
    quote: str,
    instruction: str,
) -> str:
    if f'<passage id="{mark_id}">' in draft:
        task = (
            f'Replace id="{mark_id}". The reply is only the prose that replaces '
            f'the passage in <passage id="{mark_id}">.'
        )
    else:
        task = (
            f'Replace id="{mark_id}". That passage is not marked in the draft. '
            "The reply is only the prose that replaces this quote:\n"
            f"{quote}"
        )
    return (
        f"Brief:\n{brief}\n\n"
        f"Outline:\n{outline}\n\n"
        f"Draft:\n{draft}\n\n"
        f"{task}\n\n"
        f"Instruction:\n{instruction}"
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
    """The finished draft, or an error. A partial reply is not returned."""
    return await _finished_reply(
        binding,
        DRAFT_PROMPT,
        message,
        story_id=story_id,
        workflow_run_id=workflow_run_id,
        config=config,
        control=control,
        owner_id=owner_id,
    )


async def _finished_reply(
    binding: ModelBinding,
    prompt: str,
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
        base_prompt=prompt,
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
    unit_id: str = "",
    unit_ids: list[str] | None = None,
) -> list[str | None]:
    async def one(index: int) -> str | None:
        if await _stopped(control):
            return None
        writing = unit_id
        if unit_ids is not None and index < len(unit_ids):
            writing = unit_ids[index]
        await _step(hooks, "rewrite", "started", unit_id=writing)
        item = annotations[index]
        text, error = await _finished_reply(
            binding,
            REWRITE_PROMPT,
            _rewrite_message(
                brief=brief,
                outline=outline,
                draft=draft,
                mark_id=str(index + 1),
                quote=item.quote,
                instruction=item.instruction,
            ),
            story_id=story_id,
            workflow_run_id=workflow_run_id,
            config=config,
            control=control,
            owner_id=owner_id,
        )
        if error is not None or text is None:
            return None
        return text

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
    unit_id: str = "",
    dropped: int | None = None,
    skipped: bool | int | None = None,
    rewritten: int | None = None,
) -> None:
    if hooks is None:
        return
    await hooks.on_step(
        name,
        status,
        unit_id=unit_id,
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
