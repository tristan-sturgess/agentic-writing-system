"""The call endpoints map a log outcome to a response. The rules are store tests."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from agentic_writing_system.api.app import create_app
from agentic_writing_system.api.calls import encode_before
from agentic_writing_system.call_log.records import (
    LoggedToolCall,
    ModelCallRecord,
    PromptMessage,
    ToolCallRecord,
)
from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.sql_call_log_store import SqlCallLogStore

_MODEL_KEYS = {
    "call_id",
    "kind",
    "status",
    "interrupted",
    "started_at",
    "finished_at",
    "duration_ms",
    "run_id",
    "thread_id",
    "workflow_run_id",
    "story_id",
    "workflow",
    "node_id",
    "config_id",
    "instance_id",
    "error",
    "config_model",
    "model",
    "tokens",
    "requested_tools",
}
_TOOL_KEYS = {
    "call_id",
    "kind",
    "status",
    "interrupted",
    "started_at",
    "finished_at",
    "duration_ms",
    "run_id",
    "thread_id",
    "workflow_run_id",
    "story_id",
    "workflow",
    "node_id",
    "config_id",
    "instance_id",
    "error",
    "parent_call_id",
    "tool_call_id",
    "tool_name",
}
_USAGE = {
    "input_tokens": 11,
    "output_tokens": 7,
    "total_tokens": 18,
    "input_token_details": {"cache_read": 4},
    "output_token_details": {"reasoning": 3},
}
_PROVIDER = {
    "token_usage": {
        "prompt_tokens": 5,
        "completion_tokens": 6,
        "total_tokens": 9,
        "prompt_tokens_details": {"cached_tokens": 2},
        "completion_tokens_details": {"reasoning_tokens": 1},
    }
}


def _app(client: TestClient) -> FastAPI:
    return cast(FastAPI, client.app)


def _store(client: TestClient) -> SqlCallLogStore:
    return cast(SqlCallLogStore, _app(client).state.call_log)


def _model(call_id: str, **updates: object) -> ModelCallRecord:
    fields: dict[str, object] = {
        "call_id": call_id,
        "user_id": "local",
        "status": "success",
        "started_at": "2026-01-01T00:00:00+00:00",
        "finished_at": "2026-01-01T00:00:01+00:00",
    }
    fields.update(updates)
    return ModelCallRecord.model_validate(fields)


def _by_id(page: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = page["calls"]
    assert isinstance(rows, list)
    return {str(row["call_id"]): row for row in rows}


def test_a_page_then_the_next_and_a_bad_before_is_400(client: TestClient) -> None:
    store = _store(client)
    same = "2026-01-02T00:00:00+00:00"
    store.add(_model("a", started_at=same, run_id="run-a"))
    store.add(_model("b", started_at=same, run_id="run-b"))
    store.add(_model("c", started_at="2026-01-03T00:00:00+00:00", run_id="run-c"))
    store.add(_model("hidden", user_id="other", started_at="2026-01-04T00:00:00+00:00"))

    first = client.get("/api/calls", params={"limit": 2})
    assert first.status_code == 200
    body = first.json()
    assert [row["call_id"] for row in body["calls"]] == ["c", "b"]
    cursor = body["next_before"]
    assert isinstance(cursor, str) and cursor != ""

    second = client.get("/api/calls", params={"limit": 2, "before": cursor})
    assert second.status_code == 200
    assert [row["call_id"] for row in second.json()["calls"]] == ["a"]
    assert second.json()["next_before"] is None

    # In form, and naming no row: every stored call is older than it.
    future = encode_before("2099-01-01T00:00:00+00:00", "none")
    opened = client.get("/api/calls", params={"limit": 10, "before": future})
    assert opened.status_code == 200
    assert [row["call_id"] for row in opened.json()["calls"]] == ["c", "b", "a"]

    bad = client.get("/api/calls", params={"before": "not-a-cursor"})
    assert bad.status_code == 400
    assert bad.json() == {"detail": "The before value cannot be read."}
    assert "not-a-cursor" not in bad.text

    for limit in (0, 501):
        rejected = client.get("/api/calls", params={"limit": limit})
        assert rejected.status_code == 400
        detail = rejected.json()["detail"]
        assert isinstance(detail, list)
        assert detail[0]["loc"][-1] == "limit"


def test_filters_narrow_the_page(client: TestClient) -> None:
    store = _store(client)
    store.add(
        _model(
            "model",
            run_id="run-1",
            thread_id="thread-1",
            workflow_run_id="wf-1",
            story_id="story-1",
            workflow="chat",
            node_id="chat",
            config_id="orchestration",
            started_at="2026-01-02T00:00:00+00:00",
        )
    )
    store.add(
        ToolCallRecord(
            call_id="tool",
            user_id="local",
            parent_call_id="model",
            tool_call_id="call_1",
            run_id="run-1",
            thread_id="thread-1",
            story_id="story-1",
            workflow="chat",
            node_id="chat",
            config_id="orchestration",
            started_at="2026-01-02T00:00:02+00:00",
            finished_at="2026-01-02T00:00:03+00:00",
            status="success",
            tool_name="create_entity",
        )
    )
    store.add(_model("other", run_id="run-2", started_at="2026-01-03T00:00:00+00:00"))

    listed = client.get(
        "/api/calls",
        params={"run_id": "run-1", "kind": "tool_call", "parent_call_id": "model"},
    )
    assert listed.status_code == 200
    assert [row["call_id"] for row in listed.json()["calls"]] == ["tool"]
    story = client.get("/api/calls", params={"story_id": "story-1", "node_id": "chat"})
    assert [row["call_id"] for row in story.json()["calls"]] == ["tool", "model"]


def test_another_users_call_and_an_unknown_call_are_404(client: TestClient) -> None:
    _store(client).add(_model("theirs", user_id="someone-else"))
    missing = client.get("/api/calls/theirs")
    unknown = client.get("/api/calls/does-not-exist")
    assert missing.status_code == 404
    assert unknown.status_code == 404
    assert missing.json() == {"detail": "Call not found."}
    assert unknown.json() == missing.json()


def test_interrupted_follows_the_heartbeat(client: TestClient) -> None:
    store = _store(client)
    instance = str(_app(client).state.instance_id)
    store.add(
        _model(
            "live",
            status="running",
            finished_at="",
            duration_ms=None,
            instance_id=instance,
            started_at="2026-06-01T00:00:00+00:00",
        )
    )
    store.add(
        _model(
            "dead",
            status="running",
            finished_at="",
            duration_ms=None,
            instance_id="dead-instance",
            started_at="2026-06-01T00:00:01+00:00",
        )
    )
    store.add(
        _model(
            "done",
            status="success",
            instance_id="dead-instance",
            started_at="2026-06-01T00:00:02+00:00",
        )
    )

    fresh = _by_id(client.get("/api/calls").json())
    assert fresh["live"]["interrupted"] is False
    assert fresh["dead"]["interrupted"] is True
    assert fresh["done"]["interrupted"] is False
    assert client.get("/api/calls/live").json()["interrupted"] is False

    rows = store.heartbeats()
    row = next(item for item in rows if item.instance_id == instance)
    store.beat(
        instance,
        started_at=row.started_at,
        beat_at=datetime.now(UTC) - timedelta(seconds=91),
    )
    aged = client.get("/api/calls/live").json()
    assert aged["status"] == "running"
    assert aged["interrupted"] is True
    assert client.get("/api/calls/done").json()["interrupted"] is False


def test_tokens_come_from_usage_then_from_provider_usage(client: TestClient) -> None:
    store = _store(client)
    store.add(
        _model(
            "from-usage",
            usage=_USAGE,
            response_metadata=_PROVIDER,
            started_at="2026-01-03T00:00:00+00:00",
        )
    )
    store.add(
        _model(
            "from-provider",
            usage=None,
            response_metadata=_PROVIDER,
            started_at="2026-01-02T00:00:00+00:00",
        )
    )
    store.add(_model("from-neither", started_at="2026-01-01T00:00:00+00:00"))

    page = _by_id(client.get("/api/calls").json())
    assert page["from-usage"]["tokens"] == {
        "input": 11,
        "output": 7,
        "reasoning": 3,
        "cached_input": 4,
        "total": 18,
    }
    assert page["from-provider"]["tokens"] == {
        "input": 5,
        "output": 6,
        "reasoning": 1,
        "cached_input": 2,
        "total": 9,
    }
    assert page["from-neither"]["tokens"] is None
    record = client.get("/api/calls/from-provider").json()
    assert record["tokens"] == page["from-provider"]["tokens"]
    assert record["usage"] is None
    assert record["response_metadata"]["token_usage"]["prompt_tokens"] == 5


def test_a_summary_has_no_body_and_a_record_keeps_the_prompt(
    client: TestClient,
) -> None:
    store = _store(client)
    store.add(
        _model(
            "model",
            config_model="custom/draft",
            model="custom/draft",
            response_text="Hello",
            response_tool_calls=[
                LoggedToolCall(name="create_entity", args={"name": "Mara"}, id="call_1")
            ],
            prompt_messages=[
                PromptMessage(role="system", content="Be brief."),
                PromptMessage(
                    role="user", content=[{"type": "text", "text": "Hello <canvas>"}]
                ),
            ],
            started_at="2026-01-01T00:00:00+00:00",
        )
    )
    store.add(
        ToolCallRecord(
            call_id="tool",
            user_id="local",
            parent_call_id="model",
            tool_call_id="call_1",
            started_at="2026-01-01T00:00:02+00:00",
            finished_at="2026-01-01T00:00:03+00:00",
            status="success",
            tool_name="create_entity",
            arguments={"name": "Mara"},
            result={"created": [{"id": "entity_mara"}]},
            duration_ms=4,
        )
    )

    page = _by_id(client.get("/api/calls").json())
    assert set(page["model"]) == _MODEL_KEYS
    assert set(page["tool"]) == _TOOL_KEYS
    assert page["model"]["requested_tools"] == ["create_entity"]
    assert page["tool"]["tool_name"] == "create_entity"
    for row in page.values():
        assert "prompt_messages" not in row
        assert "response_text" not in row
        assert "arguments" not in row
        assert "result" not in row

    record = client.get("/api/calls/model").json()
    assert record["prompt_messages"] == [
        {
            "role": "system",
            "content": "Be brief.",
            "tool_calls": None,
            "name": None,
            "tool_call_id": None,
        },
        {
            "role": "user",
            "content": [{"type": "text", "text": "Hello <canvas>"}],
            "tool_calls": None,
            "name": None,
            "tool_call_id": None,
        },
    ]
    assert record["response_text"] == "Hello"
    assert record["response_tool_calls"] == [
        {"name": "create_entity", "args": {"name": "Mara"}, "id": "call_1"}
    ]
    tool = client.get("/api/calls/tool").json()
    assert tool["arguments"] == {"name": "Mara"}
    assert tool["result"] == {"created": [{"id": "entity_mara"}]}
    assert "tokens" not in tool
    assert tool["interrupted"] is False


def test_clearing_the_log_returns_the_count_and_keeps_a_live_call(
    client: TestClient,
) -> None:
    store = _store(client)
    instance = str(_app(client).state.instance_id)
    store.add(_model("done", started_at="2026-01-02T00:00:00+00:00"))
    store.add(
        _model(
            "live",
            status="running",
            finished_at="",
            duration_ms=None,
            instance_id=instance,
            started_at="2026-01-03T00:00:00+00:00",
        )
    )
    store.add(
        _model(
            "dead",
            status="running",
            finished_at="",
            duration_ms=None,
            instance_id="dead-instance",
            started_at="2026-01-04T00:00:00+00:00",
        )
    )
    store.add(_model("theirs", user_id="someone-else"))

    cleared = client.delete("/api/calls")
    assert cleared.status_code == 200
    assert cleared.json() == {"deleted": 2}
    assert client.get("/api/calls/live").status_code == 200
    assert client.get("/api/calls/live").json()["interrupted"] is False
    assert client.get("/api/calls/done").status_code == 404
    assert client.get("/api/calls/dead").status_code == 404
    assert store.get("someone-else", "theirs") is not None
    assert [row["call_id"] for row in client.get("/api/calls").json()["calls"]] == [
        "live"
    ]


async def test_retention_drops_an_old_heartbeat_and_keeps_the_live_one(
    settings: Settings,
) -> None:
    app = create_app(
        settings,
        heartbeat_interval_seconds=3600.0,
        retention_interval_seconds=0.05,
        shutdown_grace_seconds=0.0,
    )
    async with app.router.lifespan_context(app):
        stale = datetime.now(UTC) - timedelta(days=2)
        await app.state.call_log.abeat("stale", started_at=stale, beat_at=stale)
        gone = False
        for _ in range(40):
            rows = await app.state.call_log.aheartbeats()
            ids = {row.instance_id for row in rows}
            if "stale" not in ids:
                gone = True
                assert app.state.instance_id in ids
                break
            await asyncio.sleep(0.05)
        assert gone
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            assert (await http.get("/api/calls")).status_code == 200
