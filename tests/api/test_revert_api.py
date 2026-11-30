"""POST /api/stories/{story_id}/revert mapping tests."""

from __future__ import annotations

from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agentic_writing_system.api.app import create_app
from agentic_writing_system.api.stories import get_story_store
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.story_store import CommitSource, StoreBusyError
from agentic_writing_system.stores.users import LOCAL_USER_ID
from agentic_writing_system.story_bible.commit import Committed, commit
from agentic_writing_system.story_bible.records import EntityFields
from agentic_writing_system.story_bible.revert import revert as undo_commits
from agentic_writing_system.story_bible.writes import CreateEntity


def _story_id(client: TestClient) -> str:
    return cast(str, client.post("/api/stories").json()["id"])


def _create_entity(client: TestClient, story_id: str, name: str) -> str:
    created = client.post(
        f"/api/stories/{story_id}/commits",
        json={"writes": [{"op": "create", "kind": "entity", "fields": {"name": name}}]},
    )
    assert created.status_code == 200
    return cast(str, created.json()["created"][0]["id"])


def _history(client: TestClient, story_id: str) -> list[dict[str, Any]]:
    response = client.get(f"/api/stories/{story_id}/history")
    assert response.status_code == 200
    return cast(list[dict[str, Any]], response.json())


def test_revert_returns_the_commit_body(client: TestClient) -> None:
    story_id = _story_id(client)
    entity_id = _create_entity(client, story_id, "Mara")
    create = next(
        record
        for record in _history(client, story_id)
        if any(
            change["record_id"] == entity_id and change["op"] == "create"
            for change in record["changes"]
        )
    )

    response = client.post(
        f"/api/stories/{story_id}/revert",
        json={"commit_ids": [create["commit_id"]]},
    )
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["commit_id"], str)
    assert body["created"] == []
    assert entity_id in body["deleted"]
    assert "revisions" in body


def test_revert_conflict_is_409(client: TestClient) -> None:
    story_id = _story_id(client)
    entity_id = _create_entity(client, story_id, "Mara")
    updated = client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "writes": [
                {
                    "op": "update",
                    "kind": "entity",
                    "id": entity_id,
                    "revision": 1,
                    "fields": {"name": "Lina"},
                }
            ]
        },
    )
    assert updated.status_code == 200
    again = client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "writes": [
                {
                    "op": "update",
                    "kind": "entity",
                    "id": entity_id,
                    "revision": 2,
                    "fields": {"name": "Sera"},
                }
            ]
        },
    )
    assert again.status_code == 200
    first_edit = next(
        record
        for record in _history(client, story_id)
        if any(
            change["after"] is not None and change["after"].get("name") == "Lina"
            for change in record["changes"]
        )
    )

    response = client.post(
        f"/api/stories/{story_id}/revert",
        json={"commit_ids": [first_edit["commit_id"]]},
    )
    assert response.status_code == 409
    row = response.json()["rows"][0]
    assert row["id"] == entity_id
    assert row["fields"]["name"] == "Sera"
    assert row["reason"] == "revision_mismatch"


def test_unknown_commit_is_422(client: TestClient) -> None:
    story_id = _story_id(client)
    response = client.post(
        f"/api/stories/{story_id}/revert",
        json={"commit_ids": ["missing-commit"]},
    )
    assert response.status_code == 422
    problem = response.json()["problems"][0]
    assert problem["code"] == "unknown_commit"
    assert problem["ids"] == ["missing-commit"]


def test_rule_refusal_is_422(client: TestClient) -> None:
    story_id = _story_id(client)
    entity_id = _create_entity(client, story_id, "Mara")
    named = client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "writes": [
                {
                    "op": "create",
                    "kind": "property",
                    "fields": {"entity_id": entity_id, "statement": "Keeps a lantern."},
                }
            ]
        },
    )
    assert named.status_code == 200
    create = next(
        record
        for record in _history(client, story_id)
        if any(
            change["record_id"] == entity_id and change["op"] == "create"
            for change in record["changes"]
        )
    )

    response = client.post(
        f"/api/stories/{story_id}/revert",
        json={"commit_ids": [create["commit_id"]]},
    )
    assert response.status_code == 422
    problem = response.json()["problems"][0]
    assert problem["code"] == "delete_still_named"
    assert problem["referring"]


def test_unknown_story_is_404(client: TestClient) -> None:
    response = client.post(
        "/api/stories/missing-story/revert",
        json={"commit_ids": ["missing-commit"]},
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Story not found"}


def test_empty_commit_ids_is_400(client: TestClient) -> None:
    story_id = _story_id(client)
    response = client.post(
        f"/api/stories/{story_id}/revert",
        json={"commit_ids": []},
    )
    assert response.status_code == 400
    assert response.json()["detail"][0]["loc"][-1] == "commit_ids"


THREAD = "thread-1"
RUN = "run-1"


async def _tool_commits(
    client: TestClient,
    story_id: str,
    names: list[str],
    *,
    thread_id: str = THREAD,
    run_id: str = RUN,
) -> list[str]:
    """Commit ids, oldest first, through the commit path with source tool."""
    store = cast(FastAPI, client.app).state.story_store
    ids: list[str] = []
    for name in names:
        outcome = await commit(
            store,
            LOCAL_USER_ID,
            story_id,
            [CreateEntity(fields=EntityFields(name=name))],
            CommitSource(
                source="tool",
                thread_id=thread_id,
                run_id=run_id,
                tool_call_id=f"call-{name}",
            ),
        )
        assert isinstance(outcome, Committed)
        assert outcome.commit_id is not None
        ids.append(outcome.commit_id)
    return ids


def _names(client: TestClient, story_id: str) -> set[str]:
    story = client.get(f"/api/stories/{story_id}").json()
    return {entity["name"] for entity in story["entities"]}


def _turn(client: TestClient, story_id: str, **turn: str) -> Any:
    body: dict[str, Any] = {"turn": turn}
    return client.post(f"/api/stories/{story_id}/revert", json=body)


def _problem(response: Any, code: str) -> dict[str, Any]:
    assert response.status_code == 422
    body = response.json()
    problem = body["problems"][0]
    assert problem["code"] == code
    assert problem["message"] == body["message"]
    assert problem["record_id"] is None
    assert problem["field"] is None
    assert problem["write_index"] is None
    assert problem["legal_ids"] == []
    assert problem["referring"] == []
    return cast(dict[str, Any], problem)


@pytest.mark.asyncio
async def test_reverting_a_turn_undoes_its_commits_in_one_revert(
    client: TestClient,
) -> None:
    story_id = _story_id(client)
    ids = await _tool_commits(client, story_id, ["Mara", "Lina"])
    await _tool_commits(
        client, story_id, ["Other"], thread_id="thread-other", run_id=RUN
    )

    response = _turn(client, story_id, thread_id=THREAD, run_id=RUN)
    assert response.status_code == 200
    assert _names(client, story_id) == {"Other"}
    revert_id = response.json()["commit_id"]
    recorded = next(
        row for row in _history(client, story_id) if row["commit_id"] == revert_id
    )
    assert recorded["source"] == "revert"
    assert recorded["reverts"] == list(reversed(ids))
    assert recorded["thread_id"] is None
    assert recorded["run_id"] is None


@pytest.mark.asyncio
async def test_reverting_one_commit_then_the_turn_undoes_only_the_rest(
    client: TestClient,
) -> None:
    story_id = _story_id(client)
    first, second, third = await _tool_commits(
        client, story_id, ["Mara", "Lina", "Sera"]
    )
    undone = client.post(
        f"/api/stories/{story_id}/revert",
        json={"commit_ids": [first]},
    )
    assert undone.status_code == 200

    response = _turn(client, story_id, thread_id=THREAD, run_id=RUN)
    assert response.status_code == 200
    revert_id = response.json()["commit_id"]
    recorded = next(
        row for row in _history(client, story_id) if row["commit_id"] == revert_id
    )
    assert recorded["reverts"] == [third, second]


@pytest.mark.asyncio
async def test_reverting_a_turn_twice_is_nothing_to_revert(
    client: TestClient,
) -> None:
    story_id = _story_id(client)
    ids = await _tool_commits(client, story_id, ["Mara", "Lina"])
    assert _turn(client, story_id, thread_id=THREAD, run_id=RUN).status_code == 200
    before = _history(client, story_id)

    response = _turn(client, story_id, thread_id=THREAD, run_id=RUN)
    problem = _problem(response, "nothing_to_revert")
    assert problem["ids"] == list(reversed(ids))
    assert problem["message"] == (
        "Nothing is left to undo for thread thread-1 and run run-1."
    )
    assert _history(client, story_id) == before


def test_unknown_turn_is_422(client: TestClient) -> None:
    story_id = _story_id(client)
    _create_entity(client, story_id, "Mara")
    before = _history(client, story_id)

    response = _turn(client, story_id, thread_id="thread-missing", run_id="run-missing")
    problem = _problem(response, "unknown_turn")
    assert problem["ids"] == []
    assert problem["message"] == (
        "No commits for thread thread-missing and run run-missing in this story."
    )
    assert _history(client, story_id) == before


@pytest.mark.asyncio
async def test_reverting_the_turns_revert_puts_the_turn_back(
    client: TestClient,
) -> None:
    story_id = _story_id(client)
    ids = await _tool_commits(client, story_id, ["Mara", "Lina"])
    first = _turn(client, story_id, thread_id=THREAD, run_id=RUN)
    assert first.status_code == 200
    assert _names(client, story_id) == set()

    restored = client.post(
        f"/api/stories/{story_id}/revert",
        json={"commit_ids": [first.json()["commit_id"]]},
    )
    assert restored.status_code == 200
    assert _names(client, story_id) == {"Mara", "Lina"}

    again = _turn(client, story_id, thread_id=THREAD, run_id=RUN)
    assert again.status_code == 200
    recorded = next(
        row
        for row in _history(client, story_id)
        if row["commit_id"] == again.json()["commit_id"]
    )
    assert recorded["reverts"] == list(reversed(ids))
    assert _names(client, story_id) == set()


def test_a_clients_group_is_reverted_with_an_empty_thread(client: TestClient) -> None:
    story_id = _story_id(client)
    _create_entity(client, story_id, "Kept")
    first = client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "run_id": "piece-1",
            "writes": [{"op": "create", "kind": "entity", "fields": {"name": "One"}}],
        },
    )
    second = client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "run_id": "piece-1",
            "writes": [{"op": "create", "kind": "entity", "fields": {"name": "Two"}}],
        },
    )
    assert first.status_code == 200
    assert second.status_code == 200

    response = client.post(
        f"/api/stories/{story_id}/revert",
        json={"turn": {"run_id": "piece-1"}, "run_id": "marker"},
    )
    assert response.status_code == 200
    assert _names(client, story_id) == {"Kept"}
    recorded = next(
        row
        for row in _history(client, story_id)
        if row["commit_id"] == response.json()["commit_id"]
    )
    assert recorded["source"] == "revert"
    assert recorded["thread_id"] is None
    assert recorded["run_id"] == "marker"
    assert recorded["reverts"] == [
        second.json()["commit_id"],
        first.json()["commit_id"],
    ]


@pytest.mark.asyncio
async def test_a_turn_revert_undoes_a_revert_the_turn_made_and_what_it_undid(
    client: TestClient,
) -> None:
    """The agent took Mara out again in the same turn. She must not come back."""
    story_id = _story_id(client)
    first, second = await _tool_commits(client, story_id, ["Mara", "Lina"])
    store = cast(FastAPI, client.app).state.story_store
    undone = await undo_commits(
        store,
        LOCAL_USER_ID,
        story_id,
        [first],
        RUN,
        thread_id=THREAD,
        tool_call_id="call-revert",
    )
    assert isinstance(undone, Committed)
    assert undone.commit_id is not None

    response = _turn(client, story_id, thread_id=THREAD, run_id=RUN)
    assert response.status_code == 200
    recorded = next(
        row
        for row in _history(client, story_id)
        if row["commit_id"] == response.json()["commit_id"]
    )
    assert recorded["reverts"] == [undone.commit_id, second, first]
    assert _names(client, story_id) == set()


@pytest.mark.asyncio
async def test_a_turn_that_undid_itself_has_nothing_to_revert(
    client: TestClient,
) -> None:
    story_id = _story_id(client)
    (first,) = await _tool_commits(client, story_id, ["Mara"])
    store = cast(FastAPI, client.app).state.story_store
    undone = await undo_commits(
        store, LOCAL_USER_ID, story_id, [first], RUN, thread_id=THREAD
    )
    assert isinstance(undone, Committed)
    before = _history(client, story_id)

    response = _turn(client, story_id, thread_id=THREAD, run_id=RUN)
    problem = _problem(response, "nothing_to_revert")
    assert problem["ids"] == [undone.commit_id, first]
    assert _history(client, story_id) == before


@pytest.mark.asyncio
async def test_a_turn_revert_takes_back_the_turns_revert_of_an_outside_revert(
    client: TestClient,
) -> None:
    """The writer undid Mara mid-turn and the agent put her back.

    Undoing the agent's revert alone leaves the writer's in effect, so Mara is
    gone, and undoing her create as well would find nothing to delete.
    """
    story_id = _story_id(client)
    (first,) = await _tool_commits(client, story_id, ["Mara"])
    by_hand = client.post(
        f"/api/stories/{story_id}/revert", json={"commit_ids": [first]}
    )
    assert by_hand.status_code == 200
    store = cast(FastAPI, client.app).state.story_store
    put_back = await undo_commits(
        store,
        LOCAL_USER_ID,
        story_id,
        [by_hand.json()["commit_id"]],
        RUN,
        thread_id=THREAD,
    )
    assert isinstance(put_back, Committed)
    assert _names(client, story_id) == {"Mara"}

    response = _turn(client, story_id, thread_id=THREAD, run_id=RUN)
    assert response.status_code == 200
    recorded = next(
        row
        for row in _history(client, story_id)
        if row["commit_id"] == response.json()["commit_id"]
    )
    assert recorded["reverts"] == [put_back.commit_id]
    assert _names(client, story_id) == set()


def test_a_turn_revert_stamped_with_the_groups_run_id_does_not_undo_itself(
    client: TestClient,
) -> None:
    """A client's revert can carry the run id of the group it undoes."""
    story_id = _story_id(client)
    made = client.post(
        f"/api/stories/{story_id}/commits",
        json={
            "run_id": "piece-1",
            "writes": [{"op": "create", "kind": "entity", "fields": {"name": "One"}}],
        },
    )
    assert made.status_code == 200
    path = f"/api/stories/{story_id}/revert"
    body = {"turn": {"run_id": "piece-1"}, "run_id": "piece-1"}
    assert client.post(path, json=body).status_code == 200
    assert _names(client, story_id) == set()

    _problem(client.post(path, json=body), "nothing_to_revert")
    assert _names(client, story_id) == set()


def test_both_and_neither_are_400(client: TestClient) -> None:
    story_id = _story_id(client)
    _create_entity(client, story_id, "Mara")
    before = _history(client, story_id)
    path = f"/api/stories/{story_id}/revert"

    neither = client.post(path, json={})
    assert neither.status_code == 400
    assert set(neither.json()["detail"][0]) == {"loc", "msg", "type"}
    assert neither.json()["detail"][0]["msg"] == "Give commit_ids or turn"

    both = client.post(
        path,
        json={"commit_ids": ["any-commit"], "turn": {"run_id": "run-1"}},
    )
    assert both.status_code == 400
    assert both.json()["detail"][0]["msg"] == "Give commit_ids or turn, not both"

    blank = client.post(path, json={"turn": {"run_id": ""}})
    assert blank.status_code == 400
    assert blank.json()["detail"][0]["loc"][-1] == "run_id"
    assert _history(client, story_id) == before


class _BusyStore:
    async def load(self, user_id: str, story_id: str) -> Any:
        _ = user_id, story_id
        raise StoreBusyError()


def test_store_busy_is_503(settings: Settings) -> None:
    app = create_app(settings)
    app.dependency_overrides[get_story_store] = lambda: _BusyStore()
    with TestClient(app) as client:
        response = client.post(
            "/api/stories/any-story/revert",
            json={"commit_ids": ["any-commit"]},
        )
    assert response.status_code == 503
    assert "detail" in response.json()
