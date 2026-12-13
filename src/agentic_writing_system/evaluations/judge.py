"""The bible-construction judge. One structured call, three scores, no aggregate.

Arc and prose rubrics stay specified in the evaluations doc and are not run.
The node is ``judge``. A launch may name several configs. Each writes its
own score rows.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from langchain_core.messages import HumanMessage
from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.agents.binding import ModelBinding
from agentic_writing_system.evaluations.models import Score
from agentic_writing_system.story_bible.records import StoryDocument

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
