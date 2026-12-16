"""One scene fixture is one scene run on its only leaf.

The runner creates no conversation. The scene graph's commits use a scene
turn, and the run's thread id stays empty. A stop on that turn is the
graph's cancel. The turn row is finished here, the same way a scene the
writer starts is finished.
"""

from __future__ import annotations

from uuid import uuid4

from agentic_writing_system.agents.binding import ModelBindings
from agentic_writing_system.agents.scene.run import SceneResult, run_scene
from agentic_writing_system.agents.stop import TurnControl
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.story_store import StoryStore
from agentic_writing_system.stores.turn_store import TurnStore
from agentic_writing_system.stores.users import EVAL_USER_ID
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.turns.buffer import TurnBuffer, TurnBuffers
from agentic_writing_system.turns.scene_task import SceneTask


class _NoKey:
    """A secrets store with nothing in it, for a caller that has no key store."""

    async def set(self, user_id: str, key: str) -> None:
        del user_id, key

    async def get(self, user_id: str) -> str | None:
        del user_id
        return None

    async def delete(self, user_id: str) -> None:
        del user_id


async def run_fixture_scene(
    bindings: ModelBindings,
    story_store: StoryStore,
    *,
    user_id: str,
    story_id: str,
    workflow_run_id: str,
    turns: TurnStore | None = None,
    instance_id: str = "",
    draft_config_id: str | None = None,
    secrets: SecretsStore | None = None,
    use_defaults: bool = False,
    outline_config_id: str | None = None,
    critique_config_id: str | None = None,
    rewrite_config_id: str | None = None,
) -> SceneResult:
    """Write the fixture leaf. ``user_id`` is the launching user, for the key.

    The story belongs to the evaluation user. A named config overrides that
    node. ``use_defaults`` is the evaluation path: an unnamed node uses the
    registry role. The scene command does not set it.
    """
    stored = await story_store.load(EVAL_USER_ID, story_id)
    document = document_from_stored(stored)
    leaves = [unit for unit in document.units if not unit.child_ids]
    if len(leaves) != 1:
        return SceneResult(
            status="error",
            prose="",
            message="A scene fixture has exactly one leaf.",
        )
    leaf = leaves[0]
    run_id = uuid4()
    if turns is None:
        return await run_scene(
            bindings,
            story_store,
            user_id=EVAL_USER_ID,
            story_id=story_id,
            unit_id=leaf.id,
            run_id=run_id,
            turn_id=str(uuid4()),
            replace=False,
            workflow_run_id=workflow_run_id,
            key_user_id=user_id,
            draft_config_id=draft_config_id,
            use_defaults=use_defaults,
            outline_config_id=outline_config_id,
            critique_config_id=critique_config_id,
            rewrite_config_id=rewrite_config_id,
        )
    turn = await turns.start_scene_turn(
        user_id=EVAL_USER_ID,
        story_id=story_id,
        unit_id=leaf.id,
        run_id=str(run_id),
        workflow_run_id=workflow_run_id,
        instance_id=instance_id,
        live_instance_ids={instance_id},
    )
    control = TurnControl(turns, EVAL_USER_ID)
    control.turn_id = turn.turn_id
    buffers = TurnBuffers(30.0)
    buffer = TurnBuffer()
    buffers.add(turn.turn_id, buffer)
    task = SceneTask(
        bindings=bindings,
        story_store=story_store,
        user_id=EVAL_USER_ID,
        story_id=story_id,
        unit_id=leaf.id,
        run_id=run_id,
        turn_id=turn.turn_id,
        replace=False,
        control=control,
        turns=turns,
        buffer=buffer,
        buffers=buffers,
        secrets=secrets if secrets is not None else _NoKey(),
        workflow_run_id=workflow_run_id,
        key_user_id=user_id,
        draft_config_id=draft_config_id,
        use_defaults=use_defaults,
        outline_config_id=outline_config_id,
        critique_config_id=critique_config_id,
        rewrite_config_id=rewrite_config_id,
    )
    await task.run()
    finished = await turns.get_turn(EVAL_USER_ID, turn.turn_id)
    if finished is None:
        return SceneResult(
            status="error", prose="", message="The scene turn disappeared."
        )
    if finished.status == "success":
        written = document_from_stored(await story_store.load(EVAL_USER_ID, story_id))
        prose = next((unit.prose for unit in written.units if unit.id == leaf.id), "")
        return SceneResult(status="finished", prose=prose)
    if finished.status == "cancelled":
        return SceneResult(status="cancelled", prose="")
    return SceneResult(
        status="error",
        prose="",
        message=finished.error or "The scene run failed.",
    )
