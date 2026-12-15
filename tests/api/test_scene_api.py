"""The scene-run endpoint, against the fake model, in process.

The graph's rules are tested with the graph. These tests check the mapping:
a leaf starts a turn, a unit with children is refused before a model exists,
and a second scene run names the one that is going.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage

from agentic_writing_system.agents.scene.run import (
    NOT_A_LEAF,
    WOULD_EDIT,
    WOULD_REPLACE,
)
from agentic_writing_system.api.app import create_app
from agentic_writing_system.settings import Settings
from tests.agents.test_scene_run import SceneModel
from tests.api.test_chat_api import (
    WaitingModel,
    _key,
    _parse_sse,
    _story,
    _until,
)


@pytest.fixture
async def holder() -> dict[str, Any]:
    return {"model": SceneModel(draft="She left the gate.", annotations=[])}


@pytest.fixture
async def app(settings: Settings, holder: dict[str, Any]) -> AsyncIterator[Any]:
    application = create_app(
        settings,
        chat_model_factory=lambda _config, _key: holder["model"],
        retry_initial_delay=0.0,
        buffer_grace_seconds=30.0,
        heartbeat_interval_seconds=3600.0,
        shutdown_grace_seconds=0.5,
    )
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app: Any) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test", timeout=5
    ) as http:
        yield http


async def _leaf(client: AsyncClient, story_id: str, *, prose: str = "") -> str:
    fields: dict[str, Any] = {"title": "The dock"}
    if prose:
        fields["prose"] = prose
    created = await client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "writes": [
                {"op": "create", "kind": "unit", "fields": fields, "ref": "scene"},
                {
                    "op": "set_story",
                    "revision": 1,
                    "fields": {"unit_ids": ["@scene"]},
                },
            ]
        },
    )
    assert created.status_code == 200
    unit_id = created.json()["created"][0]["id"]
    assert isinstance(unit_id, str)
    return unit_id


async def _sectioned(
    client: AsyncClient, story_id: str, *, prose: str = ""
) -> tuple[str, str]:
    fields: dict[str, Any] = {"title": "They meet", "type": "section"}
    if prose:
        fields["prose"] = prose
    created = await client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "writes": [
                {"op": "create", "kind": "unit", "fields": fields, "ref": "meet"},
                {
                    "op": "create",
                    "kind": "unit",
                    "fields": {
                        "title": "The dock",
                        "type": "scene",
                        "prose": "Left on the scene.",
                        "child_ids": ["@meet"],
                    },
                    "ref": "scene",
                },
                {
                    "op": "set_story",
                    "revision": 1,
                    "fields": {"unit_ids": ["@scene"]},
                },
            ]
        },
    )
    assert created.status_code == 200, created.text
    by_ref = {item["ref"]: item["id"] for item in created.json()["created"]}
    return by_ref["scene"], by_ref["meet"]


async def _parent(client: AsyncClient, story_id: str) -> str:
    created = await client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "writes": [
                {
                    "op": "create",
                    "kind": "unit",
                    "fields": {"title": "The dock"},
                    "ref": "scene",
                },
                {
                    "op": "create",
                    "kind": "unit",
                    "fields": {"title": "Act", "child_ids": ["@scene"]},
                    "ref": "act",
                },
                {
                    "op": "set_story",
                    "revision": 1,
                    "fields": {"unit_ids": ["@act"]},
                },
            ]
        },
    )
    assert created.status_code == 200
    story = (await client.get(f"/api/stories/{story_id}")).json()
    parent = next(row for row in story["units"] if row["child_ids"])
    unit_id = parent["id"]
    assert isinstance(unit_id, str)
    return unit_id


async def _settled(client: AsyncClient, turn_id: str) -> None:
    last = ""
    for _ in range(50):
        response = await client.get(f"/api/turns/{turn_id}")
        assert response.status_code == 200
        last = response.json()["status"]
        if last != "running":
            return
        await asyncio.sleep(0.01)
    msg = f"turn stayed {last}"
    raise AssertionError(msg)


def _prose(story: dict[str, Any], unit_id: str) -> str:
    unit = next(row for row in story["units"] if row["id"] == unit_id)
    prose = unit["prose"]
    assert isinstance(prose, str)
    return prose


@pytest.mark.asyncio
async def test_a_scene_run_streams_steps_and_commits_the_prose(
    client: AsyncClient,
) -> None:
    await _key(client)
    story_id = await _story(client)
    unit_id = await _leaf(client, story_id)
    async with client.stream(
        "POST",
        f"/api/stories/{story_id}/units/{unit_id}/prose",
        headers={"Accept": "text/event-stream"},
    ) as response:
        assert response.status_code == 201
        turn_id = response.headers["turn-id"]
        events = _parse_sse(await response.aread())
    names = [name for _event_id, name, _data in events]
    assert names[0] == "started"
    assert "assistant_delta" not in names
    assert "step" in names
    assert "commit" in names
    commit = next(data for _i, name, data in events if name == "commit")
    assert commit["tool_call_id"] is None
    assert commit["record_ids"] == [unit_id]
    critique = next(
        data
        for _i, name, data in events
        if name == "step"
        and data["name"] == "critique"
        and data["status"] == "finished"
    )
    assert critique["dropped"] == 0
    assert names[-1] == "done"
    story = (await client.get(f"/api/stories/{story_id}")).json()
    assert _prose(story, unit_id) == "She left the gate."
    listed = await client.get(f"/api/stories/{story_id}/turns")
    assert listed.status_code == 200
    scene = next(row for row in listed.json()["turns"] if row["turn_id"] == turn_id)
    assert scene["workflow"] == "scene"
    assert scene["unit_id"] == unit_id
    assert scene["conversation_id"] == ""
    assert scene["status"] == "success"
    row = await client.get(f"/api/turns/{turn_id}")
    assert row.status_code == 200
    assert row.json()["workflow"] == "scene"
    assert row.json()["unit_id"] == unit_id
    assert row.json()["conversation_id"] == ""


@pytest.mark.asyncio
async def test_a_unit_with_children_is_refused_before_a_model_exists(
    client: AsyncClient, holder: dict[str, Any]
) -> None:
    holder["model"] = None
    story_id = await _story(client)
    unit_id = await _parent(client, story_id)
    response = await client.post(f"/api/stories/{story_id}/units/{unit_id}/prose")
    assert response.status_code == 422
    assert response.json()["detail"] == NOT_A_LEAF


@pytest.mark.asyncio
async def test_a_section_with_prose_is_refused_until_replace_is_confirmed(
    client: AsyncClient,
) -> None:
    story_id = await _story(client)
    scene_id, section_id = await _sectioned(client, story_id, prose="Already here.")
    refused = await client.post(f"/api/stories/{story_id}/units/{scene_id}/prose")
    assert refused.status_code == 409
    assert refused.json()["detail"] == WOULD_EDIT
    story = (await client.get(f"/api/stories/{story_id}")).json()
    assert _prose(story, section_id) == "Already here."
    assert _prose(story, scene_id) == "Left on the scene."


async def test_a_scene_whose_sections_are_empty_is_not_blocked_by_its_own_prose(
    client: AsyncClient,
) -> None:
    story_id = await _story(client)
    scene_id, _section_id = await _sectioned(client, story_id)
    response = await client.post(f"/api/stories/{story_id}/units/{scene_id}/prose")
    assert response.status_code == 422
    assert response.json()["detail"] == "No OpenRouter API key is set."


async def test_existing_prose_is_refused_until_replace_is_confirmed(
    client: AsyncClient,
) -> None:
    story_id = await _story(client)
    unit_id = await _leaf(client, story_id, prose="Already written.")
    refused = await client.post(f"/api/stories/{story_id}/units/{unit_id}/prose")
    assert refused.status_code == 409
    assert refused.json()["detail"] == WOULD_REPLACE
    story = (await client.get(f"/api/stories/{story_id}")).json()
    assert _prose(story, unit_id) == "Already written."


@pytest.mark.asyncio
async def test_no_key_is_refused_before_a_scene_turn_is_written(
    client: AsyncClient,
) -> None:
    story_id = await _story(client)
    unit_id = await _leaf(client, story_id)
    response = await client.post(f"/api/stories/{story_id}/units/{unit_id}/prose")
    assert response.status_code == 422
    assert response.json()["detail"] == "No OpenRouter API key is set."
    listed = await client.get(f"/api/stories/{story_id}/turns?workflow=scene")
    assert listed.status_code == 200
    assert listed.json()["turns"] == []


@pytest.mark.asyncio
async def test_a_second_scene_run_names_the_one_going_and_a_chat_does_not_block(
    client: AsyncClient, holder: dict[str, Any]
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    holder["model"] = WaitingModel(
        [AIMessage(content="later"), AIMessage(content="and later")],
        entered,
        release,
    )
    await _key(client)
    story_id = await _story(client)
    unit_id = await _leaf(client, story_id)
    conversation = await client.post(f"/api/stories/{story_id}/conversations")
    assert conversation.status_code == 201
    conversation_id = conversation.json()["conversation_id"]
    chat = await client.post(
        f"/api/conversations/{conversation_id}/turns",
        json={"message": "Hello"},
    )
    assert chat.status_code == 201
    first = await client.post(f"/api/stories/{story_id}/units/{unit_id}/prose")
    assert first.status_code == 201
    turn_id = first.json()["turn_id"]
    second = await client.post(f"/api/stories/{story_id}/units/{unit_id}/prose")
    assert second.status_code == 409
    assert second.json()["turn_id"] == turn_id
    release.set()
    await _settled(client, turn_id)
    await _settled(client, chat.json()["turn_id"])


@pytest.mark.asyncio
async def test_a_stop_during_the_outline_leaves_the_prose_and_ends_cancelled(
    client: AsyncClient, holder: dict[str, Any]
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    holder["model"] = WaitingModel([AIMessage(content="later")], entered, release)
    await _key(client)
    story_id = await _story(client)
    unit_id = await _leaf(client, story_id)
    try:
        started = await client.post(f"/api/stories/{story_id}/units/{unit_id}/prose")
        assert started.status_code == 201
        turn_id = started.json()["turn_id"]
        await asyncio.wait_for(entered.wait(), timeout=2)
        stopped = await client.post(f"/api/turns/{turn_id}/stop")
        assert stopped.status_code == 202
        assert stopped.json()["status"] == "running"
        assert stopped.json()["stop_requested_at"] is not None
    finally:
        release.set()
    row = await _until(client, turn_id, "cancelled")
    assert row["ended_by"] == "stop"
    story = (await client.get(f"/api/stories/{story_id}")).json()
    assert _prose(story, unit_id) == ""


@pytest.mark.asyncio
async def test_a_draft_that_does_not_finish_leaves_the_prose_and_ends_in_error(
    client: AsyncClient, holder: dict[str, Any]
) -> None:
    holder["model"] = SceneModel(draft="She left.", finish="length", annotations=[])
    await _key(client)
    story_id = await _story(client)
    unit_id = await _leaf(client, story_id)
    started = await client.post(f"/api/stories/{story_id}/units/{unit_id}/prose")
    assert started.status_code == 201
    row = await _until(client, started.json()["turn_id"], "error")
    assert row["error"] == "The reply was cut off by the length limit."
    story = (await client.get(f"/api/stories/{story_id}")).json()
    assert _prose(story, unit_id) == ""
