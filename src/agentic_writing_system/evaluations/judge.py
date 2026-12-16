"""The judge. One structured call, three scores, no aggregate.

The node is ``judge``. A fixture that names ``bible`` is judged as
construction. A fixture that names ``prose`` is judged as a scene. A launch
may name several configs. Each writes its own score rows.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from langchain_core.messages import HumanMessage
from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.agents.binding import ModelBinding
from agentic_writing_system.evaluations.models import Score
from agentic_writing_system.story_bible.records import NarrativeUnit, StoryDocument

JUDGE_WORKFLOW = "judge"
BIBLE_RUBRIC_ID = "bible"
BIBLE_RUBRIC_VERSION = "1"

BibleDimension = Literal[
    "instruction_adherence",
    "internal_consistency",
    "relevance_and_usefulness",
]

_FORBID = ConfigDict(extra="forbid")

_DIMENSIONS: tuple[BibleDimension, ...] = (
    "instruction_adherence",
    "internal_consistency",
    "relevance_and_usefulness",
)

BIBLE_JUDGE_PROMPT = """\
You score a Story Bible that an agent wrote, as structured narrative data. \
You are not scoring literary merit, prose, or whether the arcs are good.

Score these three dimensions independently, from 1 to 5. A strong impression \
on one does not raise the others.

- instruction_adherence: Are the requested entities, properties, \
relationships, events, and details present in the form the brief asked for?
- internal_consistency: Does the result avoid unintended contradictions with \
itself and with facts already stored?
- relevance_and_usefulness: Is the information useful for the task the brief \
set, without inventions the brief did not ask for?

The scale: 1 fundamentally unsuccessful. 2 significant problems. 3 adequate, \
and noticeably weak. 4 good, with minor weaknesses. 5 the criterion is met \
very well.

Score the artifact as it was written, not a revision you wish it were. Score \
it against the purpose and scope the brief asked for. Do not reward length \
or extra detail. An unspecified fact is not a defect unless the brief \
required it. Two beliefs that disagree are not an inconsistency when the \
story may hold both.

For each dimension return the integer score and a short reason that names a \
concrete feature of the artifact. You are not told which model wrote it.
"""


class DimensionScore(BaseModel):
    """One dimension. The reason is the score's note."""

    model_config = _FORBID

    dimension: BibleDimension
    value: int = Field(ge=1, le=5)
    reason: str


class BibleJudgment(BaseModel):
    """The three bible dimensions, each on its own."""

    model_config = _FORBID

    scores: list[DimensionScore]


def judge_user_message(
    messages: list[str], before: StoryDocument, after: StoryDocument
) -> str:
    """The brief, the bible before the run, and the bible after it."""
    brief = "\n\n".join(
        f"Message {index}:\n{text}" for index, text in enumerate(messages, start=1)
    )
    return (
        "Brief:\n"
        f"{brief}\n\n"
        "Story Bible before the run:\n"
        f"{before.model_dump_json()}\n\n"
        "Story Bible after the run:\n"
        f"{after.model_dump_json()}"
    )


async def judge_bible(
    binding: ModelBinding,
    *,
    messages: list[str],
    before: StoryDocument,
    after: StoryDocument,
    story_id: str,
    workflow_run_id: str,
) -> Any:
    """Invoke the judge. The caller reads the call ids from the log."""
    agent = binding.build_agent(
        base_prompt=BIBLE_JUDGE_PROMPT,
        response_format=BibleJudgment,
    )
    return await agent.ainvoke(
        {
            "messages": [
                HumanMessage(content=judge_user_message(messages, before, after))
            ]
        },
        context=binding.context(
            story_id=story_id,
            workflow=JUDGE_WORKFLOW,
            workflow_run_id=workflow_run_id,
        ),
        config={"run_id": uuid4()},
    )


def bible_scores(
    state: object,
    *,
    judge_model: str,
    call_ids: list[str],
) -> list[Score]:
    """One score row per dimension the reply included."""
    judgment = _judgment(state)
    if judgment is None:
        return []
    rows: list[Score] = []
    seen: set[str] = set()
    for item in judgment.scores:
        if item.dimension in seen:
            continue
        seen.add(item.dimension)
        rows.append(
            Score(
                score_id=str(uuid4()),
                target="bible",
                dimension=item.dimension,
                rubric_id=BIBLE_RUBRIC_ID,
                rubric_version=BIBLE_RUBRIC_VERSION,
                value=item.value,
                source="judge",
                note=item.reason,
                judge_call_ids=list(call_ids),
                judge_model=judge_model,
            )
        )
    return rows


PROSE_RUBRIC_ID = "prose"
PROSE_RUBRIC_VERSION = "2"

ProseDimension = Literal["coherence", "prose_quality", "scene_effectiveness"]

PROSE_JUDGE_PROMPT = """\
You score one scene's prose. You are not scoring literary merit, and a \
small difference is not a conclusion.

Score these three dimensions independently, from 1 to 5. A strong impression \
on one does not raise the others, and a low score on one does not lower the \
others.

- coherence: Are the events, dialogue, actions, and transitions \
understandable and consistent with each other?
- prose_quality: Is the prose clear, fluent, and in the tone and style the \
brief asked for?
- scene_effectiveness: Does the scene do the narrative job the brief set, \
such as a conflict, a revelation, or an atmosphere?

The scene is not required to have a conventional beginning, middle, and end. \
The question is whether it does the job it was given.

The scale: 1 fundamentally unsuccessful. 2 significant problems. 3 adequate, \
and noticeably weak. 4 good, with minor weaknesses. 5 the criterion is met \
very well.

What those numbers mean for a scene:
- coherence 4: one slip a reader can pass over, such as a hand that is still \
holding an object while both palms are also described as gripping something \
else.
- coherence 3: a repeated or contradictory beat that changes what happened.
- coherence 2: the central event is impossible, or the scene rewrites its own \
timeline so that a contradiction disappears.
- prose_quality 4: the page is fluent and in the asked-for style, with a \
local awkwardness.
- prose_quality 3: a sentence is unintelligible, or a passage is repeated, \
and that sentence or passage is the scene's turn.
- scene_effectiveness 5: the job is done, and no required beat is missing, \
doubled, or reached by a cheat.
- scene_effectiveness 4: the job is done, with a minor miss.
- scene_effectiveness 3: a required beat is muddled, duplicated, or reached \
by a cheat.

A 5 names no weakness on that dimension. If the reason describes a problem, \
the score on that dimension is 4 or below. If the reason describes something \
that changes what happened, or that breaks the scene's job, the score on \
that dimension is 3 or below.

Score the artifact as it was written, not a revision you wish it were. Score \
it against the genre, style, purpose, and scope the brief asked for. Do not \
reward length, complexity, or extra detail. Accept ambiguity, partial \
specification, an unconventional shape, and tension the brief or the records \
left unresolved. A sentence that contradicts the previous sentence is a \
coherence failure. It is not unresolved tension.

For each dimension return the integer score and a short reason that names a \
concrete feature of the artifact. You are not told which model wrote it.
"""


class ProseDimensionScore(BaseModel):
    """One prose dimension. The reason is the score's note."""

    model_config = _FORBID

    dimension: ProseDimension
    value: int = Field(ge=1, le=5)
    reason: str


class ProseJudgment(BaseModel):
    """The three prose dimensions, each on its own."""

    model_config = _FORBID

    scores: list[ProseDimensionScore]


def prose_user_message(before: StoryDocument, after: StoryDocument) -> str:
    """The brief, what the scene depicts, and the prose that was written.

    A scene with sections is judged from those sections in reading order. Any
    other story is judged from its one leaf.
    """
    sectioned = _sectioned_scene(before)
    if sectioned is not None:
        return _sectioned_prose_message(before, after, sectioned)
    leaves = [unit for unit in before.units if not unit.child_ids]
    if len(leaves) != 1:
        msg = "a prose judgment needs exactly one leaf"
        raise ValueError(msg)
    leaf = leaves[0]
    written = next((unit.prose for unit in after.units if unit.id == leaf.id), "")
    labels = _record_text(before)
    depicted = "\n\n".join(
        labels[subject_id] for subject_id in leaf.subject_ids if subject_id in labels
    )
    return (
        "Brief:\n"
        f"{leaf.brief}\n\n"
        "Writing style:\n"
        f"{before.writing_style}\n\n"
        "Records the scene depicts:\n"
        f"{depicted or 'None'}\n\n"
        "Prose:\n"
        f"{written}"
    )


def _sectioned_scene(document: StoryDocument) -> NarrativeUnit | None:
    sectioned = [
        unit for unit in document.units if unit.type == "scene" and unit.child_ids
    ]
    leaves = [unit for unit in document.units if not unit.child_ids]
    if len(sectioned) != 1:
        return None
    children = set(sectioned[0].child_ids)
    if children and {unit.id for unit in leaves} <= children:
        return sectioned[0]
    return None


def _sectioned_prose_message(
    before: StoryDocument, after: StoryDocument, scene: NarrativeUnit
) -> str:
    by_id = {unit.id: unit for unit in before.units}
    written = {unit.id: unit.prose for unit in after.units}
    labels = _record_text(before)
    subject_ids: list[str] = list(scene.subject_ids)
    briefs = [f"Scene brief:\n{scene.brief}"]
    prose: list[str] = []
    for child_id in scene.child_ids:
        child = by_id.get(child_id)
        if child is None:
            continue
        briefs.append(f"Section brief:\n{child.brief}")
        prose.append(written.get(child_id, ""))
        for subject_id in child.subject_ids:
            if subject_id not in subject_ids:
                subject_ids.append(subject_id)
    depicted = "\n\n".join(
        labels[subject_id] for subject_id in subject_ids if subject_id in labels
    )
    brief_text = "\n\n".join(briefs)
    prose_text = "\n\n".join(prose)
    return (
        f"{brief_text}\n\n"
        "Writing style:\n"
        f"{before.writing_style}\n\n"
        "Records the scene depicts:\n"
        f"{depicted or 'None'}\n\n"
        "Prose:\n"
        f"{prose_text}"
    )


def _record_text(document: StoryDocument) -> dict[str, str]:
    labels: dict[str, str] = {}
    for entity in document.entities:
        labels[entity.id] = f"Entity {entity.name}\n{entity.notes}".strip()
    for event in document.events:
        labels[event.id] = f"Event {event.title}\n{event.description}".strip()
    for arc in document.arcs:
        labels[arc.id] = f"Arc {arc.title}\n{arc.description}".strip()
    return labels


async def judge_prose(
    binding: ModelBinding,
    *,
    before: StoryDocument,
    after: StoryDocument,
    story_id: str,
    workflow_run_id: str,
) -> Any:
    """Invoke the prose judge. The caller reads the call ids from the log."""
    agent = binding.build_agent(
        base_prompt=PROSE_JUDGE_PROMPT,
        response_format=ProseJudgment,
    )
    return await agent.ainvoke(
        {"messages": [HumanMessage(content=prose_user_message(before, after))]},
        context=binding.context(
            story_id=story_id,
            workflow=JUDGE_WORKFLOW,
            workflow_run_id=workflow_run_id,
        ),
        config={"run_id": uuid4()},
    )


def prose_scores(
    state: object,
    *,
    judge_model: str,
    call_ids: list[str],
) -> list[Score]:
    """One score row per prose dimension the reply included."""
    judgment = _prose_judgment(state)
    if judgment is None:
        return []
    rows: list[Score] = []
    seen: set[str] = set()
    for item in judgment.scores:
        if item.dimension in seen:
            continue
        seen.add(item.dimension)
        rows.append(
            Score(
                score_id=str(uuid4()),
                target="prose",
                dimension=item.dimension,
                rubric_id=PROSE_RUBRIC_ID,
                rubric_version=PROSE_RUBRIC_VERSION,
                value=item.value,
                source="judge",
                note=item.reason,
                judge_call_ids=list(call_ids),
                judge_model=judge_model,
            )
        )
    return rows


def _prose_judgment(state: object) -> ProseJudgment | None:
    if not isinstance(state, dict):
        return None
    raw = state.get("structured_response")
    if isinstance(raw, ProseJudgment):
        return raw
    try:
        return ProseJudgment.model_validate(raw)
    except ValueError:
        return None


def _judgment(state: object) -> BibleJudgment | None:
    if not isinstance(state, dict):
        return None
    raw = state.get("structured_response")
    if isinstance(raw, BibleJudgment):
        return raw
    try:
        return BibleJudgment.model_validate(raw)
    except ValueError:
        return None
