"""A chat model that judges a bible or a scene and answers a probe from its prompt.

It is not a provider. It reads the user message the runner built, so a test
can check that the fault is in that message and that the stored score follows it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.language_models.base import LanguageModelInput
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool


class ReadingModel(BaseChatModel):
    """Returns a structured tool call when the probe or the judge is bound."""

    @property
    def _llm_type(self) -> str:
        return "reading"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type[Any] | Callable[..., Any] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, AIMessage]:
        """Bind tools without leaving this instance."""
        bound: dict[str, Any] = {"tools": list(tools), **kwargs}
        if tool_choice is not None:
            bound["tool_choice"] = tool_choice
        return self.bind(**bound)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        del stop, run_manager
        return ChatResult(
            generations=[ChatGeneration(message=self._answer(messages, kwargs))]
        )

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return self._generate(messages, stop, run_manager, **kwargs)

    def _answer(self, messages: list[BaseMessage], kwargs: dict[str, Any]) -> AIMessage:
        names = _tool_names(kwargs.get("tools"))
        text = _text(messages)
        if "ProseReading" in names:
            return _tool("ProseReading", _reading(text))
        if "BibleJudgment" in names:
            return _tool("BibleJudgment", _judgment(text))
        if "ProbeAnswers" in names:
            return _tool("ProbeAnswers", _probe(text))
        return AIMessage(content="done")


def _tool(name: str, args: dict[str, object]) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": name, "type": "tool_call"}],
    )


def _text(messages: list[BaseMessage]) -> str:
    parts: list[str] = []
    for message in messages:
        content = message.content
        if isinstance(content, str):
            parts.append(content)
    return "\n".join(parts)


def _tool_names(tools: object) -> set[str]:
    names: set[str] = set()
    if not isinstance(tools, list):
        return names
    for tool in tools:
        if isinstance(tool, dict):
            name = tool.get("name")
            if isinstance(name, str):
                names.add(name)
            function = tool.get("function")
            if isinstance(function, dict) and isinstance(function.get("name"), str):
                names.add(function["name"])
        else:
            name = getattr(tool, "name", None)
            if isinstance(name, str):
                names.add(name)
    return names


def _judgment(text: str) -> dict[str, object]:
    after = text.split("Story Bible after the run:")[-1]
    missing = "Senna" not in after
    adherence = 2 if missing else 5
    reason = (
        "Senna is not in the bible."
        if missing
        else "Senna, Mara, and Elias are present."
    )
    return {
        "scores": [
            {
                "dimension": "instruction_adherence",
                "value": adherence,
                "reason": reason,
            },
            {
                "dimension": "internal_consistency",
                "value": 4,
                "reason": "No stored fact is contradicted.",
            },
            {
                "dimension": "relevance_and_usefulness",
                "value": 4,
                "reason": "The bible stays on the brief.",
            },
        ]
    }


def _reading(text: str) -> dict[str, object]:
    """Coherence finds one slip. Effectiveness and fidelity find the debt said aloud.

    Fidelity finds it only when its message carries Ruth's property.
    """
    prose = text.split("Prose:")[-1]
    issues: list[dict[str, str]] = []
    if "The dimension is coherence:" in text:
        issues.append(
            {"quote": "", "problem": "The bread is cut twice.", "severity": "minor"}
        )
    if "The dimension is scene_effectiveness:" in text and "rent" in prose:
        issues.append(
            {
                "quote": "the rent",
                "problem": "Ruth mentions the money, which the records rule out.",
                "severity": "critical",
            }
        )
    if (
        "The dimension is bible_fidelity:" in text
        and "Property: Ruth will not mention the money" in text
        and "rent" in prose
    ):
        issues.append(
            {
                "quote": "the rent",
                "problem": "Ruth raises the rent, which a property of Ruth rules out.",
                "severity": "critical",
            }
        )
    return {"issues": issues}


def _probe(text: str) -> dict[str, object]:
    extract = text.split("Questions:")[0]
    places = [
        line.removeprefix("Entity: ").split(" — ")[0]
        for line in extract.splitlines()
        if line.startswith("Entity: ")
    ]
    named = ", ".join(places) if places else "the extract"
    place_line = next(
        (line for line in extract.splitlines() if line.startswith("Entity: ")),
        "the extract",
    )
    characters = "character" in extract.lower()
    has_place = any(
        word in extract.lower()
        for word in ("harbor", "mill", "ridge", "market", "place")
    )
    return {
        "answers": [
            {
                "name": "three_characters",
                "present": characters,
                "reason": f"The extract lists {named}.",
            },
            {
                "name": "one_place",
                "present": has_place,
                "reason": place_line,
            },
            {
                "name": "character_relationship",
                "present": characters and "Assertion" in extract,
                "reason": f"The extract lists {named}.",
            },
        ]
    }
