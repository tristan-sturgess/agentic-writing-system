"""The judge. A score per dimension, no aggregate.

The node is ``judge``. A fixture that names ``bible`` is judged as
construction, in one structured call. A fixture that names ``prose`` is judged
as a scene: one reading per dimension lists issues, and a rule turns the
issues into the score. The fidelity reading is given the whole Story Bible.
A launch may name several configs. Each writes its own score rows.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from langchain_core.messages import HumanMessage
from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.agents.binding import ModelBinding
from agentic_writing_system.evaluations.models import Score, ScoreIssue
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
PROSE_RUBRIC_VERSION = "6"

ProseDimension = Literal[
    "coherence", "prose_quality", "scene_effectiveness", "bible_fidelity"
]

PROSE_DIMENSIONS: tuple[ProseDimension, ...] = (
    "coherence",
    "prose_quality",
    "scene_effectiveness",
    "bible_fidelity",
)

_PROSE_READING_INTRO = """\
You read one scene's prose for one dimension and list its issues on that \
dimension. You do not give a score. You are not scoring literary merit.

The dimension is {name}: {question}

Read the whole scene before you list anything. Then list every issue on this \
dimension. An issue that belongs to another dimension is not listed here. An \
empty list is the right answer when there is no issue. Do not invent an issue \
to fill the list, and do not leave out a real issue because the scene is good \
overall.

Each issue is:
- quote: a passage copied exactly from the prose. Leave it empty when the \
issue is something missing.
- problem: what is wrong, on this dimension, in one or two sentences.
- severity: critical, major, or minor.

The severities:
- critical: it changes what happened, makes the central event impossible, or \
breaks the job the brief set.
- major: a reader notices it, and the scene is weaker for it, but the job is \
still done.
- minor: a local slip a reader passes over.

What each severity looks like on this dimension:
{examples}

Three rules fix a severity, whatever the dimension:
- If the problem you write says a reader has to stop, pause, reread, or work \
out something, the issue is at least major.
- A minor issue in a passage that carries a beat the brief names is major. \
The same slip elsewhere stays minor.
- A continuity slip on an object or a person the scene's action centres on \
is major. A slip on an incidental prop is minor.

These are not issues: tension the brief or the records left unresolved, a \
fact nobody specified, an unconventional shape, and a choice the brief \
allowed. The scene is not required to have a conventional beginning, middle, \
and end. Judge it against the genre, style, purpose, and scope the brief \
asked for. Do not reward length, complexity, or extra detail, and do not \
count their absence as an issue.

Two issues with the same cause are one issue. Quote the clearest instance and \
say in the problem where else it shows. Judge the scene as it was written, \
not a revision you wish it were. You are not told which model wrote it.
"""

_PROSE_DIMENSION_TEXT: dict[ProseDimension, tuple[str, str]] = {
    "coherence": (
        "Are the events, dialogue, actions, and transitions understandable and "
        "consistent with each other?",
        """\
- critical: the central event is impossible as written; the scene rewrites \
its own timeline so that a contradiction disappears; or a beat is repeated or \
contradicted so that what happened changes, such as a reveal that happens a \
second time as if the first had not.
- major: a repeated or contradictory beat a reader can still reconcile, \
without it changing what happened; an object, a position, or a fact that \
changes without cause, so a reader has to stop and work out what happened; a \
transition that loses who is where.
- minor: one slip a reader can pass over, such as a hand that is still \
holding an object while both palms are also described as gripping something \
else.
A sentence that contradicts the previous sentence is a coherence issue. It is \
not unresolved tension.""",
    ),
    "prose_quality": (
        "Is the prose clear and fluent, and in the style the brief asked for?",
        """\
- critical: a passage the scene turns on is unintelligible, or the whole \
scene is in a person, tense, or register the brief rules out.
- major: a sentence a reader has to read twice to understand; a passage that \
repeats an earlier one; a stretch that leaves a style or tone the brief asked \
for, such as commentary where the brief asked for plain report.
- minor: a local awkwardness, a word that jars, a redundant clause.""",
    ),
    "scene_effectiveness": (
        "Does the scene do the narrative job the brief set, such as a conflict, "
        "a revelation, or an atmosphere?",
        """\
- critical: a beat the brief requires is missing or contradicted; something \
the brief says must not happen happens; a required beat happens twice so that \
the second undoes or contradicts the first; or the scene does a different job \
than the brief set.
- major: a required beat is muddled, repeated without undoing the first, or \
reached by a cheat, such \
as a coincidence, a person acting against what the records say of them so \
the beat can happen, or a summary where the brief asked for the moment; or \
the beat that carries the job is there but lands weakly.
- minor: a small miss that does not change whether the job is done.""",
    ),
    "bible_fidelity": (
        "Does the scene honour the Story Bible: what its records say about the "
        "people, the places, and the past the scene shows, and the story's "
        "premise, tone, themes, and writing style?",
        """\
- critical: the scene contradicts a record so that what happened or who \
someone is changes, such as a character who raises what a record says they \
never mention, knows what a record says they do not know, or is somewhere a \
record rules out.
- major: the scene brings a fact into play and does not honour it, such as a \
reaction a record says a character always has, left out when its cause \
happens; a stored trait or detail of a person or a place the scene centres on \
is contradicted; or a stretch leaves the story's tone or writing style.
- minor: a peripheral detail drifts from its record.
A fact the scene does not bring into play is not an issue: a scene in which \
nobody mentions the sea does not show whether someone who leaves the room at \
talk of the sea would leave it. A detail the scene invents that no record \
contradicts is not an issue. When the brief departs from the records, the \
brief wins: prose that follows the brief where it contradicts a record is not \
an issue, and prose that contradicts the records anywhere else is. Name the \
record in the problem.""",
    ),
}


def prose_reading_prompt(dimension: ProseDimension) -> str:
    """The base prompt for one dimension's reading."""
    question, examples = _PROSE_DIMENSION_TEXT[dimension]
    return _PROSE_READING_INTRO.format(
        name=dimension, question=question, examples=examples
    )


class ProseReading(BaseModel):
    """One dimension's issues. The score is the rule's, not the model's."""

    model_config = _FORBID

    issues: list[ScoreIssue]


_SEVERITY_ORDER: dict[str, int] = {"critical": 0, "major": 1, "minor": 2}


def score_from_issues(issues: list[ScoreIssue]) -> int:
    """The version 3 rule: the worst severity, then the count."""
    critical = sum(1 for issue in issues if issue.severity == "critical")
    major = sum(1 for issue in issues if issue.severity == "major")
    minor = sum(1 for issue in issues if issue.severity == "minor")
    if critical >= 2:
        return 1
    if critical == 1:
        return 2
    if major >= 2:
        return 3
    if major == 1 or minor >= 2:
        return 4
    return 5


def issues_note(issues: list[ScoreIssue]) -> str:
    """The issues written out, worst first."""
    if not issues:
        return "The reading found no issues on this dimension."
    ordered = sorted(issues, key=lambda issue: _SEVERITY_ORDER[issue.severity])
    parts: list[str] = []
    for issue in ordered:
        quoted = f' ("{issue.quote}")' if issue.quote else ""
        parts.append(f"{issue.severity}: {issue.problem}{quoted}")
    return " | ".join(parts)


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
        "Records the scene depicts:\n"
        f"{depicted or 'None'}\n\n"
        "Prose:\n"
        f"{written}"
    )


def fidelity_user_message(before: StoryDocument, after: StoryDocument) -> str:
    """The brief, the whole Story Bible, and the prose that was written.

    The bible is the framing fields and every record other than the Narrative
    Units, so the reading can see what the scene run was not given.
    """
    sectioned = _sectioned_scene(before)
    if sectioned is not None:
        by_id = {unit.id: unit for unit in before.units}
        written = {unit.id: unit.prose for unit in after.units}
        briefs = [f"Scene brief:\n{sectioned.brief}"]
        prose: list[str] = []
        for child_id in sectioned.child_ids:
            child = by_id.get(child_id)
            if child is None:
                continue
            briefs.append(f"Section brief:\n{child.brief}")
            prose.append(written.get(child_id, ""))
        brief_text = "\n\n".join(briefs)
        prose_text = "\n\n".join(prose)
    else:
        leaves = [unit for unit in before.units if not unit.child_ids]
        if len(leaves) != 1:
            msg = "a prose judgment needs exactly one leaf"
            raise ValueError(msg)
        leaf = leaves[0]
        brief_text = f"Brief:\n{leaf.brief}"
        prose_text = next(
            (unit.prose for unit in after.units if unit.id == leaf.id), ""
        )
    return f"{brief_text}\n\nStory Bible:\n{bible_text(before)}\n\nProse:\n{prose_text}"


def bible_text(document: StoryDocument) -> str:
    """The framing and every record but the units, by name rather than by id."""
    names: dict[str, str] = {entity.id: entity.name for entity in document.entities}
    names.update({event.id: event.title for event in document.events})
    names.update({arc.id: arc.title for arc in document.arcs})

    def named(ids: list[str]) -> str:
        return ", ".join(names.get(record_id, record_id) for record_id in ids)

    framing = [
        f"{label}: {value}"
        for label, value in (
            ("Title", document.title),
            ("Description", document.description),
            ("Premise", document.premise),
            ("Tone", document.tone),
            ("Themes", document.themes),
            ("Writing style", document.writing_style),
        )
        if value
    ]
    blocks = ["Framing\n" + ("\n".join(framing) or "None")]
    for entity in document.entities:
        lines = [f"Entity {entity.name}"]
        if entity.notes:
            lines.append(f"Notes: {entity.notes}")
        lines.extend(
            f"Property: {prop.statement}"
            for prop in document.properties
            if prop.entity_id == entity.id
        )
        blocks.append("\n".join(lines))
    for assertion in document.assertions:
        about = named(
            list(assertion.entity_ids)
            + list(assertion.event_ids)
            + list(assertion.arc_ids)
        )
        blocks.append(f"Assertion about {about}\n{assertion.statement}")
    for event in document.events:
        who = named(list(event.entity_ids))
        lines = [f"Event {event.title}"]
        if who:
            lines.append(f"Takes part: {who}")
        if event.description:
            lines.append(event.description)
        blocks.append("\n".join(lines))
    for arc in document.arcs:
        lines = [f"Arc {arc.title}"]
        if arc.event_ids:
            lines.append(f"Events: {named(list(arc.event_ids))}")
        if arc.description:
            lines.append(arc.description)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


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
    dimension: ProseDimension,
    before: StoryDocument,
    after: StoryDocument,
    story_id: str,
    workflow_run_id: str,
) -> Any:
    """Invoke one dimension's reading. The caller reads the call ids from the log."""
    agent = binding.build_agent(
        base_prompt=prose_reading_prompt(dimension),
        response_format=ProseReading,
    )
    content = (
        fidelity_user_message(before, after)
        if dimension == "bible_fidelity"
        else prose_user_message(before, after)
    )
    return await agent.ainvoke(
        {"messages": [HumanMessage(content=content)]},
        context=binding.context(
            story_id=story_id,
            workflow=JUDGE_WORKFLOW,
            workflow_run_id=workflow_run_id,
        ),
        config={"run_id": uuid4()},
    )


def prose_score(
    dimension: ProseDimension,
    state: object,
    *,
    judge_model: str,
    call_ids: list[str],
) -> Score | None:
    """The score row for one dimension, from its reading's issues."""
    reading = _prose_reading(state)
    if reading is None:
        return None
    return Score(
        score_id=str(uuid4()),
        target="prose",
        dimension=dimension,
        rubric_id=PROSE_RUBRIC_ID,
        rubric_version=PROSE_RUBRIC_VERSION,
        value=score_from_issues(reading.issues),
        source="judge",
        note=issues_note(reading.issues),
        judge_call_ids=list(call_ids),
        judge_model=judge_model,
        issues=list(reading.issues),
    )


def _prose_reading(state: object) -> ProseReading | None:
    if not isinstance(state, dict):
        return None
    raw = state.get("structured_response")
    if isinstance(raw, ProseReading):
        return raw
    try:
        return ProseReading.model_validate(raw)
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
