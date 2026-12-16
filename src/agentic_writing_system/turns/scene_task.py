"""Run one scene turn: the graph, its step and commit events, and the row.

The task does not stream the draft. The draft's reply is the unit's prose.
A stop is the same row a chat turn reads. Cancellation leaves the row running.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Literal, cast
from uuid import UUID

from agentic_writing_system.agents.binding import ModelBindings
from agentic_writing_system.agents.call_logging import exception_text
from agentic_writing_system.agents.scene.run import SceneHooks, SceneResult, run_scene
from agentic_writing_system.agents.stop import TurnControl
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.story_store import StoryStore
from agentic_writing_system.stores.turn_store import TurnStore
from agentic_writing_system.turns.buffer import TurnBuffer, TurnBuffers
from agentic_writing_system.turns.events import (
    CancelledData,
    CommitData,
    DoneData,
    ErrorData,
    StartedData,
    StepData,
)

logger = logging.getLogger(__name__)

_REDACTED = "[redacted]"


@dataclass
class SceneTask(SceneHooks):
    """One scene run's task. It commits through the graph and reports that."""

    bindings: ModelBindings
    story_store: StoryStore
    user_id: str
    story_id: str
    unit_id: str
    run_id: UUID
    turn_id: str
    replace: bool
    control: TurnControl
    turns: TurnStore
    buffer: TurnBuffer
    buffers: TurnBuffers
    secrets: SecretsStore
    workflow_run_id: str = ""
    key_user_id: str = ""
    draft_config_id: str | None = None
    use_defaults: bool = False
    outline_config_id: str | None = None
    critique_config_id: str | None = None
    rewrite_config_id: str | None = None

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
        await self.buffer.append(
            "step",
            StepData(
                name=_step_name(name),
                status="started" if status == "started" else "finished",
                unit_id=unit_id,
                dropped=dropped,
                skipped=skipped,
                rewritten=rewritten,
            ),
        )

    async def on_commit(self, commit_id: str, record_ids: list[str]) -> None:
        await self.buffer.append(
            "commit",
            CommitData(commit_id=commit_id, record_ids=record_ids, tool_call_id=None),
        )

    async def run(self) -> None:
        """Run the graph and finish the row. Cancellation is re-raised."""
        await self.buffer.append("started", StartedData(turn_id=self.turn_id))
        try:
            result = await run_scene(
                self.bindings,
                self.story_store,
                user_id=self.user_id,
                story_id=self.story_id,
                unit_id=self.unit_id,
                run_id=self.run_id,
                turn_id=self.turn_id,
                replace=self.replace,
                workflow_run_id=self.workflow_run_id,
                control=self.control,
                hooks=self,
                key_user_id=self.key_user_id,
                draft_config_id=self.draft_config_id,
                use_defaults=self.use_defaults,
                outline_config_id=self.outline_config_id,
                critique_config_id=self.critique_config_id,
                rewrite_config_id=self.rewrite_config_id,
            )
        except asyncio.CancelledError:
            try:
                await asyncio.shield(self.buffer.close())
            except Exception:
                logger.exception(
                    "scene turn %s could not close its buffer", self.turn_id
                )
            raise
        except Exception as exc:
            await self._fail(await self._public_error(exc))
            return
        await self._finish(result)

    async def _finish(self, result: SceneResult) -> None:
        if result.status == "finished":
            await self.turns.finish_turn(self.user_id, self.turn_id, status="success")
            await self.buffer.append("done", DoneData())
        elif result.status == "cancelled":
            await self.turns.finish_turn(
                self.user_id,
                self.turn_id,
                status="cancelled",
                ended_by="stop",
            )
            await self.buffer.append("cancelled", CancelledData(ended_by="stop"))
        else:
            await self._fail(result.message or "The scene run failed.")
            return
        self.buffers.schedule_drop(self.turn_id)

    async def _fail(self, message: str) -> None:
        await self.turns.finish_turn(
            self.user_id, self.turn_id, status="error", error=message
        )
        await self.buffer.append("error", ErrorData(message=message))
        self.buffers.schedule_drop(self.turn_id)

    async def _public_error(self, exc: Exception) -> str:
        text = exception_text(exc)
        try:
            key = await self.secrets.get(self.key_user_id or self.user_id)
        except Exception:
            key = None
        if key:
            text = text.replace(key, _REDACTED)
        return text


def _step_name(
    name: str,
) -> Literal["outline", "draft", "critique", "rewrite", "apply"]:
    if name in {"outline", "draft", "critique", "rewrite", "apply"}:
        return cast("Literal['outline', 'draft', 'critique', 'rewrite', 'apply']", name)
    return "apply"
