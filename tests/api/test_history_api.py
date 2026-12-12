"""GET /api/stories/{story_id}/history mapping tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agentic_writing_system.stores.story_store import CommitSource
from agentic_writing_system.stores.users import LOCAL_USER_ID
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.records import EntityFields
from agentic_writing_system.story_bible.writes import CreateEntity

SAMPLE_PATH = Path(__file__).resolve().parents[2] / "samples" / "sample_story.json"
ELIN = "entity_elin_voss"


def test_history_after_import_and_commit_is_newest_first(client: TestClient) -> None:
    sample = cast(dict[str, Any], json.loads(SAMPLE_PATH.read_text(encoding="utf-8")))
    imported = client.post("/api/stories/import", json=sample)
    assert imported.status_code == 201
    story_id = imported.json()["id"]
    story = client.get(f"/api/stories/{story_id}").json()
    revision = next(row["revision"] for row in story["entities"] if row["id"] == ELIN)

    committed = client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "writes": [
                {
                    "op": "update",
                    "kind": "entity",
                    "id": ELIN,
                    "revision": revision,
                    "fields": {"name": "Mara"},
                }
            ]
        },
    )
    assert committed.status_code == 200

    response = client.get(f"/api/stories/{story_id}/history")
    assert response.status_code == 200
    records = response.json()
    assert len(records) == 2
    newest, oldest = records
    assert newest["source"] == "user"
    assert oldest["source"] == "import"
    assert newest["committed_at"] >= oldest["committed_at"]
    assert "user_id" not in newest
    assert "story_id" not in newest

    updated = next(
        change for change in newest["changes"] if change["record_id"] == ELIN
    )
    assert updated["op"] == "update"
    assert updated["kind"] == "entity"
    assert updated["before"]["name"] == "Elin Voss"
    assert updated["after"]["name"] == "Mara"
    assert updated["after"]["notes"] == updated["before"]["notes"]

    created = next(
        change for change in oldest["changes"] if change["record_id"] == ELIN
    )
    assert created["op"] == "create"
    assert created["before"] is None
    assert created["after"]["name"] == "Elin Voss"


def test_history_unknown_story_is_404(client: TestClient) -> None:
    response = client.get("/api/stories/missing/history")
    assert response.status_code == 404
    assert response.json() == {"detail": "Story not found"}


def _schema_error(response: Any) -> dict[str, Any]:
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail
    error = detail[0]
    assert set(error) == {"loc", "msg", "type"}
    return cast(dict[str, Any], error)


@pytest.mark.asyncio
async def test_history_filters_narrow_the_list(client: TestClient) -> None:
    story_id = client.post("/api/stories").json()["id"]
    hand = client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "writes": [{"op": "create", "kind": "entity", "fields": {"name": "Mara"}}]
        },
    )
    assert hand.status_code == 200
    piece = client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "run_id": "piece-1",
            "writes": [{"op": "create", "kind": "entity", "fields": {"name": "Lina"}}],
        },
    )
    assert piece.status_code == 200
    other = client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "run_id": "piece-2",
            "writes": [{"op": "create", "kind": "entity", "fields": {"name": "Sera"}}],
        },
    )
    assert other.status_code == 200
    store = cast(FastAPI, client.app).state.story_store
    tooled = await commit(
        store,
        LOCAL_USER_ID,
        story_id,
        [CreateEntity(fields=EntityFields(name="Tool"))],
        CommitSource(
            source="tool",
            thread_id="thread-1",
            run_id="piece-1",
            tool_call_id="call-1",
        ),
    )
    assert isinstance(tooled, Committed)

    def read(**params: str | list[str]) -> list[dict[str, Any]]:
        response = client.get(f"/api/stories/{story_id}/history", params=params)
        assert response.status_code == 200
        return cast(list[dict[str, Any]], response.json())

    by_source = read(source=["user", "api"])
    assert [row["source"] for row in by_source] == ["api", "api", "user"]
    one_group = read(thread_id="", run_id="piece-1")
    assert [row["commit_id"] for row in one_group] == [piece.json()["commit_id"]]
    one_turn = read(source="tool", thread_id="thread-1", run_id="piece-1")
    assert [row["commit_id"] for row in one_turn] == [tooled.commit_id]

    newest = read()[0]["committed_at"]
    oldest = read()[-1]["committed_at"]
    at_or_after = read(**{"from": newest})
    assert all(row["committed_at"] >= newest for row in at_or_after)
    assert any(row["committed_at"] == newest for row in at_or_after)
    before = read(**{"to": newest})
    assert all(row["committed_at"] < newest for row in before)
    if oldest != newest:
        window = read(**{"from": oldest, "to": newest})
        assert window
        assert all(oldest <= row["committed_at"] < newest for row in window)


def test_history_rejects_a_bad_source_or_timestamp(client: TestClient) -> None:
    story_id = client.post("/api/stories").json()["id"]
    path = f"/api/stories/{story_id}/history"

    source = _schema_error(client.get(path, params={"source": "nope"}))
    assert "source" in source["loc"]

    missing_zone = _schema_error(
        client.get(path, params={"from": "2026-01-01T00:00:00"})
    )
    assert "from" in missing_zone["loc"]
    assert "time zone" in missing_zone["msg"]

    not_a_time = _schema_error(client.get(path, params={"to": "yesterday"}))
    assert "to" in not_a_time["loc"]
