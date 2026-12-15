"""Build the narrative planner and the context for one turn of it.

The base prompt is the node's system prompt. A config prefix is applied by
the binding's middleware, not here. A narrative turn leaves ``workflow_run_id``
empty, because this agent is the run. ``turn_context`` takes the id when the
caller has one. The recursion limit is the arc chat's: the command and the
screen run the same agent, and the limit is the same.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from agentic_writing_system.agents.arc_chat.agent import RECURSION_LIMIT, turn_config
from agentic_writing_system.agents.binding import ModelBinding
from agentic_writing_system.agents.context import AgentContext
from agentic_writing_system.agents.narrative.prompt import NARRATIVE_PROMPT
from agentic_writing_system.agents.stop import StopCheckMiddleware, TurnControl
from agentic_writing_system.agents.story_tools import narrative_tools
from agentic_writing_system.stores.story_store import StoryStore

# The registry node and the logging workflow.
NODE_ID = "narrative"
WORKFLOW = "narrative"


def build_narrative_agent(
    binding: ModelBinding,
    story_store: StoryStore,
    checkpointer: BaseCheckpointSaver[str],
    control: TurnControl | None = None,
) -> CompiledStateGraph[Any, AgentContext, Any, Any]:
    """The narrative agent for this binding, with the unit tools and a thread.

    The stop check is always on this graph. `control` is the turn's. With
    none, the hook has no row to read and only the recursion close applies.
    """
    if control is None:
        control = TurnControl(None, "")
    return binding.build_agent(
        base_prompt=NARRATIVE_PROMPT,
        tools=narrative_tools(story_store),
        checkpointer=checkpointer,
        stop_check=StopCheckMiddleware(control),
    )


def turn_context(
    binding: ModelBinding,
    *,
    story_id: str,
    workflow_run_id: str = "",
    owner_id: str = "",
) -> AgentContext:
    """Attribution for one narrative turn.

    ``workflow_run_id`` is empty when the planner is the run. A caller that
    has one, such as an evaluation run, passes it so the turn's calls group
    with the run's other turns. ``owner_id`` is the story's owner when the
    tools write a story the logging user does not own.
    """
    return binding.context(
        story_id=story_id,
        workflow=WORKFLOW,
        workflow_run_id=workflow_run_id,
        owner_id=owner_id,
    )


def turn_config_for(
    *,
    thread_id: str,
    run_id: UUID,
    recursion_limit: int = RECURSION_LIMIT,
) -> RunnableConfig:
    """The invoke config for one narrative turn. The limit is the arc chat's."""
    return turn_config(
        thread_id=thread_id, run_id=run_id, recursion_limit=recursion_limit
    )
