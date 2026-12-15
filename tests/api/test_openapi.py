"""The OpenAPI document lists what each path returns, and nothing else."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_openapi_lists_the_statuses_each_path_returns(client: TestClient) -> None:
    document = client.get("/api/openapi.json").json()
    listed = {
        (method.upper(), path): sorted(operation["responses"])
        for path, operations in document["paths"].items()
        for method, operation in operations.items()
    }
    assert listed == {
        ("GET", "/api/stories"): ["200", "503"],
        ("POST", "/api/stories"): ["201", "503"],
        ("GET", "/api/stories/{story_id}"): ["200", "404", "503"],
        ("GET", "/api/stories/{story_id}/framing"): ["200", "404", "503"],
        ("GET", "/api/stories/{story_id}/records"): ["200", "400", "404", "503"],
        ("GET", "/api/stories/{story_id}/records/{record_id}"): ["200", "404", "503"],
        ("GET", "/api/stories/{story_id}/records/{record_id}/named-by"): [
            "200",
            "404",
            "503",
        ],
        ("GET", "/api/stories/{story_id}/history"): ["200", "400", "404", "503"],
        ("GET", "/api/stories/{story_id}/export"): ["200", "404", "503"],
        ("GET", "/api/stories/{story_id}/event-times"): ["200", "404", "503"],
        ("GET", "/api/stories/{story_id}/in-force"): ["200", "400", "404", "503"],
        ("GET", "/api/stories/{story_id}/in-force-stretches"): [
            "200",
            "400",
            "404",
            "503",
        ],
        ("GET", "/api/stories/{story_id}/statement-times"): ["200", "404", "503"],
        ("DELETE", "/api/stories/{story_id}"): ["204", "404", "409", "503"],
        ("GET", "/api/stories/{story_id}/conversations"): ["200", "400", "404", "503"],
        ("POST", "/api/stories/{story_id}/conversations"): ["201", "400", "404", "503"],
        ("GET", "/api/stories/{story_id}/turns"): ["200", "400", "404", "503"],
        ("POST", "/api/stories/{story_id}/units/{unit_id}/prose"): [
            "201",
            "400",
            "404",
            "409",
            "422",
            "503",
        ],
        ("GET", "/api/conversations/{conversation_id}"): ["200", "404", "503"],
        ("DELETE", "/api/conversations/{conversation_id}"): [
            "204",
            "404",
            "409",
            "503",
        ],
        ("POST", "/api/conversations/{conversation_id}/turns"): [
            "201",
            "400",
            "404",
            "409",
            "422",
            "503",
        ],
        ("GET", "/api/turns/{turn_id}"): ["200", "404", "503"],
        ("GET", "/api/turns/{turn_id}/events"): ["200", "404", "503"],
        ("POST", "/api/turns/{turn_id}/stop"): ["202", "404", "503"],
        ("POST", "/api/stories/{story_id}/commits"): [
            "200",
            "400",
            "404",
            "409",
            "422",
            "503",
        ],
        ("POST", "/api/stories/{story_id}/revert"): [
            "200",
            "400",
            "404",
            "409",
            "422",
            "503",
        ],
        ("POST", "/api/stories/import"): ["201", "400", "422", "503"],
        ("GET", "/api/configs"): ["200", "503"],
        ("GET", "/api/configs/nodes"): ["200", "503"],
        ("PUT", "/api/configs/nodes/{node_id}"): ["200", "400", "422", "503"],
        ("GET", "/api/configs/export"): ["200", "503"],
        ("POST", "/api/configs/import"): ["200", "400", "503"],
        ("GET", "/api/configs/{config_id}"): ["200", "400", "404", "503"],
        ("PUT", "/api/configs/{config_id}"): ["200", "400", "503"],
        ("DELETE", "/api/configs/{config_id}"): ["204", "400", "404", "503"],
        ("GET", "/api/key"): ["200", "503"],
        ("PUT", "/api/key"): ["200", "400", "503"],
        ("DELETE", "/api/key"): ["200", "503"],
        ("GET", "/api/models"): ["200", "400", "503"],
        ("GET", "/api/calls"): ["200", "400", "503"],
        ("GET", "/api/calls/{call_id}"): ["200", "404", "503"],
        ("DELETE", "/api/calls"): ["200", "503"],
        ("GET", "/api/fixtures"): ["200", "503"],
        ("GET", "/api/fixtures/{fixture_id}"): ["200", "404", "503"],
        ("PUT", "/api/fixtures/{fixture_id}"): ["200", "400", "503"],
        ("GET", "/api/sets"): ["200", "503"],
        ("POST", "/api/sets"): ["201", "400", "503"],
        ("PUT", "/api/sets/{set_id}"): ["200", "400", "404", "503"],
        ("DELETE", "/api/sets/{set_id}"): ["204", "404", "503"],
        ("POST", "/api/sets/{set_id}/fixtures"): ["200", "400", "404", "409", "503"],
        ("DELETE", "/api/sets/{set_id}/fixtures/{fixture_id}"): ["200", "404", "503"],
        ("POST", "/api/runs"): ["201", "400", "404", "422", "503"],
        ("GET", "/api/runs"): ["200", "400", "503"],
        ("POST", "/api/runs/batch"): ["201", "400", "404", "409", "422", "503"],
        ("GET", "/api/runs/batch"): ["200", "503"],
        ("GET", "/api/runs/history"): ["200", "503"],
        ("GET", "/api/runs/{eval_id}"): ["200", "404", "503"],
        ("GET", "/api/runs/{eval_id}/export"): ["200", "404", "503"],
        ("POST", "/api/runs/{eval_id}/stop"): ["200", "404", "503"],
        ("POST", "/api/runs/{eval_id}/scores"): ["200", "400", "404", "409", "503"],
        ("GET", "/api/evaluations/base-commit"): ["200", "503"],
        ("GET", "/api/fixtures/{fixture_id}/versions/{version}/comparison"): [
            "200",
            "400",
            "404",
            "503",
        ],
    }
    # The validation response FastAPI adds by itself is the one this API never sends.
    assert "HTTPValidationError" not in document["components"]["schemas"]


def test_a_story_response_requires_every_field_the_service_sends(
    client: TestClient,
) -> None:
    """A field with a default is still in every response.

    The frontend's types are generated from this document. A field it lists as
    optional is one the frontend has to guard for on every read.
    """
    schemas = client.get("/api/openapi.json").json()["components"]["schemas"]
    for name in (
        "StoryView",
        "CommitView",
        "ChangeView",
        "EntityView",
        "PropertyView",
        "AssertionView",
        "EventView",
        "NarrativeUnitView",
        "ArcView",
        "EventTimes",
        "StatementTimes",
        "StatementTime",
        "InForce",
        "InForceStatement",
        "InForceStretch",
        "InForceStretches",
        "UnresolvedComparison",
        "EventTime",
        "EventTimeAt",
        "EventTimeRange",
        "EventTimeAfter",
        "EventTimeBefore",
        "EventTimePoint",
        "UnresolvedTime",
        "CallPage",
        "ModelCallSummary",
        "ToolCallSummary",
        "ModelCallView",
        "ToolCallView",
        "Tokens",
        "PromptMessageView",
        "LoggedToolCallView",
        "CallsDeleted",
    ):
        schema = schemas[name]
        assert sorted(schema["required"]) == sorted(schema["properties"]), name

    story = client.post("/api/stories").json()
    assert set(story) == set(schemas["StoryView"]["properties"])


def _property_description(spec: object) -> str:
    if not isinstance(spec, dict):
        return ""
    description = spec.get("description")
    if isinstance(description, str) and description.strip():
        return description
    return ""


def test_every_field_and_parameter_has_a_description(client: TestClient) -> None:
    """A reader of the OpenAPI document can see what each field means.

    The document is what an agent reads instead of the Story Bible docs, so a
    field with no description is a field that reader cannot use.
    """
    document = client.get("/api/openapi.json").json()
    schemas = document["components"]["schemas"]
    missing: list[str] = []
    for name, schema in schemas.items():
        properties = schema.get("properties") or {}
        for prop, spec in properties.items():
            if not _property_description(spec):
                missing.append(f"{name}.{prop}")
    for path, operations in document["paths"].items():
        for method, operation in operations.items():
            for param in operation.get("parameters") or []:
                if not _property_description(param):
                    missing.append(f"{method.upper()} {path} {param.get('name')}")
    assert missing == []


def test_error_bodies_match_the_models_the_document_names(client: TestClient) -> None:
    schemas = client.get("/api/openapi.json").json()["components"]["schemas"]

    not_found = client.get("/api/stories/story_that_is_not_there")
    assert not_found.status_code == 404
    assert set(not_found.json()) == set(schemas["ErrorDetail"]["properties"])

    rejected = client.post("/api/stories/import", json={"schema_version": "one"})
    assert rejected.status_code == 400
    assert set(rejected.json()) == set(schemas["SchemaErrors"]["properties"])
    entry = rejected.json()["detail"][0]
    assert set(entry) == {"loc", "msg", "type"}
    assert set(schemas["SchemaError"]["required"]) == set(entry)
