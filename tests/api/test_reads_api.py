"""The partial-story reads map a document to a response."""

from __future__ import annotations

from fastapi.testclient import TestClient

from agentic_writing_system.story_bible.in_force import in_force
from agentic_writing_system.story_bible.reads import (
    framing_of,
    named_by,
    read_record,
    records_of_kind,
)
from agentic_writing_system.story_bible.records import StoryDocument, TimestampPoint
from tests.story_bible.examples import valid_document

_DOCUMENT = valid_document().model_dump(mode="json")


def _import(client: TestClient) -> str:
    created = client.post("/api/stories/import", json=_DOCUMENT)
    assert created.status_code == 201
    story_id = created.json()["id"]
    assert isinstance(story_id, str)
    return story_id


def test_framing_records_record_and_named_by(client: TestClient) -> None:
    story_id = _import(client)
    story = client.get(f"/api/stories/{story_id}")
    assert story.status_code == 200
    revision = story.json()["revision"]
    document = StoryDocument.model_validate(_DOCUMENT)

    framing = client.get(f"/api/stories/{story_id}/framing")
    assert framing.status_code == 200
    assert framing.json() == framing_of(document, revision).model_dump(mode="json")

    records = client.get(f"/api/stories/{story_id}/records", params={"kind": "event"})
    assert records.status_code == 200
    assert records.json() == records_of_kind(document, "event").model_dump(mode="json")

    record_revision = next(
        item["revision"]
        for item in story.json()["events"]
        if item["id"] == "event_arrival"
    )
    record = client.get(f"/api/stories/{story_id}/records/event_arrival")
    assert record.status_code == 200
    expected_record = read_record(document, "event_arrival", record_revision)
    assert expected_record is not None
    assert record.json() == expected_record.model_dump(mode="json")

    named = client.get(f"/api/stories/{story_id}/records/unit_act_one/named-by")
    assert named.status_code == 200
    expected_named = named_by(document, "unit_act_one")
    assert expected_named is not None
    assert named.json() == expected_named.model_dump(mode="json")


def test_an_unknown_record_is_not_an_unknown_story(client: TestClient) -> None:
    story_id = _import(client)
    missing = client.get(f"/api/stories/{story_id}/records/event_missing")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Record not found"}
    story = client.get("/api/stories/does-not-exist/records/event_arrival")
    assert story.status_code == 404
    assert story.json() == {"detail": "Story not found"}
    named = client.get(f"/api/stories/{story_id}/records/event_missing/named-by")
    assert named.status_code == 404
    assert named.json() == {"detail": "Record not found"}


def test_records_without_a_kind_is_400(client: TestClient) -> None:
    story_id = _import(client)
    response = client.get(f"/api/stories/{story_id}/records")
    assert response.status_code == 400
    assert set(response.json()["detail"][0]) == {"loc", "msg", "type"}


def test_about_limits_the_statements_and_rejects_another_kind(
    client: TestClient,
) -> None:
    story_id = _import(client)
    document = StoryDocument.model_validate(_DOCUMENT)
    response = client.get(
        f"/api/stories/{story_id}/in-force",
        params={"timestamp": "1847-03-02", "about": "entity_mara"},
    )
    assert response.status_code == 200
    expected = in_force(
        document,
        TimestampPoint(timestamp="1847-03-02"),
        about=["entity_mara"],
    ).model_dump(mode="json")
    assert response.json() == expected
    assert response.json()["statements"][0]["statement"]
    rejected = client.get(
        f"/api/stories/{story_id}/in-force",
        params={"timestamp": "1847-03-02", "about": "arc_mara_leaves"},
    )
    assert rejected.status_code == 400
    entry = rejected.json()["detail"][0]
    assert entry["loc"] == ["query", "about"]
    assert set(entry) == {"loc", "msg", "type"}
