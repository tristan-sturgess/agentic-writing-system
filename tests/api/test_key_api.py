"""The key routes say whether a key is stored, and never return the key."""

from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from agentic_writing_system.settings import Settings

_SECRET = "sk-or-do-not-echo-9f3a"


def test_get_put_and_delete_never_return_the_key(client: TestClient) -> None:
    missing = client.get("/api/key")
    assert missing.status_code == 200
    assert missing.json() == {"set": False}

    stored = client.put("/api/key", json={"key": _SECRET})
    assert stored.status_code == 200
    assert stored.json() == {"set": True}
    assert _SECRET not in stored.text

    again = client.get("/api/key")
    assert again.status_code == 200
    assert again.json() == {"set": True}
    assert _SECRET not in again.text

    cleared = client.delete("/api/key")
    assert cleared.status_code == 200
    assert cleared.json() == {"set": False}
    assert client.get("/api/key").json() == {"set": False}


def test_a_bad_body_does_not_echo_the_key(client: TestClient) -> None:
    extra = client.put("/api/key", json={"key": _SECRET, "extra": True})
    assert extra.status_code == 400
    assert _SECRET not in extra.text
    assert set(extra.json()["detail"][0]) == {"loc", "msg", "type"}

    empty = client.put("/api/key", json={"key": ""})
    assert empty.status_code == 400
    assert set(empty.json()["detail"][0]) == {"loc", "msg", "type"}


def test_whitespace_around_a_key_is_removed_and_a_blank_key_is_rejected(
    client: TestClient, settings: Settings
) -> None:
    blank = client.put("/api/key", json={"key": "  \n"})
    assert blank.status_code == 400
    assert client.get("/api/key").json() == {"set": False}

    pasted = client.put("/api/key", json={"key": f"  {_SECRET}\n"})
    assert pasted.status_code == 200
    with sqlite3.connect(settings.secrets_db_path) as conn:
        assert conn.execute("SELECT key FROM api_keys").fetchall() == [(_SECRET,)]
