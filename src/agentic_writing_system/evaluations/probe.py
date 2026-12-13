"""A presence probe: one structured call on an extract, pass or fail per question.

The node is ``probe``. Its default role is ``structure``. The call does not
see the writer's model or the workflow version.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from langchain_core.messages import HumanMessage
from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.agents.binding import ModelBinding
from agentic_writing_system.evaluations.models import ProbeQuestion, ProbeResult

PROBE_WORKFLOW = "probe"

_FORBID = ConfigDict(extra="forbid")


class ProbeAnswer(BaseModel):
    """One question, answered only from the extract."""

    model_config = _FORBID

    name: str
    present: bool
    reason: str = Field(description="Names a line of the extract.")


class ProbeAnswers(BaseModel):
    """The probe's whole reply."""

    model_config = _FORBID

    answers: list[ProbeAnswer]


PROBE_PROMPT = """\
You answer presence questions about a Story Bible extract. You see only the \
extract. Anything the extract does not show is absent. Do not infer a fact \
from a name alone when the extract does not say what the thing is.

Answer each question on its own. present is true only when the extract shows \
the fact. reason names the line or lines you used, or says the extract does \
not show it. Do not score quality. Do not suggest a revision.
"""


def probe_user_message(extract: str, questions: list[ProbeQuestion]) -> str:
    """The user message: the extract, then the questions."""
    listed = "\n".join(
        f"- {question.name}: {question.question}" for question in questions
    )
    return (
        "Extract:\n"
        f"{extract}\n\n"
        "Questions:\n"
        f"{listed}\n\n"
        "Return one answer for every question name."
    )


async def ask_probe(
    binding: ModelBinding,
    *,
    extract: str,
    questions: list[ProbeQuestion],
    story_id: str,
    workflow_run_id: str,
) -> Any:
    """Invoke the probe. The caller reads the call ids from the log."""
    agent = binding.build_agent(
        base_prompt=PROBE_PROMPT,
        response_format=ProbeAnswers,
    )
    return await agent.ainvoke(
        {"messages": [HumanMessage(content=probe_user_message(extract, questions))]},
        context=binding.context(
            story_id=story_id,
            workflow=PROBE_WORKFLOW,
            workflow_run_id=workflow_run_id,
        ),
        config={"run_id": uuid4()},
    )


def probe_results(
    questions: list[ProbeQuestion],
    state: object,
    *,
    config_id: str,
    model: str,
    call_ids: list[str],
    error: str = "",
) -> list[ProbeResult]:
    """Pass or fail for each question. A failed call fails every question."""
    answers = _answers(state) if error == "" else {}
    results: list[ProbeResult] = []
    for question in questions:
        answer = answers.get(question.name)
        if error:
            status = "fail"
            detail = error
        elif answer is None:
            status = "fail"
            detail = "The probe did not answer this question."
        else:
            status = "pass" if answer.present else "fail"
            detail = answer.reason
        results.append(
            ProbeResult(
                probe_id=str(uuid4()),
                name=question.name,
                after_message=question.after_message,
                status=status,
                detail=detail,
                config_id=config_id,
                model=model,
                call_ids=list(call_ids),
            )
        )
    return results


def _answers(state: object) -> dict[str, ProbeAnswer]:
    if not isinstance(state, dict):
        return {}
    raw = state.get("structured_response")
    if isinstance(raw, ProbeAnswers):
        parsed = raw
    else:
        try:
            parsed = ProbeAnswers.model_validate(raw)
        except ValueError:
            return {}
    return {answer.name: answer for answer in parsed.answers}
