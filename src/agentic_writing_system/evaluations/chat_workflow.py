"""The chat workflow adapter. It runs the same turn the chat endpoint runs.

The runner does not build the prompt. This adapter does, through
``build_chat_agent`` and ``TurnRun``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver

from agentic_writing_system.agents.arc_chat.agent import build_chat_agent
from agentic_writing_system.agents.binding import ModelBindings
from agentic_writing_system.agents.stop import TurnControl
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.story_store import StoryStore
from agentic_writing_system.stores.turn_store import Turn, TurnStore
from agentic_writing_system.stores.users import EVAL_USER_ID
from agentic_writing_system.turns.buffer import TurnBuffer, TurnBuffers
from agentic_writing_system.turns.note import writer_message
from agentic_writing_system.turns.run import TurnRun


class ChatWorkflow:
    """One fixture message is one chat turn, with the run's workflow id set."""

    def __init__(
        self,
        *,
        story_store: StoryStore,
        turns: TurnStore,
        bindings: ModelBindings,
        checkpointer: BaseCheckpointSaver[str],
        secrets: SecretsStore,
        buffers: TurnBuffers,
        instance_id: str,
        user_id: str,
        node_id: str = "chat",
        workflow: str = "chat",
        build_agent: Callable[..., Any] = build_chat_agent,
    ) -> None:
        self._story_store = story_store
        self._turns = turns
        self._bindings = bindings
        self._checkpointer = checkpointer
        self._secrets = secrets
        self._buffers = buffers
        self._instance_id = instance_id
        self._user_id = user_id
        self._node_id = node_id
        self._workflow = workflow
        self._build_agent = build_agent

    async def send(
        self,
        *,
        story_id: str,
        conversation_id: str,
        text: str,
        workflow_run_id: str,
        config_id: str | None,
    ) -> Turn:
        """Send one user message and return the finished turn row.

        The turn row belongs to the evaluation user, who owns the story. The
        binding stays the launching user's, so the key, the config, and the
        call log stay with that user. The tools write as the story's owner.
        """
        if config_id:
            binding = await self._bindings.resolve_config(
                self._user_id, self._node_id, config_id
            )
        else:
            binding = await self._bindings.resolve(self._user_id, self._node_id)
        control = TurnControl(self._turns, EVAL_USER_ID)
        agent = self._build_agent(
            binding, self._story_store, self._checkpointer, control
        )
        run_id = uuid4()
        turn = await self._turns.start_turn(
            user_id=EVAL_USER_ID,
            conversation_id=conversation_id,
            story_id=story_id,
            run_id=str(run_id),
            workflow_run_id=workflow_run_id,
            instance_id=self._instance_id,
            live_instance_ids={self._instance_id},
            workflow=self._workflow,
        )
        control.turn_id = turn.turn_id
        buffer = TurnBuffer()
        self._buffers.add(turn.turn_id, buffer)
        run = TurnRun(
            agent=agent,
            binding=binding,
            story_id=story_id,
            conversation_id=conversation_id,
            message=writer_message(text),
            run_id=run_id,
            control=control,
            turns=self._turns,
            user_id=EVAL_USER_ID,
            turn_id=turn.turn_id,
            buffer=buffer,
            buffers=self._buffers,
            secrets=self._secrets,
            workflow_run_id=workflow_run_id,
            owner_id=EVAL_USER_ID,
            key_user_id=self._user_id,
            workflow=self._workflow,
        )
        await run.run()
        finished = await self._turns.get_turn(EVAL_USER_ID, turn.turn_id)
        if finished is None:
            msg = f"turn {turn.turn_id} disappeared"
            raise RuntimeError(msg)
        return finished
