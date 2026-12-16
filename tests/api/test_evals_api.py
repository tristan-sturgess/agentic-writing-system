"""Eval routes map store outcomes. They do not retest the checkers."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage

from agentic_writing_system.api.app import create_app
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.settings import Settings
from tests.agents.fakes import ScriptedChatModel
from tests.agents.test_scene_run import SceneModel
from tests.api.test_chat_api import WaitingModel

_DRAFT = {
    "title": "Named cast",
    "workflow": "chat",
    "judge_targets": [],
    "messages": ["Create Mara."],
    "expectations": [{"entity_named": "Mara"}],
    "probes": [],
}


def test_a_launch_without_a_key_is_refused_before_a_run_exists(
    client: TestClient,
) -> None:
    created = client.put("/api/fixtures/named-cast", json=_DRAFT)
    assert created.status_code == 200
    assert created.json()["versions"][0]["version"] == 1

    scene_only = client.post(
        "/api/runs",
        json={
            "fixture_id": "named-cast",
            "fixture_version": 1,
            "workflow": "chat",
            "outline_config_id": "writing",
        },
    )
    assert scene_only.status_code == 422
    assert scene_only.json()["detail"] == (
        "outline_config_id applies only to a scene run."
    )

    missing = client.post(
        "/api/runs",
        json={"fixture_id": "named-cast", "fixture_version": 1, "workflow": "chat"},
    )
    assert missing.status_code == 422
    assert missing.json()["detail"] == "No OpenRouter API key is set."
    assert client.get("/api/runs").json()["runs"] == []

    unknown = client.get("/api/fixtures/missing")
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Fixture not found"}

    mismatch = client.put("/api/key", json={"key": "sk-test"})
    assert mismatch.status_code == 200
    refused = client.post(
        "/api/runs",
        json={
            "fixture_id": "named-cast",
            "fixture_version": 1,
            "workflow": "prose",
        },
    )
    assert refused.status_code == 422
    assert "chat" in refused.json()["detail"]


@pytest.fixture
def scripted_client(settings: Settings) -> Iterator[TestClient]:
    model = ScriptedChatModel([AIMessage(content="done")] * 6)

    def factory(config: ModelConfig, key: str) -> BaseChatModel:
        del config, key
        return model

    app = create_app(settings, chat_model_factory=factory, retry_initial_delay=0.0)
    with TestClient(app) as test_client:
        yield test_client


def test_a_launch_finishes_and_the_comparison_lines_it_up(
    scripted_client: TestClient,
) -> None:
    client = scripted_client
    assert client.put("/api/key", json={"key": "sk-test"}).status_code == 200
    assert client.put("/api/fixtures/named-cast", json=_DRAFT).status_code == 200
    writer = client.post("/api/stories")
    assert writer.status_code == 201
    writer_id = writer.json()["id"]
    launched = client.post(
        "/api/runs",
        json={"fixture_id": "named-cast", "fixture_version": 1, "workflow": "chat"},
    )
    assert launched.status_code == 201
    eval_id = launched.json()["eval_id"]
    assert launched.json()["status"] == "running"
    story_id = launched.json()["story_id"]
    assert _story_ids(client) == [writer_id]
    finished = _wait(client, eval_id)
    assert finished["status"] == "success"
    assert finished["interrupted"] is False
    named = next(
        check for check in finished["checks"] if check["name"] == "entity_named:Mara"
    )
    assert named["status"] == "fail"

    comparison = client.get("/api/fixtures/named-cast/versions/1/comparison")
    assert comparison.status_code == 200
    body = comparison.json()
    assert body["fixture_id"] == "named-cast"
    assert body["runs"][0]["eval_id"] == eval_id
    assert body["runs"][0]["usage"]["total"]["node_id"] == "total"

    scored = client.post(
        f"/api/runs/{eval_id}/scores",
        json={
            "dimension": "instruction_adherence",
            "value": 2,
            "note": "Mara is missing.",
        },
    )
    assert scored.status_code == 200
    human = [score for score in scored.json()["scores"] if score["source"] == "human"]
    assert human[0]["value"] == 2
    assert human[0]["note"] == "Mara is missing."

    stopped = client.post(f"/api/runs/{eval_id}/stop")
    assert stopped.status_code == 200
    missing = client.post("/api/runs/no-such/stop")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Run not found"}
    assert _story_ids(client) == [writer_id]
    assert client.get(f"/api/stories/{story_id}").status_code == 404


def test_a_scene_launch_without_a_key_is_refused_before_a_run_exists(
    client: TestClient,
) -> None:
    created = client.put(
        "/api/fixtures/scene-conversation", json=_file("scene-conversation")
    )
    assert created.status_code == 200
    missing = client.post(
        "/api/runs",
        json={
            "fixture_id": "scene-conversation",
            "fixture_version": 1,
            "workflow": "scene",
        },
    )
    assert missing.status_code == 422
    assert missing.json()["detail"] == "No OpenRouter API key is set."
    assert client.get("/api/runs").json()["runs"] == []


def test_two_narrative_runs_and_two_scene_runs_can_be_compared(
    settings: Settings,
) -> None:
    narrative_model = ScriptedChatModel([AIMessage(content="done")] * 8)
    scene_model = SceneModel(draft="She tells him she is leaving.", annotations=[])
    models = {"narrative": narrative_model, "scene": scene_model}

    def factory(config: ModelConfig, key: str) -> BaseChatModel:
        del config, key
        # The scene nodes and the narrative node share one process. The scene
        # model answers every call; a narrative launch uses the scripted one
        # because this test launches one workflow at a time and swaps below.
        return models["active"]

    models["active"] = narrative_model
    app = create_app(settings, chat_model_factory=factory, retry_initial_delay=0.0)
    with TestClient(app) as http:
        assert http.put("/api/key", json={"key": "sk-test"}).status_code == 200
        assert (
            http.put(
                "/api/fixtures/narrative-events", json=_file("narrative-events")
            ).status_code
            == 200
        )
        assert (
            http.put(
                "/api/fixtures/scene-conversation", json=_file("scene-conversation")
            ).status_code
            == 200
        )
        first_narrative = _launch(http, "narrative-events", "narrative")
        second_narrative = _launch(http, "narrative-events", "narrative")
        models["active"] = scene_model
        first_scene = _launch(http, "scene-conversation", "scene")
        second_scene = _launch(http, "scene-conversation", "scene")
        narrative = http.get("/api/fixtures/narrative-events/versions/1/comparison")
        scene = http.get("/api/fixtures/scene-conversation/versions/1/comparison")

    for finished in (first_narrative, second_narrative):
        assert finished["status"] == "success"
        by_name = {check["name"]: check["status"] for check in finished["checks"]}
        assert by_name["no_prose"] == "pass"
        assert by_name["leaf_depicts:The departure"] == "fail"
    assert narrative.status_code == 200
    assert {run["eval_id"] for run in narrative.json()["runs"]} == {
        first_narrative["eval_id"],
        second_narrative["eval_id"],
    }

    for finished in (first_scene, second_scene):
        assert finished["status"] == "success"
        prose = next(
            check for check in finished["checks"] if check["name"] == "prose_only"
        )
        assert prose["status"] == "pass"
        assert finished["thread_id"] == ""
        written = finished["bible_after"]["units"][0]["prose"]
        assert written == "She tells him she is leaving."
    assert scene.status_code == 200
    assert len(scene.json()["runs"]) == 2


def _file(name: str) -> dict[str, Any]:
    path = Path(__file__).parents[2] / "samples" / "evals" / f"{name}.json"
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _launch(client: TestClient, fixture_id: str, workflow: str) -> dict[str, Any]:
    launched = client.post(
        "/api/runs",
        json={"fixture_id": fixture_id, "fixture_version": 1, "workflow": workflow},
    )
    assert launched.status_code == 201
    return _wait(client, launched.json()["eval_id"])


def _story_ids(client: TestClient) -> list[str]:
    listed = client.get("/api/stories")
    assert listed.status_code == 200
    return [row["id"] for row in listed.json()]


@pytest.mark.asyncio
async def test_stopping_a_scene_run_cancels_it_before_prose_is_written(
    settings: Settings,
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    model = WaitingModel([AIMessage(content="done")], entered, release)
    app = create_app(
        settings,
        chat_model_factory=lambda _config, _key: model,
        retry_initial_delay=0.0,
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test", timeout=5
        ) as http:
            assert (
                await http.put("/api/key", json={"key": "sk-test"})
            ).status_code == 200
            created = await http.put(
                "/api/fixtures/scene-conflict", json=_file("scene-conflict")
            )
            assert created.status_code == 200
            launched = await http.post(
                "/api/runs",
                json={
                    "fixture_id": "scene-conflict",
                    "fixture_version": 1,
                    "workflow": "scene",
                },
            )
            assert launched.status_code == 201
            eval_id = launched.json()["eval_id"]
            await asyncio.wait_for(entered.wait(), timeout=5)
            stopped = await http.post(f"/api/runs/{eval_id}/stop")
            assert stopped.status_code == 200
            release.set()
            finished: dict[str, Any] = {}
            for _ in range(50):
                response = await http.get(f"/api/runs/{eval_id}")
                assert response.status_code == 200
                finished = response.json()
                if finished["status"] != "running":
                    break
                await asyncio.sleep(0.05)
    assert finished["status"] == "cancelled"
    assert finished["bible_after"]["units"][0]["prose"] == ""


def _wait(client: TestClient, eval_id: str) -> dict[str, Any]:
    last: dict[str, Any] = {}
    for _ in range(50):
        response = client.get(f"/api/runs/{eval_id}")
        assert response.status_code == 200
        last = response.json()
        if last["status"] != "running":
            return last
        time.sleep(0.05)
    return last
