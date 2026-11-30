"""Build the arc-planning chat and the config for one turn of it.

The base prompt is the node's system prompt. A config prefix is applied by
the binding's middleware, not here. ``workflow_run_id`` stays empty because
this agent is the run.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from agentic_writing_system.agents.arc_chat.prompt import ARC_CHAT_PROMPT
from agentic_writing_system.agents.binding import ModelBinding
from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.agents.story_tools import story_tools
from agentic_writing_system.stores.story_store import StoryStore

# The registry node, the logging workflow, and the invoke's recursion limit.
# One super-step is the model call and one is the tool batch, about forty rounds.
NODE_ID = "chat"
WORKFLOW = "chat"
RECURSION_LIMIT = 80


def build_chat_agent(
    binding: ModelBinding,
    story_store: StoryStore,
    checkpointer: BaseCheckpointSaver[str],
) -> CompiledStateGraph[Any, AgentContext, Any, Any]:
    """The chat agent for this binding, with the story tools and a thread."""
    return binding.build_agent(
        base_prompt=ARC_CHAT_PROMPT,
        tools=story_tools(story_store),
        checkpointer=checkpointer,
    )


def turn_config(
    *,
    thread_id: str,
    run_id: UUID,
    recursion_limit: int = RECURSION_LIMIT,
) -> RunnableConfig:
    """The invoke config for one turn.

    ``thread_id`` is the conversation. ``run_id`` is the id the caller minted
    for this invoke. ``recursion_limit`` is 80 unless a test passes a smaller
    one so a turn that never stops calling tools can end quickly.
    """
    return {
        "configurable": {"thread_id": thread_id},
        "run_id": run_id,
        "recursion_limit": recursion_limit,
    }


def turn_context(binding: ModelBinding, *, story_id: str) -> AgentContext:
    """Attribution for one chat turn. The workflow run id stays empty."""
    return binding.context(story_id=story_id, workflow=WORKFLOW)
