"""GET /models uses the catalog transport and never the network."""

from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from agentic_writing_system.api.app import create_app
from agentic_writing_system.model_configuration.catalog import CATALOG_URL
from agentic_writing_system.settings import Settings


def test_models_are_cached_refreshed_and_kept_when_a_fetch_fails(
    settings: Settings,
) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if len(seen) == 1:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "z/last", "name": "Zed", "pricing": {"prompt": "0"}},
                        {"id": "a/first", "name": "Alpha"},
                    ]
                },
            )
        if len(seen) == 2:
            return httpx.Response(
                200, json={"data": [{"id": "b/beta", "name": "Beta"}]}
            )
        return httpx.Response(503, json={"error": "down"})

    app = create_app(settings, catalog_transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        first = client.get("/api/models")
        assert first.status_code == 200
        assert [model["name"] for model in first.json()["models"]] == ["Alpha", "Zed"]
        assert first.json()["fetched_at"]

        cached = client.get("/api/models")
        assert cached.status_code == 200
        assert cached.json() == first.json()
        assert len(seen) == 1

        refreshed = client.get("/api/models", params={"refresh": "true"})
        assert refreshed.status_code == 200
        assert [model["name"] for model in refreshed.json()["models"]] == ["Beta"]
        assert len(seen) == 2

        failed = client.get("/api/models", params={"refresh": "true"})
        assert failed.status_code == 503
        assert failed.json() == {"detail": "The model catalog is unavailable."}
        assert len(seen) == 3

        survived = client.get("/api/models")
        assert survived.status_code == 200
        assert survived.json()["models"] == refreshed.json()["models"]
        assert survived.json()["fetched_at"] == refreshed.json()["fetched_at"]
        assert len(seen) == 3

    assert seen == [CATALOG_URL, CATALOG_URL, CATALOG_URL]


def test_a_bad_refresh_query_is_400(settings: Settings) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": []})

    app = create_app(settings, catalog_transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        response = client.get("/api/models", params={"refresh": "maybe"})
    assert response.status_code == 400
    assert set(response.json()["detail"][0]) == {"loc", "msg", "type"}


def test_the_first_fetch_failing_is_503(settings: Settings) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "down"})

    app = create_app(settings, catalog_transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        response = client.get("/api/models")
    assert response.status_code == 503
    assert response.json() == {"detail": "The model catalog is unavailable."}
