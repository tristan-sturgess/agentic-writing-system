"""Config routes map store outcomes to the contract's responses."""

from __future__ import annotations

from fastapi.testclient import TestClient

from agentic_writing_system.api.app import create_app
from agentic_writing_system.api.configs import get_config_store
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.story_store import StoreBusyError

_WIRE_KEYS = {
    "id",
    "name",
    "model",
    "temperature",
    "reasoning_effort",
    "max_tokens",
    "system_prompt_prefix",
    "is_role",
}


def test_list_get_put_and_delete(client: TestClient) -> None:
    listed = client.get("/api/configs")
    assert listed.status_code == 200
    body = listed.json()
    assert set(body) == {"configs"}
    assert set(body["configs"][0]) == _WIRE_KEYS

    one = client.get("/api/configs/orchestration")
    assert one.status_code == 200
    assert one.json()["id"] == "orchestration"
    assert one.json()["is_role"] is True

    missing = client.get("/api/configs/missing")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Config not found"}

    created = client.put(
        "/api/configs/drafting",
        json={"name": "Drafting", "model": "openai/gpt-5.6-luna"},
    )
    assert created.status_code == 200
    assert created.json()["id"] == "drafting"
    assert created.json()["is_role"] is False

    updated = client.put(
        "/api/configs/writing",
        json={"name": "My writing", "model": "openai/gpt-5.6-luna"},
    )
    assert updated.status_code == 200
    assert updated.json()["is_role"] is True
    assert updated.json()["name"] == "My writing"

    removed = client.delete("/api/configs/drafting")
    assert removed.status_code == 204
    assert removed.content == b""
    gone = client.delete("/api/configs/drafting")
    assert gone.status_code == 404
    assert gone.json() == {"detail": "Config not found"}


def test_a_bad_id_or_body_is_400(client: TestClient) -> None:
    bad_id = client.get("/api/configs/Not-Valid")
    assert bad_id.status_code == 400
    assert set(bad_id.json()["detail"][0]) == {"loc", "msg", "type"}

    reserved = client.put(
        "/api/configs/export",
        json={"name": "Export", "model": "m"},
    )
    assert reserved.status_code == 400
    assert set(reserved.json()["detail"][0]) == {"loc", "msg", "type"}

    bad_body = client.put("/api/configs/drafting", json={"name": "", "model": "m"})
    assert bad_body.status_code == 400
    assert set(bad_body.json()["detail"][0]) == {"loc", "msg", "type"}


def test_nodes_select_and_its_rejections(client: TestClient) -> None:
    nodes = client.get("/api/configs/nodes")
    assert nodes.status_code == 200
    body = nodes.json()
    assert [node["node_id"] for node in body["nodes"]] == [
        "chat",
        "narrative",
        "scene_outline",
        "scene_draft",
        "scene_critique",
        "scene_rewrite",
        "judge",
        "probe",
    ]
    assert set(body["nodes"][0]) == {
        "node_id",
        "label",
        "description",
        "default_config_id",
        "config_id",
    }

    client.put(
        "/api/configs/drafting",
        json={"name": "Drafting", "model": "m/d"},
    )
    selected = client.put("/api/configs/nodes/chat", json={"config_id": "drafting"})
    assert selected.status_code == 200
    assert selected.json()["node_id"] == "chat"
    assert selected.json()["config_id"] == "drafting"

    unknown_node = client.put(
        "/api/configs/nodes/no-such-node", json={"config_id": "orchestration"}
    )
    assert unknown_node.status_code == 422
    assert unknown_node.json()["detail"] == "No registered node 'no-such-node'."

    unknown_config = client.put(
        "/api/configs/nodes/chat", json={"config_id": "missing"}
    )
    assert unknown_config.status_code == 422
    assert unknown_config.json()["detail"] == "No config 'missing'."

    bad_body = client.put("/api/configs/nodes/chat", json={"config_id": "NOPE"})
    assert bad_body.status_code == 400
    assert set(bad_body.json()["detail"][0]) == {"loc", "msg", "type"}


def test_export_and_import(client: TestClient) -> None:
    exported = client.get("/api/configs/export")
    assert exported.status_code == 200
    document = exported.json()
    assert set(document) == {"configs", "selections"}
    assert "is_role" not in document["configs"][0]

    imported = client.post("/api/configs/import", json=document)
    assert imported.status_code == 200
    assert set(imported.json()) == {"configs", "selections"}

    rejected = client.post("/api/configs/import", json={"configs": "nope"})
    assert rejected.status_code == 400
    assert set(rejected.json()["detail"][0]) == {"loc", "msg", "type"}

    not_json = client.post(
        "/api/configs/import",
        content=b"{",
        headers={"content-type": "application/json"},
    )
    assert not_json.status_code == 400
    assert set(not_json.json()["detail"][0]) == {"loc", "msg", "type"}


class _BusyConfigStore:
    async def list(self, user_id: str) -> list[object]:
        _ = user_id
        raise StoreBusyError()


def test_a_busy_store_is_503(settings: Settings) -> None:
    app = create_app(settings)
    app.dependency_overrides[get_config_store] = lambda: _BusyConfigStore()
    with TestClient(app) as client:
        response = client.get("/api/configs")
    assert response.status_code == 503
    assert response.json() == {"detail": "The store is busy. Try again shortly."}
