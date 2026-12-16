"""Run one fixture version: the workflow, the checks, the probes, and the judge.

A chat or narrative fixture gets a conversation of that workflow. A scene
fixture gets no conversation: one scene run writes the only leaf. When the
run finishes it deletes that story and no other. It does not add an
instruction of its own. A failed check does not change the run's status and
does not stop a later message.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import uuid4

from agentic_writing_system.agents.arc_chat.prompt import (
    ARC_CHAT_PROMPT,
    WORKFLOW_VERSION,
)
from agentic_writing_system.agents.binding import ModelBinding, ModelBindings
from agentic_writing_system.agents.narrative.prompt import (
    NARRATIVE_PROMPT,
)
from agentic_writing_system.agents.narrative.prompt import (
    WORKFLOW_VERSION as NARRATIVE_VERSION,
)
from agentic_writing_system.agents.scene.prompts import (
    CRITIQUE_PROMPT,
    DRAFT_PROMPT,
    OUTLINE_PROMPT,
    REWRITE_PROMPT,
    SCENE_WORKFLOW_VERSION,
)
from agentic_writing_system.agents.scene.run import (
    CRITIQUE_NODE,
    OUTLINE_NODE,
    REWRITE_NODE,
    SceneResult,
)
from agentic_writing_system.call_log.records import (
    CallLogFilters,
    ModelCallRecord,
    ToolCallRecord,
)
from agentic_writing_system.call_log.store import CallLogStore
from agentic_writing_system.evaluations.checks import (
    no_prose_check,
    prose_only_check,
    structural_checks,
    tool_summary,
)
from agentic_writing_system.evaluations.expectations import evaluate_expectations
from agentic_writing_system.evaluations.extract import bible_extract
from agentic_writing_system.evaluations.judge import (
    PROSE_DIMENSIONS,
    ProseDimension,
    bible_scores,
    judge_bible,
    judge_prose,
    prose_score,
)
from agentic_writing_system.evaluations.models import (
    Check,
    Fixture,
    ProbeQuestion,
    ProbeResult,
    Run,
    RunStatus,
)
from agentic_writing_system.evaluations.probe import ask_probe, probe_results
from agentic_writing_system.evaluations.scene_workflow import run_fixture_scene
from agentic_writing_system.evaluations.usage import writer_usage
from agentic_writing_system.stores.conversation_store import ConversationStore
from agentic_writing_system.stores.secrets_store import SecretsStore
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore
from agentic_writing_system.stores.story_store import (
    CommitRecord,
    CommitSource,
    StoryNotFoundError,
    StoryStore,
)
from agentic_writing_system.stores.turn_store import Turn, TurnStore
from agentic_writing_system.stores.users import EVAL_USER_ID
from agentic_writing_system.story_bible.commit import import_changeset
from agentic_writing_system.story_bible.document import document_from_stored
from agentic_writing_system.story_bible.records import StoryDocument

logger = logging.getLogger(__name__)

SendMessage = Callable[..., Awaitable[Turn]]
SceneRun = Callable[..., Awaitable[SceneResult]]
DiscardThread = Callable[[str], Awaitable[None]]


def text_hash(value: str) -> str:
    """SHA-256 of the UTF-8 bytes, as the run stores a prompt hash."""
    return hashlib.sha256(value.encode()).hexdigest()


def named_config(config_id: str | None) -> str | None:
    """A config id the launch sent. Empty means the launch named nothing."""
    if config_id is None or config_id == "":
        return None
    return config_id


def scene_config_refusal(
    workflow: str,
    *,
    outline_config_id: str | None,
    critique_config_id: str | None,
    rewrite_config_id: str | None,
) -> str | None:
    """Why a chat or narrative launch that names a scene node config is refused."""
    named = [
        label
        for label, value in (
            ("outline_config_id", outline_config_id),
            ("critique_config_id", critique_config_id),
            ("rewrite_config_id", rewrite_config_id),
        )
        if named_config(value)
    ]
    if not named or workflow == "scene":
        return None
    if len(named) == 1:
        return f"{named[0]} applies only to a scene run."
    return f"{', '.join(named)} apply only to a scene run."


class Runner:
    """One workflow adapter, the stores, and the model bindings."""

    def __init__(
        self,
        *,
        store: SqlEvalStore,
        stories: StoryStore,
        conversations: ConversationStore,
        call_log: CallLogStore,
        bindings: ModelBindings,
        send: SendMessage,
        instance_id: str,
        user_id: str,
        send_narrative: SendMessage | None = None,
        turns: TurnStore | None = None,
        secrets: SecretsStore | None = None,
        scene_run: SceneRun | None = None,
        discard_thread: DiscardThread | None = None,
    ) -> None:
        self._store = store
        self._stories = stories
        self._conversations = conversations
        self._call_log = call_log
        self._bindings = bindings
        self._send = send
        self._send_narrative = send_narrative
        self._turns = turns
        self._secrets = secrets
        self._scene_run = scene_run
        self._instance_id = instance_id
        self._user_id = user_id
        self._discard_thread = discard_thread
        self._snapshots: dict[int, StoryDocument] = {}

    async def run(
        self,
        fixture: Fixture,
        *,
        config_id: str | None = None,
        judge_config_ids: list[str] | None = None,
        probe_config_ids: list[str] | None = None,
        comment: str = "",
        base_commit: str = "",
        batch_id: str = "",
        outline_config_id: str | None = None,
        critique_config_id: str | None = None,
        rewrite_config_id: str | None = None,
    ) -> Run:
        """Execute the fixture and return the stored run, scores included.

        The story is removed after the run is stored, including when the run
        ends in error or is cancelled.
        """
        started = await self.begin(
            fixture,
            config_id=config_id,
            judge_config_ids=judge_config_ids,
            probe_config_ids=probe_config_ids,
            comment=comment,
            base_commit=base_commit,
            batch_id=batch_id,
            outline_config_id=outline_config_id,
            critique_config_id=critique_config_id,
            rewrite_config_id=rewrite_config_id,
        )
        try:
            return await self.complete(
                started,
                fixture,
                config_id=config_id,
                judge_config_ids=judge_config_ids,
                probe_config_ids=probe_config_ids,
                outline_config_id=outline_config_id,
                critique_config_id=critique_config_id,
                rewrite_config_id=rewrite_config_id,
            )
        except asyncio.CancelledError:
            await self.abandon(started, status="cancelled", error="")
            raise
        except Exception as exc:
            await self.abandon(started, status="error", error=str(exc))
            raise
        finally:
            await self.discard(started.story_id, started.thread_id)

    async def begin(
        self,
        fixture: Fixture,
        *,
        config_id: str | None = None,
        judge_config_ids: list[str] | None = None,
        probe_config_ids: list[str] | None = None,
        comment: str = "",
        base_commit: str = "",
        batch_id: str = "",
        outline_config_id: str | None = None,
        critique_config_id: str | None = None,
        rewrite_config_id: str | None = None,
    ) -> Run:
        """Create the story and the run row at ``running``. No message is sent.

        The named configs are resolved here so a missing config fails before
        a story exists. An unnamed node uses the registry default. The saved
        selections are not changed.
        """
        if fixture.workflow not in {"chat", "narrative", "scene"}:
            msg = f"No workflow adapter is registered for {fixture.workflow!r}."
            raise ValueError(msg)
        refusal = scene_config_refusal(
            fixture.workflow,
            outline_config_id=outline_config_id,
            critique_config_id=critique_config_id,
            rewrite_config_id=rewrite_config_id,
        )
        if refusal is not None:
            raise ValueError(refusal)
        writer = await self._writer_binding(fixture.workflow, config_id)
        if fixture.workflow == "scene":
            await self._scene_bindings(
                outline_config_id, critique_config_id, rewrite_config_id
            )
        if fixture.probes:
            await self._probe_bindings(probe_config_ids)
        if "bible" in fixture.judge_targets or "prose" in fixture.judge_targets:
            await self._judge_bindings(judge_config_ids)
        workflow_run_id = str(uuid4())
        story_id = await self._create_story(fixture, workflow_run_id)
        thread_id = ""
        if fixture.workflow != "scene":
            conversation = await self._conversations.create(
                EVAL_USER_ID, story_id, workflow=fixture.workflow
            )
            thread_id = conversation.conversation_id
        try:
            bible_before = await self._load(story_id)
            started = datetime.now(UTC)
            run = self._running_run(
                fixture,
                writer,
                story_id=story_id,
                thread_id=thread_id,
                workflow_run_id=workflow_run_id,
                bible_before=bible_before,
                started=started,
                comment=comment,
                base_commit=base_commit,
                batch_id=batch_id,
            )
            await self._store.start_run(run)
        except Exception:
            await self.discard(story_id, thread_id)
            raise
        return run

    def _running_run(
        self,
        fixture: Fixture,
        writer: ModelBinding,
        *,
        story_id: str,
        thread_id: str,
        workflow_run_id: str,
        bible_before: StoryDocument,
        started: datetime,
        comment: str = "",
        base_commit: str = "",
        batch_id: str = "",
    ) -> Run:
        return Run(
            eval_id=str(uuid4()),
            user_id=self._user_id,
            status="running",
            fixture_id=fixture.fixture_id,
            fixture_version=fixture.version,
            fixture_messages=list(fixture.messages),
            starting_document=fixture.starting_document,
            workflow=fixture.workflow,
            workflow_version=_version(fixture.workflow),
            base_prompt_hash=text_hash(_prompt(fixture.workflow)),
            config_id=writer.config.id,
            model=writer.config.model,
            temperature=writer.config.temperature,
            max_tokens=writer.config.max_tokens,
            reasoning_effort=writer.config.reasoning_effort or "",
            prefix_hash=text_hash(writer.config.system_prompt_prefix),
            story_id=story_id,
            thread_id=thread_id,
            workflow_run_id=workflow_run_id,
            bible_before=bible_before,
            instance_id=self._instance_id,
            started_at=started,
            comment=comment,
            base_commit=base_commit,
            batch_id=batch_id,
        )

    async def complete(
        self,
        run: Run,
        fixture: Fixture,
        *,
        config_id: str | None = None,
        judge_config_ids: list[str] | None = None,
        probe_config_ids: list[str] | None = None,
        outline_config_id: str | None = None,
        critique_config_id: str | None = None,
        rewrite_config_id: str | None = None,
    ) -> Run:
        """Send the messages, then the checks, the probes, and the judge."""
        status, error, checks = await self._messages(
            run,
            fixture,
            config_id,
            outline_config_id=outline_config_id,
            critique_config_id=critique_config_id,
            rewrite_config_id=rewrite_config_id,
        )
        bible_after = await self._load(run.story_id)
        model_calls, tool_calls = await self._logged(run.workflow_run_id)
        commits = await self._stories.history(EVAL_USER_ID, run.story_id)
        checks.extend(
            _recorded_checks(
                run.workflow,
                model_calls,
                tool_calls,
                commits,
                run.bible_before,
                bible_after,
            )
        )
        summary = tool_summary(
            model_calls, tool_calls, message_count=len(fixture.messages)
        )
        usage = writer_usage(model_calls, [])
        finished = await self._store.finish_run(
            self._user_id,
            run.eval_id,
            status=status,
            bible_after=bible_after,
            workflow_call_ids=[call.call_id for call in model_calls],
            usage=usage,
            price_snapshot=[],
            tool_summary=summary,
            checks=checks,
            error=error,
        )
        if finished is None:
            msg = f"run {run.eval_id} disappeared"
            raise RuntimeError(msg)
        try:
            if status == "success":
                await self._probes(
                    finished,
                    fixture,
                    bible_after,
                    probe_config_ids,
                )
                if "bible" in fixture.judge_targets or "prose" in fixture.judge_targets:
                    await self._judge(finished, fixture, bible_after, judge_config_ids)
                stored = await self._store.get_run(self._user_id, run.eval_id)
                if stored is not None:
                    finished = stored
        finally:
            await self._continue_batch(finished)
        return finished

    async def abandon(self, run: Run, *, status: RunStatus, error: str) -> None:
        """Finish a run the task left at ``running``. A finished run stays."""
        current = await self._store.get_run(run.user_id, run.eval_id)
        if current is None or current.status != "running":
            return
        after: StoryDocument | None = current.bible_before
        try:
            after = await self._load(run.story_id)
        except Exception:
            logger.exception("could not load the story for run %s", run.eval_id)
        await self._store.finish_run(
            run.user_id,
            run.eval_id,
            status=status,
            bible_after=after,
            workflow_call_ids=list(current.workflow_call_ids),
            usage=current.usage,
            price_snapshot=list(current.price_snapshot),
            tool_summary=current.tool_summary,
            checks=list(current.checks),
            error=error,
        )
        finished = await self._store.get_run(run.user_id, run.eval_id)
        if finished is not None:
            await self._continue_batch(finished)

    async def _continue_batch(self, run: Run) -> None:
        """Start the next fixture after success or error. A stop starts nothing.

        The story of this run is removed here when the run belongs to a batch.
        A single-fixture run leaves that to the caller.
        """
        if not run.batch_id:
            return
        await self.discard(run.story_id, run.thread_id)
        step = await self._store.advance_batch(
            run.user_id,
            run.batch_id,
            fixture_id=run.fixture_id,
            status=run.status,
        )
        if step is None or step.fixture_id is None:
            return
        fixture = await self._store.get_fixture(run.user_id, step.fixture_id)
        if fixture is None:
            logger.error(
                "batch %s cannot start %s; the fixture is gone",
                run.batch_id,
                step.fixture_id,
            )
            await self._store.cancel_batch(run.user_id, run.batch_id)
            return
        config_id = step.batch.config_id or None
        judge_config_ids = step.batch.judge_config_ids or None
        probe_config_ids = step.batch.probe_config_ids or None
        outline_config_id = step.batch.outline_config_id or None
        critique_config_id = step.batch.critique_config_id or None
        rewrite_config_id = step.batch.rewrite_config_id or None
        try:
            started = await self.begin(
                fixture,
                config_id=config_id,
                judge_config_ids=judge_config_ids,
                probe_config_ids=probe_config_ids,
                comment=step.batch.comment,
                base_commit=step.batch.base_commit,
                batch_id=step.batch.batch_id,
                outline_config_id=outline_config_id,
                critique_config_id=critique_config_id,
                rewrite_config_id=rewrite_config_id,
            )
        except Exception:
            logger.exception(
                "batch %s could not start %s", run.batch_id, step.fixture_id
            )
            await self._store.cancel_batch(run.user_id, run.batch_id)
            return
        try:
            await self.complete(
                started,
                fixture,
                config_id=config_id,
                judge_config_ids=judge_config_ids,
                probe_config_ids=probe_config_ids,
                outline_config_id=outline_config_id,
                critique_config_id=critique_config_id,
                rewrite_config_id=rewrite_config_id,
            )
        except asyncio.CancelledError:
            await self.abandon(started, status="cancelled", error="")
            raise
        except Exception as exc:
            logger.exception("evaluation run %s failed", started.eval_id)
            await self.abandon(started, status="error", error=str(exc))
        finally:
            await self.discard(started.story_id, started.thread_id)

    async def _messages(
        self,
        run: Run,
        fixture: Fixture,
        config_id: str | None,
        *,
        outline_config_id: str | None = None,
        critique_config_id: str | None = None,
        rewrite_config_id: str | None = None,
    ) -> tuple[RunStatus, str, list[Check]]:
        current = await self._store.get_run(self._user_id, run.eval_id)
        if current is not None and current.stop_requested:
            return "cancelled", "", []
        if fixture.workflow == "scene":
            return await self._scene(
                run,
                fixture,
                config_id,
                outline_config_id=outline_config_id,
                critique_config_id=critique_config_id,
                rewrite_config_id=rewrite_config_id,
            )
        send = self._send
        if fixture.workflow == "narrative":
            if self._send_narrative is None:
                msg = "No narrative workflow is registered."
                raise ValueError(msg)
            send = self._send_narrative
        checks: list[Check] = []
        snapshots: dict[int, StoryDocument] = {}
        for index, text in enumerate(fixture.messages, start=1):
            current = await self._store.get_run(self._user_id, run.eval_id)
            if current is not None and current.stop_requested:
                return "cancelled", "", checks
            turn = await send(
                story_id=run.story_id,
                conversation_id=run.thread_id,
                text=text,
                workflow_run_id=run.workflow_run_id,
                config_id=config_id,
            )
            document = await self._load(run.story_id)
            snapshots[index] = document
            checks.extend(
                evaluate_expectations(
                    fixture.expectations, document, after_message=index
                )
            )
            if turn.status == "error":
                return "error", turn.error or "The turn failed.", checks
            if turn.ended_by == "stop":
                return "cancelled", "", checks
        final = snapshots.get(len(fixture.messages))
        if final is None:
            final = await self._load(run.story_id)
        checks.extend(
            evaluate_expectations(fixture.expectations, final, after_message=None)
        )
        self._snapshots = snapshots
        return "success", "", checks

    async def _probes(
        self,
        run: Run,
        fixture: Fixture,
        bible_after: StoryDocument,
        config_ids: list[str] | None,
    ) -> None:
        if not fixture.probes:
            return
        try:
            bindings = await self._probe_bindings(config_ids)
        except Exception as exc:
            logger.exception("probe could not start for run %s", run.eval_id)
            await self._store.add_probes(
                self._user_id,
                run.eval_id,
                probe_results(
                    fixture.probes,
                    {},
                    config_id="",
                    model="",
                    call_ids=[],
                    error=str(exc),
                ),
            )
            return
        grouped: dict[int | None, list[ProbeQuestion]] = defaultdict(list)
        for question in fixture.probes:
            grouped[question.after_message].append(question)
        results: list[ProbeResult] = []
        for after, questions in grouped.items():
            document = bible_after
            if after is not None:
                document = getattr(self, "_snapshots", {}).get(after, bible_after)
            extract = bible_extract(document)
            for binding in bindings:
                results.extend(await self._one_probe(run, binding, extract, questions))
        await self._store.add_probes(self._user_id, run.eval_id, results)

    async def _one_probe(
        self,
        run: Run,
        binding: ModelBinding,
        extract: str,
        questions: list[ProbeQuestion],
    ) -> list[ProbeResult]:
        workflow_run_id = str(uuid4())
        error = ""
        state: object = {}
        try:
            state = await ask_probe(
                binding,
                extract=extract,
                questions=questions,
                story_id=run.story_id,
                workflow_run_id=workflow_run_id,
            )
        except Exception as exc:
            logger.exception("probe failed for run %s", run.eval_id)
            error = str(exc)
        model_calls, _tools = await self._logged(workflow_run_id)
        return probe_results(
            questions,
            state,
            config_id=binding.config.id,
            model=binding.config.model,
            call_ids=[call.call_id for call in model_calls],
            error=error,
        )

    async def _judge(
        self,
        run: Run,
        fixture: Fixture,
        bible_after: StoryDocument,
        config_ids: list[str] | None,
    ) -> None:
        try:
            bindings = await self._judge_bindings(config_ids)
        except Exception as exc:
            await self._store.set_judge_error(self._user_id, run.eval_id, str(exc))
            return
        errors: list[str] = []
        targets = [
            target for target in ("bible", "prose") if target in fixture.judge_targets
        ]
        for binding in bindings:
            for target in targets:
                if target == "prose":
                    errors.extend(await self._judge_prose(run, bible_after, binding))
                    continue
                workflow_run_id = str(uuid4())
                state: object = {}
                try:
                    state = await judge_bible(
                        binding,
                        messages=fixture.messages,
                        before=run.bible_before,
                        after=bible_after,
                        story_id=run.story_id,
                        workflow_run_id=workflow_run_id,
                    )
                except Exception as exc:
                    logger.exception("judge failed for run %s", run.eval_id)
                    errors.append(str(exc))
                    continue
                model_calls, _tools = await self._logged(workflow_run_id)
                rows = bible_scores(
                    state,
                    judge_model=binding.config.model,
                    call_ids=[call.call_id for call in model_calls],
                )
                if not rows:
                    errors.append(f"{binding.config.model} returned no scores.")
                for score in rows:
                    await self._store.add_score(self._user_id, run.eval_id, score)
        if errors:
            await self._store.set_judge_error(
                self._user_id, run.eval_id, " ".join(errors)
            )

    async def _judge_prose(
        self, run: Run, bible_after: StoryDocument, binding: ModelBinding
    ) -> list[str]:
        """One reading per dimension, at the same time, each its own run id."""

        async def read(dimension: ProseDimension) -> tuple[str, object, str]:
            workflow_run_id = str(uuid4())
            try:
                state = await judge_prose(
                    binding,
                    dimension=dimension,
                    before=run.bible_before,
                    after=bible_after,
                    story_id=run.story_id,
                    workflow_run_id=workflow_run_id,
                )
            except Exception as exc:
                logger.exception("prose judge failed for run %s", run.eval_id)
                return workflow_run_id, {}, str(exc)
            return workflow_run_id, state, ""

        readings = await asyncio.gather(
            *(read(dimension) for dimension in PROSE_DIMENSIONS)
        )
        errors: list[str] = []
        for dimension, (workflow_run_id, state, error) in zip(
            PROSE_DIMENSIONS, readings, strict=True
        ):
            if error:
                errors.append(error)
                continue
            model_calls, _tools = await self._logged(workflow_run_id)
            score = prose_score(
                dimension,
                state,
                judge_model=binding.config.model,
                call_ids=[call.call_id for call in model_calls],
            )
            if score is None:
                errors.append(
                    f"{binding.config.model} returned no issues for {dimension}."
                )
                continue
            await self._store.add_score(self._user_id, run.eval_id, score)
        return errors

    async def _scene(
        self,
        run: Run,
        fixture: Fixture,
        config_id: str | None,
        *,
        outline_config_id: str | None = None,
        critique_config_id: str | None = None,
        rewrite_config_id: str | None = None,
    ) -> tuple[RunStatus, str, list[Check]]:
        if self._scene_run is not None:
            result = await self._scene_run(
                story_id=run.story_id,
                workflow_run_id=run.workflow_run_id,
                config_id=config_id,
                use_defaults=True,
                outline_config_id=named_config(outline_config_id),
                critique_config_id=named_config(critique_config_id),
                rewrite_config_id=named_config(rewrite_config_id),
            )
        else:
            result = await run_fixture_scene(
                self._bindings,
                self._stories,
                user_id=self._user_id,
                story_id=run.story_id,
                workflow_run_id=run.workflow_run_id,
                turns=self._turns,
                instance_id=self._instance_id,
                draft_config_id=config_id,
                secrets=self._secrets,
                use_defaults=True,
                outline_config_id=named_config(outline_config_id),
                critique_config_id=named_config(critique_config_id),
                rewrite_config_id=named_config(rewrite_config_id),
            )
        document = await self._load(run.story_id)
        checks = evaluate_expectations(
            fixture.expectations, document, after_message=None
        )
        if result.status == "finished":
            return "success", "", checks
        if result.status == "cancelled":
            return "cancelled", "", checks
        return "error", result.message, checks

    async def _writer_binding(
        self, workflow: str, config_id: str | None
    ) -> ModelBinding:
        node = "scene_draft" if workflow == "scene" else workflow
        return await self._node_binding(node, config_id)

    async def _scene_bindings(
        self,
        outline_config_id: str | None,
        critique_config_id: str | None,
        rewrite_config_id: str | None,
    ) -> None:
        await self._node_binding(OUTLINE_NODE, outline_config_id)
        await self._node_binding(CRITIQUE_NODE, critique_config_id)
        await self._node_binding(REWRITE_NODE, rewrite_config_id)

    async def _node_binding(self, node: str, config_id: str | None) -> ModelBinding:
        named = named_config(config_id)
        if named:
            return await self._bindings.resolve_config(self._user_id, node, named)
        return await self._bindings.resolve_default(self._user_id, node)

    async def _probe_bindings(self, config_ids: list[str] | None) -> list[ModelBinding]:
        if not config_ids:
            return [await self._node_binding("probe", None)]
        return [
            await self._node_binding("probe", config_id) for config_id in config_ids
        ]

    async def _judge_bindings(self, config_ids: list[str] | None) -> list[ModelBinding]:
        if not config_ids:
            return [await self._node_binding("judge", None)]
        return [
            await self._node_binding("judge", config_id) for config_id in config_ids
        ]

    async def discard(self, story_id: str, thread_id: str) -> None:
        """Remove one evaluation story. A story `eval` does not own stays.

        The thread is removed only after that delete succeeds, so a wrong id
        cannot drop a writer's checkpoint.
        """
        if story_id == "":
            return
        try:
            await self._stories.delete(EVAL_USER_ID, story_id)
        except StoryNotFoundError:
            return
        except Exception:
            logger.exception("could not delete evaluation story %s", story_id)
            return
        if self._discard_thread is None or thread_id == "":
            return
        try:
            await self._discard_thread(thread_id)
        except Exception:
            logger.exception("could not delete the thread %s", thread_id)

    async def _create_story(self, fixture: Fixture, workflow_run_id: str) -> str:
        story = await self._stories.create(EVAL_USER_ID)
        document = fixture.starting_document
        if document is not None:
            changeset = import_changeset(story.revision, document)
            if changeset:
                await self._stories.save(
                    EVAL_USER_ID,
                    story.story_id,
                    changeset,
                    CommitSource(source="eval", run_id=workflow_run_id),
                )
        return story.story_id

    async def _load(self, story_id: str) -> StoryDocument:
        stored = await self._stories.load(EVAL_USER_ID, story_id)
        return document_from_stored(stored)

    async def _logged(
        self, workflow_run_id: str
    ) -> tuple[list[ModelCallRecord], list[ToolCallRecord]]:
        records = await self._call_log.alist(
            self._user_id, CallLogFilters(workflow_run_id=workflow_run_id)
        )
        models = [record for record in records if isinstance(record, ModelCallRecord)]
        tools = [record for record in records if isinstance(record, ToolCallRecord)]
        return models, tools


def _version(workflow: str) -> str:
    if workflow == "narrative":
        return NARRATIVE_VERSION
    if workflow == "scene":
        return SCENE_WORKFLOW_VERSION
    return WORKFLOW_VERSION


def _prompt(workflow: str) -> str:
    if workflow == "narrative":
        return NARRATIVE_PROMPT
    if workflow == "scene":
        # The hash is the four node prompts in graph order, kept apart so a
        # change to one prompt changes the hash.
        return "\n\n".join(
            [OUTLINE_PROMPT, DRAFT_PROMPT, CRITIQUE_PROMPT, REWRITE_PROMPT]
        )
    return ARC_CHAT_PROMPT


def _recorded_checks(
    workflow: str,
    model_calls: list[ModelCallRecord],
    tool_calls: list[ToolCallRecord],
    commits: list[CommitRecord],
    before: StoryDocument,
    after: StoryDocument,
) -> list[Check]:
    if workflow == "scene":
        return [prose_only_check(before, after)]
    checks = structural_checks(model_calls, tool_calls, commits, after)
    if workflow == "narrative":
        checks.append(no_prose_check(after))
    return checks
