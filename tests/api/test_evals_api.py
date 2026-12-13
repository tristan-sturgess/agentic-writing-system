"""Eval routes map store outcomes. They do not retest the checkers."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage

from agentic_writing_system.api.app import create_app
from agentic_writing_system.model_configuration.configs import ModelConfig
from agentic_writing_system.settings import Settings
from tests.agents.fakes import ScriptedChatModel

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


def _story_ids(client: TestClient) -> list[str]:
    listed = client.get("/api/stories")
    assert listed.status_code == 200
    return [row["id"] for row in listed.json()]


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
