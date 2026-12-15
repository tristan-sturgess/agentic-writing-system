"""The scene graph fills a leaf, and an unfinished draft leaves it unchanged."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGenerationChunk
from pydantic import PrivateAttr

from agentic_writing_system.agents.binding import ChatModelFactory, ModelBindings
from agentic_writing_system.agents.scene.run import (
    CUT_OFF,
    EMPTY_REPLY,
    NOT_A_LEAF,
    STOPPED,
    TOOL_TAG,
    UNIT_CHANGED,
    UNIT_MISSING,
    WOULD_REPLACE,
    run_scene,
)
from agentic_writing_system.agents.stop import TurnControl
from agentic_writing_system.call_log.records import CallLogFilters, ModelCallRecord
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore
from agentic_writing_system.stores.sql_config_store import SqlConfigStore
from agentic_writing_system.stores.sql_secrets_store import SqlSecretsStore
from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import CommitSource
from agentic_writing_system.stores.turn_store import Turn
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.records import (
    EntityFields,
    NarrativeUnitFields,
    NarrativeUnitPatch,
)
from agentic_writing_system.story_bible.writes import (
    CreateEntity,
    CreateUnit,
    SetStoryWrite,
    UpdateUnit,
)
from tests.agents.fakes import RecordedModelCall, ScriptedChatModel

_KEY = "sk-test-scene"
_USAGE = {"input_tokens": 5, "output_tokens": 1, "total_tokens": 6}
_DRAFT = "Mara left the gate. The road was long. Mara looked back."
_REPLACED = "Mara left the gate. The road was short. Mara looked back."


class SceneModel(ScriptedChatModel):
    """Answers each scene node from the prompt, so parallel rewrites stay paired."""

    _draft: str = PrivateAttr(default="")
    _drafts: dict[str, str] = PrivateAttr(default_factory=dict)
    _outline: str = PrivateAttr(default="")
    _critique_outline: str = PrivateAttr(default="")
    _annotations: list[dict[str, str]] = PrivateAttr(default_factory=list)
    _pass_annotations: list[dict[str, str]] = PrivateAttr(default_factory=list)
    _replacements: dict[str, str] = PrivateAttr(default_factory=dict)
    _finish: str | None = PrivateAttr(default=None)
    _fail: Exception | None = PrivateAttr(default=None)

    def __init__(
        self,
        *,
        draft: str = _DRAFT,
        drafts: dict[str, str] | None = None,
        outline: str = "Mara leaves at dusk.",
        critique_outline: str = "Leave at dusk, and do not look back.",
        annotations: list[dict[str, str]] | None = None,
        pass_annotations: list[dict[str, str]] | None = None,
        replacements: dict[str, str] | None = None,
        finish: str | None = None,
        fail: Exception | None = None,
    ) -> None:
        super().__init__([])
        self._draft = draft
        self._drafts = drafts or {}
        self._outline = outline
        self._critique_outline = critique_outline
        self._annotations = annotations or []
        self._pass_annotations = pass_annotations or []
        self._replacements = replacements or {}
        self._finish = finish
        self._fail = fail

    def _consume(
        self, messages: list[BaseMessage], kwargs: dict[str, Any]
    ) -> AIMessage:
        self._calls.append(
            RecordedModelCall(messages=tuple(messages), tools=_tools(kwargs))
        )
        names = _tool_names(kwargs.get("tools"))
        if self._fail is not None and not names:
            raise self._fail
        if "SceneOutline" in names:
            return _tool("SceneOutline", {"outline": self._outline})
        if "ScenePassCritique" in names:
            return _tool(
                "ScenePassCritique",
                {
                    "outline": self._critique_outline,
                    "annotations": self._pass_annotations,
                },
            )
        if "SceneCritique" in names:
            return _tool(
                "SceneCritique",
                {"outline": self._critique_outline, "annotations": self._annotations},
            )
        text = _text(messages)
        meta: dict[str, str] = {}
        if self._finish is not None:
            meta["finish_reason"] = self._finish
        if 'Replace id="' in text:
            quote = _target_quote(text)
            return AIMessage(
                content=self._replacements[quote],
                response_metadata=meta,
                usage_metadata=_USAGE,
            )
        content = self._draft
        for key, draft in self._drafts.items():
            if key in text:
                content = draft
                break
        return AIMessage(content=content, response_metadata=meta, usage_metadata=_USAGE)


class _FlagReader:
    def __init__(self) -> None:
        self.stop = False

    async def get_turn(self, user_id: str, turn_id: str) -> Turn:
        del user_id, turn_id
        return _turn(self.stop)

    def get_turn_sync(self, user_id: str, turn_id: str) -> Turn:
        del user_id, turn_id
        return _turn(self.stop)


def _turn(stopped: bool) -> Turn:
    now = datetime.now(UTC)
    return Turn(
        turn_id="turn",
        conversation_id="",
        story_id="story",
        user_id="local",
        run_id="run",
        workflow_run_id="",
        instance_id="instance",
        status="running",
        stop_requested_at=now if stopped else None,
        ended_by=None,
        started_at=now,
        finished_at=None,
        error=None,
    )


def _tool(name: str, args: dict[str, object]) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": name, "type": "tool_call"}],
        usage_metadata=_USAGE,
    )


def _text(messages: Sequence[Any]) -> str:
    parts: list[str] = []
    for message in messages:
        content = message.content
        if isinstance(content, str):
            parts.append(content)
    return "\n".join(parts)


def _tools(kwargs: dict[str, Any]) -> tuple[Any, ...]:
    tools = kwargs.get("tools")
    if isinstance(tools, list):
        return tuple(tools)
    return ()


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


def _target_quote(text: str) -> str:
    match = re.search(r'Replace id="(\d+)"', text)
    assert match is not None
    mark_id = match.group(1)
    span = re.search(rf'<passage id="{mark_id}">(.*?)</passage>', text, re.DOTALL)
    if span is not None:
        return span.group(1)
    marker = "replaces this quote:\n"
    start = text.rfind(marker)
    assert start != -1
    quote, _, _ = text[start + len(marker) :].partition("\n\nInstruction:\n")
    return quote


def _factory(model: BaseChatModel) -> ChatModelFactory:
    def factory(config: ModelConfig, api_key: str) -> BaseChatModel:
        del config, api_key
        return model

    return factory


def _human(messages: Sequence[Any]) -> str:
    for message in messages:
        if isinstance(message, HumanMessage) and isinstance(message.content, str):
            return message.content
    return ""


async def _key(
    secrets: SqlSecretsStore,
    configs: SqlConfigStore,
    log: SqlCallLogStore,
    model: BaseChatModel,
    user_id: str,
) -> ModelBindings:
    await secrets.set(user_id, _KEY)
    return ModelBindings(
        configs, secrets, log, "scene-test", chat_model_factory=_factory(model)
    )


async def _commit_story(
    store: SqlStoryStore, user_id: str, writes: list[Any]
) -> tuple[str, Committed]:
    story = await store.create(user_id)
    outcome = await commit(
        store, user_id, story.story_id, writes, CommitSource(source="user")
    )
    assert isinstance(outcome, Committed)
    return story.story_id, outcome


async def _unit_fields(
    store: SqlStoryStore, user_id: str, story_id: str, unit_id: str
) -> dict[str, Any]:
    loaded = await store.load(user_id, story_id)
    row = next(record for record in loaded.records if record.record_id == unit_id)
    assert isinstance(row.fields, dict)
    return row.fields


async def test_a_quote_that_matches_once_is_rewritten_and_the_rest_stays(
    story_store: SqlStoryStore,
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    call_log_store: SqlCallLogStore,
    user_id: str,
) -> None:
    story_id, created = await _commit_story(
        story_store,
        user_id,
        [
            CreateEntity(fields=EntityFields(name="Mara"), ref="mara"),
            CreateUnit(
                fields=NarrativeUnitFields(
                    title="Before",
                    summary="The night.",
                    brief="Wait.",
                    prose="The night before.",
                ),
                ref="prev",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(
                    title="The Gate",
                    summary="Mara reaches the gate.",
                    notes="Keep it short.",
                    brief="Mara leaves. She does not stay.",
                    subject_ids=["@mara"],
                ),
                ref="leaf",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(
                    title="After",
                    summary="The road ahead.",
                    brief="She walks.",
                    prose="SECRET NEXT PROSE",
                ),
                ref="next",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(
                    title="The Chapter",
                    summary="The departure.",
                    brief="One night.",
                    child_ids=["@prev", "@leaf", "@next"],
                ),
                ref="chapter",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(
                    title="The Cousin",
                    summary="Mara's other hour.",
                    brief="A memory.",
                    subject_ids=["@mara"],
                ),
                ref="cousin",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(
                    title="Act One",
                    summary="The first act.",
                    brief="Begin.",
                    child_ids=["@chapter", "@cousin"],
                ),
                ref="act",
            ),
            SetStoryWrite(
                fields={
                    "unit_ids": ["@act"],
                    "writing_style": "Plain and close.",
                    "tone": "Quiet.",
                }
            ),
        ],
    )
    by_ref = {item.ref: item.id for item in created.created}
    leaf_id = by_ref["leaf"]
    annotations = [
        {
            "quote": "The road was long.",
            "commentary": "The road delays the exit.",
            "instruction": "Shorten the road.",
        },
        {
            "quote": "Mara",
            "commentary": "The name is repeated.",
            "instruction": "Do not change the name.",
        },
        {
            "quote": "the castle",
            "commentary": "No castle is in the brief.",
            "instruction": "There is no castle.",
        },
        {
            "quote": "",
            "commentary": "This marks nothing.",
            "instruction": "Drop the empty note.",
        },
    ]
    model = SceneModel(
        annotations=annotations,
        replacements={
            "The road was long.": "The road was short.",
            "Mara": "She",
            "the castle": "the hut",
            "": "nope",
        },
    )
    bindings = await _key(secrets_store, config_store, call_log_store, model, user_id)
    run_id = uuid4()
    turn_id = "scene-turn-1"
    result = await run_scene(
        bindings,
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=leaf_id,
        run_id=run_id,
        turn_id=turn_id,
    )

    assert result.status == "finished"
    assert result.prose == _REPLACED
    assert result.rewritten == 1
    assert result.skipped == 3
    assert result.dropped == 0
    stored = await _unit_fields(story_store, user_id, story_id, leaf_id)
    assert stored["prose"] == _REPLACED
    assert stored["title"] == "The Gate"
    assert stored["brief"] == "Mara leaves. She does not stay."

    draft_call = next(call for call in model.calls if not _tool_names(list(call.tools)))
    draft_text = _human(draft_call.messages)
    assert "brief: Mara leaves. She does not stay." in draft_text
    assert "notes: Keep it short." in draft_text
    assert draft_text.index("title: The Chapter") < draft_text.index("title: Act One")
    assert "writing_style: Plain and close." in draft_text
    assert "name: Mara" in draft_text
    assert "The night before." in draft_text
    assert "SECRET NEXT PROSE" not in draft_text
    assert "Next sibling unit_after, a plan" not in draft_text
    assert "Unit unit_the_cousin, a plan" in draft_text
    assert "Mara leaves at dusk." in draft_text
    rewrite_texts = [
        _human(call.messages)
        for call in model.calls
        if 'Replace id="' in _human(call.messages)
    ]
    assert len(rewrite_texts) == 4
    assert all("Leave at dusk, and do not look back." in text for text in rewrite_texts)
    assert all("The road was short." not in text for text in rewrite_texts)
    assert all(
        '<passage id="1">The road was long.</passage>' in text for text in rewrite_texts
    )
    assert all(
        '<commentary id="1">The road delays the exit.</commentary>' in text
        for text in rewrite_texts
    )
    road = next(text for text in rewrite_texts if "Shorten the road." in text)
    assert "Do not change the name." not in road
    assert "There is no castle." not in road
    assert "Drop the empty note." not in road
    name = next(text for text in rewrite_texts if "Do not change the name." in text)
    assert "Shorten the road." not in name
    assert '<passage id="2">' not in name

    commits = await story_store.history(user_id, story_id, run_id=str(run_id))
    assert [commit.source for commit in commits] == ["workflow", "workflow"]
    for saved in commits:
        assert saved.thread_id == turn_id
        assert saved.run_id == str(run_id)
        assert saved.tool_call_id is None
        assert len(saved.changes) == 1
        change = saved.changes[0]
        before = change.before or {}
        after = change.after or {}
        changed = {
            key for key in set(before) | set(after) if before.get(key) != after.get(key)
        }
        assert changed == {"prose"}
    assert commits[0].changes[0].after is not None
    assert commits[0].changes[0].after["prose"] == _REPLACED
    assert commits[1].changes[0].after is not None
    assert commits[1].changes[0].after["prose"] == _DRAFT

    logged = await call_log_store.alist(user_id, CallLogFilters(run_id=str(run_id)))
    model_calls = [item for item in logged if isinstance(item, ModelCallRecord)]
    configs = {
        "scene_outline": "structure",
        "scene_draft": "writing",
        "scene_critique": "judgment",
        "scene_rewrite": "judgment",
    }
    assert {item.node_id for item in model_calls} == set(configs)
    for item in model_calls:
        assert item.story_id == story_id
        assert item.workflow == "scene"
        assert item.workflow_run_id == ""
        assert item.config_id == configs[item.node_id]
    assert [item.node_id for item in model_calls].count("scene_rewrite") == 4


@pytest.mark.parametrize(
    ("draft", "finish", "fail", "message"),
    [
        ("partial sentence", "length", None, CUT_OFF),
        (
            "partial sentence",
            None,
            RuntimeError("connection dropped"),
            "connection dropped",
        ),
        ("", None, None, EMPTY_REPLY),
        ("", "content_filter", None, "content filter"),
        ("Hello <tool_call>x</tool_call>", None, None, TOOL_TAG),
    ],
)
async def test_an_unfinished_draft_leaves_the_unit_unchanged(
    story_store: SqlStoryStore,
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    call_log_store: SqlCallLogStore,
    user_id: str,
    draft: str,
    finish: str | None,
    fail: Exception | None,
    message: str,
) -> None:
    story_id, created = await _commit_story(
        story_store,
        user_id,
        [
            CreateUnit(fields=NarrativeUnitFields(title="The Gate"), ref="leaf"),
            SetStoryWrite(fields={"unit_ids": ["@leaf"]}),
        ],
    )
    leaf_id = created.created[0].id
    model = SceneModel(draft=draft, finish=finish, fail=fail)
    bindings = await _key(secrets_store, config_store, call_log_store, model, user_id)
    result = await run_scene(
        bindings,
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=leaf_id,
        run_id=uuid4(),
        turn_id="scene-turn",
    )
    assert result.status == "error"
    assert message in result.message
    assert (await _unit_fields(story_store, user_id, story_id, leaf_id))["prose"] == ""
    assert "SceneCritique" not in {
        name for call in model.calls for name in _tool_names(list(call.tools))
    }


async def test_annotations_past_four_are_dropped(
    story_store: SqlStoryStore,
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    call_log_store: SqlCallLogStore,
    user_id: str,
) -> None:
    story_id, created = await _commit_story(
        story_store,
        user_id,
        [
            CreateUnit(
                fields=NarrativeUnitFields(title="The Gate", brief="Be brief."),
                ref="leaf",
            ),
            SetStoryWrite(fields={"unit_ids": ["@leaf"]}),
        ],
    )
    leaf_id = created.created[0].id
    annotations = [
        {"quote": "Alpha", "commentary": "Too long.", "instruction": "Shorten."},
        {"quote": "nope1", "commentary": "Missing.", "instruction": "Skip one."},
        {"quote": "nope2", "commentary": "Missing.", "instruction": "Skip two."},
        {"quote": "nope3", "commentary": "Missing.", "instruction": "Skip three."},
        {
            "quote": "gamma.",
            "commentary": "Past the bound.",
            "instruction": "This one is past four.",
        },
    ]
    model = SceneModel(
        draft="Alpha beta gamma.",
        annotations=annotations,
        replacements={
            "Alpha": "A",
            "nope1": "x",
            "nope2": "y",
            "nope3": "z",
            "gamma.": "G.",
        },
    )
    bindings = await _key(secrets_store, config_store, call_log_store, model, user_id)
    result = await run_scene(
        bindings,
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=leaf_id,
        run_id=uuid4(),
        turn_id="scene-turn",
    )
    assert result.status == "finished"
    assert result.prose == "A beta gamma."
    assert result.dropped == 1
    assert result.rewritten == 1
    assert sum('Replace id="' in _human(call.messages) for call in model.calls) == 4


async def test_a_unit_with_children_or_prose_is_refused_before_a_model_call(
    story_store: SqlStoryStore,
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    call_log_store: SqlCallLogStore,
    user_id: str,
) -> None:
    def factory(config: ModelConfig, api_key: str) -> BaseChatModel:
        del config, api_key
        raise AssertionError("a model was built")

    bindings = ModelBindings(
        config_store,
        secrets_store,
        call_log_store,
        "scene-test",
        chat_model_factory=factory,
    )
    story_id, created = await _commit_story(
        story_store,
        user_id,
        [
            CreateUnit(
                fields=NarrativeUnitFields(title="The Gate", prose="Already written."),
                ref="leaf",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(title="Act One", child_ids=["@leaf"]),
                ref="act",
            ),
            SetStoryWrite(fields={"unit_ids": ["@act"]}),
        ],
    )
    by_ref = {item.ref: item.id for item in created.created}
    missing = await run_scene(
        bindings,
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id="unit_missing",
        run_id=uuid4(),
        turn_id="t",
    )
    assert missing.status == "missing"
    assert missing.message == UNIT_MISSING
    parent = await run_scene(
        bindings,
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=by_ref["act"],
        run_id=uuid4(),
        turn_id="t",
    )
    assert parent.status == "not_a_leaf"
    assert parent.message == NOT_A_LEAF
    leaf = await run_scene(
        bindings,
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=by_ref["leaf"],
        run_id=uuid4(),
        turn_id="t",
    )
    assert leaf.status == "would_replace"
    assert leaf.message == WOULD_REPLACE
    assert (await _unit_fields(story_store, user_id, story_id, by_ref["leaf"]))[
        "prose"
    ] == "Already written."


async def test_a_changed_unit_is_not_rewritten(
    story_store: SqlStoryStore,
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    call_log_store: SqlCallLogStore,
    user_id: str,
) -> None:
    story_id, created = await _commit_story(
        story_store,
        user_id,
        [
            CreateUnit(fields=NarrativeUnitFields(title="The Gate"), ref="leaf"),
            SetStoryWrite(fields={"unit_ids": ["@leaf"]}),
        ],
    )
    leaf_id = created.created[0].id

    class ConflictOnDraft(SceneModel):
        _change: Callable[[], Any] = PrivateAttr()
        _changed: bool = PrivateAttr(default=False)

        def __init__(self, change: Callable[[], Any]) -> None:
            super().__init__(draft="She left.")
            self._change = change
            self._changed = False

        async def _astream(
            self,
            messages: list[BaseMessage],
            stop: list[str] | None = None,
            run_manager: Any = None,
            **kwargs: Any,
        ) -> AsyncIterator[ChatGenerationChunk]:
            if not self._changed:
                self._changed = True
                await self._change()
            async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
                yield chunk

    async def retitle() -> None:
        outcome = await commit(
            story_store,
            user_id,
            story_id,
            [UpdateUnit(id=leaf_id, fields=NarrativeUnitPatch(title="Renamed"))],
            CommitSource(source="user"),
        )
        assert isinstance(outcome, Committed)

    model = ConflictOnDraft(retitle)
    bindings = await _key(secrets_store, config_store, call_log_store, model, user_id)
    result = await run_scene(
        bindings,
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=leaf_id,
        run_id=uuid4(),
        turn_id="scene-turn",
    )
    assert result.status == "error"
    assert result.message == UNIT_CHANGED
    stored = await _unit_fields(story_store, user_id, story_id, leaf_id)
    assert stored["title"] == "Renamed"
    assert stored["prose"] == ""


async def test_a_stop_commits_nothing_until_the_draft_has_finished(
    story_store: SqlStoryStore,
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    call_log_store: SqlCallLogStore,
    user_id: str,
) -> None:
    story_id, created = await _commit_story(
        story_store,
        user_id,
        [
            CreateUnit(fields=NarrativeUnitFields(title="The Gate"), ref="leaf"),
            SetStoryWrite(fields={"unit_ids": ["@leaf"]}),
        ],
    )
    leaf_id = created.created[0].id
    held = _FlagReader()
    held.stop = True
    model = SceneModel()
    bindings = await _key(secrets_store, config_store, call_log_store, model, user_id)
    stopped = await run_scene(
        bindings,
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=leaf_id,
        run_id=uuid4(),
        turn_id="scene-turn",
        control=TurnControl(held, user_id, turn_id="scene-turn"),
    )
    assert stopped.status == "cancelled"
    assert stopped.message == STOPPED
    assert model.calls == ()
    assert (await _unit_fields(story_store, user_id, story_id, leaf_id))["prose"] == ""

    class StopOnDraft(SceneModel):
        _reader: _FlagReader = PrivateAttr()

        def __init__(self, reader: _FlagReader) -> None:
            super().__init__(
                draft="She left the gate.",
                annotations=[
                    {
                        "quote": "She left the gate.",
                        "commentary": "It can be shorter.",
                        "instruction": "Shorten.",
                    }
                ],
                replacements={"She left the gate.": "She left."},
            )
            self._reader = reader

        async def _astream(
            self,
            messages: list[BaseMessage],
            stop: list[str] | None = None,
            run_manager: Any = None,
            **kwargs: Any,
        ) -> AsyncIterator[ChatGenerationChunk]:
            self._reader.stop = True
            async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
                yield chunk

    reader = _FlagReader()
    later = StopOnDraft(reader)
    later_bindings = await _key(
        secrets_store, config_store, call_log_store, later, user_id
    )
    run_id = uuid4()
    kept = await run_scene(
        later_bindings,
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=leaf_id,
        run_id=run_id,
        turn_id="scene-turn",
        control=TurnControl(reader, user_id, turn_id="scene-turn"),
    )
    assert kept.status == "cancelled"
    assert kept.prose == "She left the gate."
    assert (await _unit_fields(story_store, user_id, story_id, leaf_id))["prose"] == (
        "She left the gate."
    )
    assert "SceneCritique" not in {
        name for call in later.calls for name in _tool_names(list(call.tools))
    }
    commits = await story_store.history(user_id, story_id, run_id=str(run_id))
    assert len(commits) == 1
    assert commits[0].source == "workflow"


async def test_a_scene_fills_empty_sections_then_edits_one_so_they_cohere(
    story_store: SqlStoryStore,
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    call_log_store: SqlCallLogStore,
    user_id: str,
) -> None:
    story_id, created = await _commit_story(
        story_store,
        user_id,
        [
            CreateUnit(
                fields=NarrativeUnitFields(title="They meet", type="section"),
                ref="meet",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(
                    title="They banter",
                    type="section",
                    prose="Already here.",
                    brief="Keep the joke.",
                ),
                ref="banter",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(title="They fight", type="section"),
                ref="fight",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(
                    title="The gate",
                    type="scene",
                    brief="One stretch at the gate.",
                    prose="DO NOT USE SCENE PROSE",
                    child_ids=["@meet", "@banter", "@fight"],
                ),
                ref="scene",
            ),
            SetStoryWrite(fields={"unit_ids": ["@scene"]}),
        ],
    )
    by_ref = {item.ref: item.id for item in created.created}
    scene_id = by_ref["scene"]
    meet_id = by_ref["meet"]
    banter_id = by_ref["banter"]
    fight_id = by_ref["fight"]
    model = SceneModel(
        drafts={
            f"This unit {meet_id}": "They met at the gate.",
            f"This unit {fight_id}": "They fought in the rain.",
        },
        annotations=[],
        pass_annotations=[
            {
                "unit_id": banter_id,
                "quote": "Already here.",
                "commentary": "The gate is unnamed.",
                "instruction": "Name the gate.",
            }
        ],
        replacements={"Already here.": "Already there, at the gate."},
    )
    bindings = await _key(secrets_store, config_store, call_log_store, model, user_id)
    result = await run_scene(
        bindings,
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=scene_id,
        run_id=uuid4(),
        turn_id="scene-sections",
        replace=True,
    )

    assert result.status == "finished"
    assert result.rewritten == 1
    assert (await _unit_fields(story_store, user_id, story_id, meet_id))["prose"] == (
        "They met at the gate."
    )
    assert (await _unit_fields(story_store, user_id, story_id, fight_id))["prose"] == (
        "They fought in the rain."
    )
    assert (await _unit_fields(story_store, user_id, story_id, banter_id))["prose"] == (
        "Already there, at the gate."
    )
    assert (await _unit_fields(story_store, user_id, story_id, scene_id))["prose"] == (
        "DO NOT USE SCENE PROSE"
    )
    drafts = [
        _human(call.messages)
        for call in model.calls
        if "Write this section." in _human(call.messages)
    ]
    assert len(drafts) == 2
    assert "Write this section." in drafts[0]
    assert "Already here." in drafts[0]
    assert "They fought in the rain." not in drafts[0]
    assert "DO NOT USE SCENE PROSE" not in drafts[0]
    assert "They met at the gate." in drafts[1]
    assert "Already here." in drafts[1]
    scene_pass = next(
        _human(call.messages)
        for call in model.calls
        if "ScenePassCritique" in _tool_names(list(call.tools))
    )
    assert "They met at the gate." in scene_pass
    assert "They fought in the rain." in scene_pass
    assert "One stretch at the gate." in scene_pass
    rewrites = [
        _human(call.messages)
        for call in model.calls
        if 'Replace id="' in _human(call.messages)
    ]
    assert len(rewrites) == 1
    assert '<passage id="1">Already here.</passage>' in rewrites[0]
    assert '<commentary id="1">The gate is unnamed.</commentary>' in rewrites[0]
    assert "Name the gate." in rewrites[0]
    assert "They met at the gate." in rewrites[0]
    assert "They fought in the rain." in rewrites[0]


async def test_a_cut_off_section_stops_the_walk(
    story_store: SqlStoryStore,
    config_store: SqlConfigStore,
    secrets_store: SqlSecretsStore,
    call_log_store: SqlCallLogStore,
    user_id: str,
) -> None:
    story_id, created = await _commit_story(
        story_store,
        user_id,
        [
            CreateUnit(
                fields=NarrativeUnitFields(title="They meet", type="section"),
                ref="meet",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(title="They fight", type="section"),
                ref="fight",
            ),
            CreateUnit(
                fields=NarrativeUnitFields(
                    title="The gate",
                    type="scene",
                    child_ids=["@meet", "@fight"],
                ),
                ref="scene",
            ),
            SetStoryWrite(fields={"unit_ids": ["@scene"]}),
        ],
    )
    by_ref = {item.ref: item.id for item in created.created}
    model = SceneModel(draft="partial sentence", finish="length")
    bindings = await _key(secrets_store, config_store, call_log_store, model, user_id)
    result = await run_scene(
        bindings,
        story_store,
        user_id=user_id,
        story_id=story_id,
        unit_id=by_ref["scene"],
        run_id=uuid4(),
        turn_id="scene-cutoff",
    )
    assert result.status == "error"
    assert result.message == CUT_OFF
    assert (await _unit_fields(story_store, user_id, story_id, by_ref["meet"]))[
        "prose"
    ] == ""
    assert (await _unit_fields(story_store, user_id, story_id, by_ref["fight"]))[
        "prose"
    ] == ""
    assert "ScenePassCritique" not in {
        name for call in model.calls for name in _tool_names(list(call.tools))
    }
