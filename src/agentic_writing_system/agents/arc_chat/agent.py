"""Build the arc-planning chat and the config for one turn of it.

The base prompt is the node's system prompt. A config prefix is applied by
the binding's middleware, not here. A chat turn leaves ``workflow_run_id``
empty, because this agent is the run. ``turn_context`` takes the id when the
caller has one.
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
from agentic_writing_system.agents.stop import StopCheckMiddleware, TurnControl
from agentic_writing_system.agents.story_tools import story_tools
from agentic_writing_system.stores.story_store import StoryStore

# The registry node and the logging workflow.
NODE_ID = "chat"
WORKFLOW = "chat"

# A round is before_model, the model call, after_model, and the tool batch:
# four super-steps, measured with the fake model. Forty rounds, plus one more
# round so the closing model call's after_model still has a step left and can
# end the run. Forty times four lets the fortieth tool batch start and then raises.
CHAT_ROUNDS = 40
SUPERSTEPS_PER_ROUND = 4
RECURSION_LIMIT = CHAT_ROUNDS * SUPERSTEPS_PER_ROUND + SUPERSTEPS_PER_ROUND


def build_chat_agent(
    binding: ModelBinding,
    story_store: StoryStore,
    checkpointer: BaseCheckpointSaver[str],
    control: TurnControl | None = None,
) -> CompiledStateGraph[Any, AgentContext, Any, Any]:
    """The chat agent for this binding, with the story tools and a thread.

    The stop check is always on this graph. `control` is the turn's. With
    none, the hook has no row to read and only the recursion close applies.
    """
    if control is None:
        control = TurnControl(None, "")
    return binding.build_agent(
        base_prompt=ARC_CHAT_PROMPT,
        tools=story_tools(story_store),
        checkpointer=checkpointer,
        stop_check=StopCheckMiddleware(control),
    )


def turn_config(
    *,
    thread_id: str,
    run_id: UUID,
    recursion_limit: int = RECURSION_LIMIT,
) -> RunnableConfig:
    """The invoke config for one turn.

    ``thread_id`` is the conversation. ``run_id`` is the id the caller minted
    for this invoke. ``recursion_limit`` is ``RECURSION_LIMIT`` unless a test
    passes a smaller one so a turn that never stops calling tools can end quickly.
    """
    return {
        "configurable": {"thread_id": thread_id},
        "run_id": run_id,
        "recursion_limit": recursion_limit,
    }


def turn_context(
    binding: ModelBinding,
    *,
    story_id: str,
    workflow_run_id: str = "",
    owner_id: str = "",
) -> AgentContext:
    """Attribution for one chat turn.

    ``workflow_run_id`` is empty when the chat is the run. A caller that has
    one, such as an evaluation run, passes it so the turn's calls group with
    the run's other turns. ``owner_id`` is the story's owner when the tools
    write a story the logging user does not own.
    """
    return binding.context(
        story_id=story_id,
        workflow=WORKFLOW,
        workflow_run_id=workflow_run_id,
        owner_id=owner_id,
    )
