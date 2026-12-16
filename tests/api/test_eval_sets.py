"""Sets, batches, export, and history. No test calls a provider."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage

from agentic_writing_system.api.app import create_app
from agentic_writing_system.evaluations.base_commit import service_base_commit
from agentic_writing_system.evaluations.models import (
    Check,
    ProbeResult,
    Run,
    Score,
    ToolSummary,
    Usage,
    UsageStep,
)
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.users import LOCAL_USER_ID
from agentic_writing_system.story_bible.records import StoryDocument
from tests.agents.fakes import ScriptedChatModel
from tests.api.test_chat_api import WaitingModel

_CHAT = {
    "workflow": "chat",
    "judge_targets": [],
    "messages": ["Hello."],
    "expectations": [],
    "probes": [],
}


def test_sets_keep_fixtures_when_members_and_the_set_go(
    client: TestClient,
) -> None:
    assert (
        client.put("/api/fixtures/alpha", json={**_CHAT, "title": "Alpha"}).status_code
        == 200
    )
    assert (
        client.put("/api/fixtures/beta", json={**_CHAT, "title": "Beta"}).status_code
        == 200
    )
    created = client.post("/api/sets", json={"title": "Morning", "note": "short"})
    assert created.status_code == 201
    set_id = created.json()["set_id"]
    added = client.post(f"/api/sets/{set_id}/fixtures", json={"fixture_id": "alpha"})
    assert added.status_code == 200
    added = client.post(f"/api/sets/{set_id}/fixtures", json={"fixture_id": "beta"})
    assert added.status_code == 200
    assert [member["fixture_id"] for member in added.json()["members"]] == [
        "alpha",
        "beta",
    ]
    duplicate = client.post(f"/api/sets/{set_id}/fixtures", json={"fixture_id": "beta"})
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "This fixture is already in the set."
    missing = client.post(f"/api/sets/{set_id}/fixtures", json={"fixture_id": "nope"})
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Fixture not found"}
    absent = client.post("/api/sets/no-such/fixtures", json={"fixture_id": "alpha"})
    assert absent.status_code == 404
    assert absent.json() == {"detail": "Set not found"}

    removed = client.delete(f"/api/sets/{set_id}/fixtures/alpha")
    assert removed.status_code == 200
    assert removed.json()["members"] == [{"fixture_id": "beta", "position": 0}]
    assert client.get("/api/fixtures/alpha").status_code == 200
    not_member = client.delete(f"/api/sets/{set_id}/fixtures/alpha")
    assert not_member.status_code == 404

    renamed = client.put(
        f"/api/sets/{set_id}", json={"title": "Night", "note": "later"}
    )
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Night"
    assert renamed.json()["note"] == "later"
    cleared = client.put(f"/api/sets/{set_id}", json={"title": "Night"})
    assert cleared.status_code == 200
    assert cleared.json()["note"] == ""

    assert client.delete(f"/api/sets/{set_id}").status_code == 204
    assert client.get("/api/fixtures/beta").status_code == 200
    listed = client.get("/api/sets")
    assert listed.status_code == 200
    assert listed.json()["sets"] == []
    assert client.delete("/api/sets/no-such").status_code == 404
    assert client.put("/api/sets/no-such", json={"title": "X"}).status_code == 404


def test_an_empty_launch_is_refused(client: TestClient) -> None:
    created = client.post("/api/sets", json={"title": "Empty"})
    assert created.status_code == 201
    refused = client.post("/api/runs/batch", json={"set_id": created.json()["set_id"]})
    assert refused.status_code == 422
    assert refused.json()["detail"] == "This set has no fixtures."
    none = client.post("/api/runs/batch", json={})
    assert none.status_code == 422
    assert none.json()["detail"] == "There are no fixtures to run."
    assert client.get("/api/runs/batch").json() is None
    assert client.get("/api/runs/history").json() == {"points": []}


def test_a_single_run_stores_the_comment_and_an_empty_batch(
    settings: Settings,
) -> None:
    model = ScriptedChatModel([AIMessage(content="done")] * 4)
    app = create_app(
        settings,
        chat_model_factory=lambda _config, _key: model,
        retry_initial_delay=0.0,
    )
    with TestClient(app) as client:
        assert client.put("/api/key", json={"key": "sk-test"}).status_code == 200
        assert (
            client.put(
                "/api/fixtures/named", json={**_CHAT, "title": "Named"}
            ).status_code
            == 200
        )
        launched = client.post(
            "/api/runs",
            json={
                "fixture_id": "named",
                "fixture_version": 1,
                "workflow": "chat",
                "comment": "uncommitted",
                "base_commit": "abc123",
            },
        )
        assert launched.status_code == 201
        assert launched.json()["comment"] == "uncommitted"
        assert launched.json()["base_commit"] == "abc123"
        assert launched.json()["batch_id"] == ""
        finished = _wait(client, launched.json()["eval_id"])
    assert finished["status"] == "success"
    assert finished["comment"] == "uncommitted"
    assert finished["base_commit"] == "abc123"
    assert finished["batch_id"] == ""


def test_base_commit_is_head_and_a_git_failure_is_empty(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    found = client.get("/api/evaluations/base-commit")
    assert found.status_code == 200
    assert found.json() == {"base_commit": service_base_commit()}
    assert service_base_commit(tmp_path) == ""
    monkeypatch.setattr(
        "agentic_writing_system.api.evals.service_base_commit",
        lambda: "",
    )
    failed = client.get("/api/evaluations/base-commit")
    assert failed.status_code == 200
    assert failed.json() == {"base_commit": ""}


@pytest.mark.asyncio
async def test_export_omits_the_bible_and_history_reads_medians(
    settings: Settings,
) -> None:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        store = app.state.eval_store
        bible = StoryDocument(title="SECRET-BIBLE")
        priced = _stored_run("priced", cost=1.25, bible=bible)
        await store.start_run(priced)
        await store.finish_run(
            LOCAL_USER_ID,
            "priced",
            status="success",
            bible_after=bible,
            workflow_call_ids=[],
            usage=priced.usage,
            price_snapshot=[],
            tool_summary=ToolSummary(tool_calls=2, errors=1),
            checks=[
                Check(check_id="c1", name="tool_calls", status="pass"),
                Check(check_id="c2", name="entity_named:Mara", status="fail"),
            ],
        )
        await store.add_probes(
            LOCAL_USER_ID,
            "priced",
            [
                ProbeResult(
                    probe_id="p1",
                    name="three_characters",
                    status="pass",
                    config_id="structure",
                    model="probe-model",
                )
            ],
        )
        await store.add_score(
            LOCAL_USER_ID,
            "priced",
            _judge("s1", "instruction_adherence", 2, "judge-a", "Mara is named."),
        )
        await store.add_score(
            LOCAL_USER_ID,
            "priced",
            _judge("s2", "instruction_adherence", 4, "judge-b", "The cast is thin."),
        )
        await store.add_score(
            LOCAL_USER_ID,
            "priced",
            _judge("s3", "coherence", 5, "judge-a", "The order holds."),
        )
        await store.add_score(
            LOCAL_USER_ID,
            "priced",
            Score(
                score_id="s4",
                target="bible",
                dimension="internal_consistency",
                rubric_id="bible",
                rubric_version="1",
                value=None,
                source="judge",
                judge_model="judge-a",
            ),
        )
        await store.add_score(
            LOCAL_USER_ID,
            "priced",
            Score(
                score_id="s5",
                target="bible",
                dimension="relevance_and_usefulness",
                rubric_id="bible",
                rubric_version="1",
                value=1,
                source="human",
                note="I declined the inventions.",
            ),
        )
        unpriced = _stored_run("unpriced", cost=None, bible=StoryDocument())
        await store.start_run(unpriced)
        await store.finish_run(
            LOCAL_USER_ID,
            "unpriced",
            status="error",
            bible_after=StoryDocument(),
            workflow_call_ids=[],
            usage=unpriced.usage,
            price_snapshot=[],
            tool_summary=None,
            checks=[],
            error="boom",
        )
        running = _stored_run("still-going", cost=0, bible=StoryDocument())
        await store.start_run(running)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            exported = await http.get("/api/runs/priced/export")
            history = await http.get("/api/runs/history")
            filtered = await http.get(
                "/api/runs/history", params={"fixture_id": "named-cast"}
            )
            other = await http.get("/api/runs/no-such/export")

    assert exported.status_code == 200
    assert "attachment" in exported.headers["content-disposition"]
    assert exported.headers["content-disposition"].endswith(
        'filename="eval-priced.json"'
    )
    raw = exported.text
    assert "SECRET-BIBLE" not in raw
    assert "SECRET-MESSAGE" not in raw
    body = exported.json()
    assert "bible_before" not in body
    assert "bible_after" not in body
    assert "fixture_messages" not in body
    assert "starting_document" not in body
    assert body["fixture_id"] == "named-cast"
    assert body["fixture_version"] == 1
    assert body["comment"] == "the note"
    assert body["base_commit"] == "abc123"
    assert {check["name"] for check in body["checks"]} == {
        "tool_calls",
        "entity_named:Mara",
    }
    notes = {score["note"] for score in body["scores"]}
    assert "Mara is named." in notes
    assert body["tool_summary"]["tool_calls"] == 2
    assert body["usage"]["writer"]["total"]["cost_usd"] == 1.25
    assert body["usage"]["probe"] is None
    assert body["usage"]["judge"] is None
    assert body["probes"][0]["name"] == "three_characters"
    assert other.status_code == 404

    points = {point["eval_id"]: point for point in history.json()["points"]}
    assert "still-going" not in points
    assert set(points) == {"priced", "unpriced"}
    priced_point = points["priced"]
    assert priced_point["checks_passed"] == 1
    assert priced_point["checks_total"] == 2
    assert priced_point["cost_usd"] == 1.25
    assert priced_point["fixture_id"] == "named-cast"
    by_dimension = {
        item["dimension"]: item["median"] for item in priced_point["dimensions"]
    }
    assert by_dimension["instruction_adherence"] == 3
    assert by_dimension["coherence"] == 5
    assert "internal_consistency" not in by_dimension
    assert "relevance_and_usefulness" not in by_dimension
    assert points["unpriced"]["cost_usd"] is None
    assert points["unpriced"]["checks_total"] == 0
    assert [point["eval_id"] for point in filtered.json()["points"]] == ["priced"]


@pytest.mark.asyncio
async def test_a_batch_runs_fixtures_one_at_a_time_and_uses_the_latest_version(
    settings: Settings,
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    model = WaitingModel([AIMessage(content="done")] * 8, entered, release)
    app = create_app(
        settings,
        chat_model_factory=lambda _config, _key: model,
        retry_initial_delay=0.0,
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test", timeout=30
        ) as http:
            assert (
                await http.put("/api/key", json={"key": "sk-test"})
            ).status_code == 200
            assert (
                await http.put("/api/fixtures/zeta", json={**_CHAT, "title": "Zeta"})
            ).status_code == 200
            assert (
                await http.put("/api/fixtures/alpha", json={**_CHAT, "title": "Alpha"})
            ).status_code == 200
            created = await http.post("/api/sets", json={"title": "Pair"})
            set_id = created.json()["set_id"]
            await http.post(f"/api/sets/{set_id}/fixtures", json={"fixture_id": "zeta"})
            await http.post(
                f"/api/sets/{set_id}/fixtures", json={"fixture_id": "alpha"}
            )
            launched = await http.post(
                "/api/runs/batch",
                json={
                    "set_id": set_id,
                    "comment": "ship it",
                    "base_commit": "deadbeef",
                },
            )
            assert launched.status_code == 201
            batch = launched.json()
            assert batch["fixture_ids"] == ["zeta", "alpha"]
            assert batch["set_id"] == set_id
            assert batch["next_index"] == 0
            assert batch["running_fixture_id"] == "zeta"
            assert batch["waiting_fixture_ids"] == ["alpha"]
            assert batch["comment"] == "ship it"
            assert batch["base_commit"] == "deadbeef"
            await asyncio.wait_for(entered.wait(), timeout=5)
            while_running = await http.get("/api/runs")
            assert [row["fixture_id"] for row in while_running.json()["runs"]] == [
                "zeta"
            ]
            current = (await http.get("/api/runs/batch")).json()
            assert current["running_fixture_id"] == "zeta"
            assert current["waiting_fixture_ids"] == ["alpha"]
            second = await http.post("/api/runs/batch", json={"set_id": set_id})
            assert second.status_code == 409
            assert second.json()["detail"] == "A batch is already running."
            revised = await http.put(
                "/api/fixtures/alpha", json={**_CHAT, "title": "Alpha revised"}
            )
            assert revised.json()["versions"][0]["version"] == 2
            release.set()
            rows = await _finished_runs(http, 2)

    by_fixture = {row["fixture_id"]: row for row in rows}
    assert set(by_fixture) == {"zeta", "alpha"}
    assert by_fixture["zeta"]["status"] == "success"
    assert by_fixture["zeta"]["fixture_version"] == 1
    assert by_fixture["alpha"]["fixture_version"] == 2
    assert by_fixture["zeta"]["comment"] == "ship it"
    assert by_fixture["alpha"]["base_commit"] == "deadbeef"
    assert by_fixture["zeta"]["batch_id"] == batch["batch_id"]
    assert by_fixture["alpha"]["batch_id"] == batch["batch_id"]
    assert _at(by_fixture["alpha"]["started_at"]) >= _at(
        by_fixture["zeta"]["finished_at"]
    )
    stored = await app.state.eval_store.get_batch(LOCAL_USER_ID, batch["batch_id"])
    assert stored is not None
    assert stored.status == "finished"
    assert stored.next_index == 2


@pytest.mark.asyncio
async def test_an_error_starts_the_next_fixture_and_a_stop_does_not(
    settings: Settings,
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    model = _HoldFirst(
        [RuntimeError("nope"), AIMessage(content="done"), AIMessage(content="done")],
        entered,
        release,
    )
    app = create_app(
        settings,
        chat_model_factory=lambda _config, _key: model,
        retry_initial_delay=0.0,
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test", timeout=30
        ) as http:
            assert (
                await http.put("/api/key", json={"key": "sk-test"})
            ).status_code == 200
            assert (
                await http.put("/api/fixtures/first", json={**_CHAT, "title": "First"})
            ).status_code == 200
            assert (
                await http.put(
                    "/api/fixtures/second", json={**_CHAT, "title": "Second"}
                )
            ).status_code == 200
            launched = await http.post(
                "/api/runs/batch",
                json={"comment": "errs", "base_commit": "c0ffee"},
            )
            assert launched.status_code == 201
            assert launched.json()["set_id"] == ""
            assert launched.json()["fixture_ids"] == ["first", "second"]
            await asyncio.wait_for(entered.wait(), timeout=5)
            assert [
                row["fixture_id"]
                for row in (await http.get("/api/runs")).json()["runs"]
            ] == ["first"]
            release.set()
            rows = await _finished_runs(http, 2)

    by_fixture = {row["fixture_id"]: row for row in rows}
    assert by_fixture["first"]["status"] == "error"
    assert by_fixture["second"]["status"] == "success"
    assert _at(by_fixture["second"]["started_at"]) >= _at(
        by_fixture["first"]["finished_at"]
    )
    assert by_fixture["first"]["batch_id"] == launched.json()["batch_id"]
    assert by_fixture["second"]["comment"] == "errs"


@pytest.mark.asyncio
async def test_stopping_a_batch_does_not_start_the_next_fixture(
    settings: Settings,
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    model = WaitingModel([AIMessage(content="done")] * 16, entered, release)
    app = create_app(
        settings,
        chat_model_factory=lambda _config, _key: model,
        retry_initial_delay=0.0,
    )
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test", timeout=30
        ) as http:
            assert (
                await http.put("/api/key", json={"key": "sk-test"})
            ).status_code == 200
            for name in ("scene-conflict", "scene-conversation"):
                created = await http.put(
                    f"/api/fixtures/{name}", json=_fixture_file(name)
                )
                assert created.status_code == 200
            made = await http.post("/api/sets", json={"title": "Scenes"})
            set_id = made.json()["set_id"]
            await http.post(
                f"/api/sets/{set_id}/fixtures", json={"fixture_id": "scene-conflict"}
            )
            await http.post(
                f"/api/sets/{set_id}/fixtures",
                json={"fixture_id": "scene-conversation"},
            )
            launched = await http.post("/api/runs/batch", json={"set_id": set_id})
            assert launched.status_code == 201
            await asyncio.wait_for(entered.wait(), timeout=5)
            running = (await http.get("/api/runs")).json()["runs"]
            assert [row["fixture_id"] for row in running] == ["scene-conflict"]
            stopped = await http.post(f"/api/runs/{running[0]['eval_id']}/stop")
            assert stopped.status_code == 200
            release.set()
            finished = await _wait_async(http, running[0]["eval_id"])
            rows = (await http.get("/api/runs")).json()["runs"]
            batch = await app.state.eval_store.get_batch(
                LOCAL_USER_ID, launched.json()["batch_id"]
            )

    assert finished["status"] == "cancelled"
    assert [row["fixture_id"] for row in rows] == ["scene-conflict"]
    assert batch is not None
    assert batch.status == "cancelled"
    assert batch.next_index == 0


@pytest.mark.asyncio
async def test_an_interrupted_batch_does_not_block_the_next_launch(
    settings: Settings,
) -> None:
    model = ScriptedChatModel([AIMessage(content="done")] * 4)
    app = create_app(
        settings,
        chat_model_factory=lambda _config, _key: model,
        retry_initial_delay=0.0,
    )
    async with app.router.lifespan_context(app):
        dead = await app.state.eval_store.start_batch(
            LOCAL_USER_ID,
            fixture_ids=["ghost"],
            set_id="",
            comment="",
            base_commit="",
            config_id="",
            judge_config_ids=[],
            probe_config_ids=[],
            instance_id="dead-instance",
            live_instance_ids=frozenset(),
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test", timeout=30
        ) as http:
            assert (await http.get("/api/runs/batch")).json() is None
            assert (
                await http.put("/api/key", json={"key": "sk-test"})
            ).status_code == 200
            assert (
                await http.put("/api/fixtures/b-one", json={**_CHAT, "title": "B"})
            ).status_code == 200
            assert (
                await http.put("/api/fixtures/a-one", json={**_CHAT, "title": "A"})
            ).status_code == 200
            launched = await http.post(
                "/api/runs/batch", json={"comment": "all", "base_commit": "head"}
            )
            assert launched.status_code == 201
            assert launched.json()["set_id"] == ""
            assert launched.json()["fixture_ids"] == ["a-one", "b-one"]
            rows = await _finished_runs(http, 2)
            assert sorted(row["status"] for row in rows) == ["success", "success"]
            cleared = False
            for _ in range(40):
                if (await http.get("/api/runs/batch")).json() is None:
                    cleared = True
                    break
                await asyncio.sleep(0.05)
            assert cleared
        still = await app.state.eval_store.get_batch(LOCAL_USER_ID, dead.batch_id)
    assert still is not None
    assert still.status == "running"


class _HoldFirst(ScriptedChatModel):
    """Blocks inside the first model call, then follows the script."""

    def __init__(
        self,
        steps: list[AIMessage | Exception],
        entered: asyncio.Event,
        release: asyncio.Event,
    ) -> None:
        super().__init__(steps)
        self._entered = entered
        self._release = release
        self._held = False

    async def _gate(self) -> None:
        if self._held:
            return
        self._held = True
        self._entered.set()
        await self._release.wait()

    async def _agenerate(
        self,
        messages: list[Any],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Any:
        await self._gate()
        return await super()._agenerate(messages, stop, run_manager, **kwargs)

    async def _astream(
        self,
        messages: list[Any],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> AsyncIterator[Any]:
        await self._gate()
        async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
            yield chunk


def _stored_run(eval_id: str, *, cost: float | None, bible: StoryDocument) -> Run:
    return Run(
        eval_id=eval_id,
        user_id=LOCAL_USER_ID,
        status="running",
        fixture_id="named-cast" if eval_id == "priced" else "other-fixture",
        fixture_version=1,
        fixture_messages=["SECRET-MESSAGE"],
        workflow="chat",
        workflow_version="1",
        base_prompt_hash="abc",
        config_id="orchestration",
        model="writer",
        prefix_hash="def",
        story_id=f"story-{eval_id}",
        thread_id=f"thread-{eval_id}",
        workflow_run_id=f"wf-{eval_id}",
        bible_before=bible,
        instance_id="instance-1",
        started_at=datetime(2026, 12, 12, tzinfo=UTC),
        comment="the note",
        base_commit="abc123",
        usage=Usage(
            total=UsageStep(node_id="total", call_count=1, cost_usd=cost),
        ),
    )


def _judge(score_id: str, dimension: str, value: int, model: str, note: str) -> Score:
    return Score(
        score_id=score_id,
        target="bible",
        dimension=dimension,
        rubric_id="bible",
        rubric_version="1",
        value=value,
        source="judge",
        note=note,
        judge_model=model,
    )


def _fixture_file(name: str) -> dict[str, Any]:
    path = Path(__file__).parents[2] / "samples" / "evals" / f"{name}.json"
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _at(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _wait(client: TestClient, eval_id: str) -> dict[str, Any]:
    last: dict[str, Any] = {}
    for _ in range(200):
        response = client.get(f"/api/runs/{eval_id}")
        assert response.status_code == 200
        last = response.json()
        if last["status"] != "running":
            return last
        time.sleep(0.05)
    return last


async def _wait_async(http: AsyncClient, eval_id: str) -> dict[str, Any]:
    last: dict[str, Any] = {}
    for _ in range(200):
        response = await http.get(f"/api/runs/{eval_id}")
        assert response.status_code == 200
        last = response.json()
        if last["status"] != "running":
            return last
        await asyncio.sleep(0.05)
    return last


async def _finished_runs(http: AsyncClient, count: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for _ in range(200):
        response = await http.get("/api/runs")
        assert response.status_code == 200
        rows = response.json()["runs"]
        if len(rows) >= count and all(row["status"] != "running" for row in rows):
            return rows
        await asyncio.sleep(0.05)
    return rows
