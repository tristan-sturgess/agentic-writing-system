"""Each database file keeps only its own migration line."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from agentic_writing_system.settings import Settings
from agentic_writing_system.stores.migrate import run_migrations, upgrade_database

_APP_TABLES = {
    "alembic_version",
    "users",
    "stories",
    "records",
    "commits",
    "config_documents",
    "conversations",
    "turns",
    "fixtures",
    "runs",
    "eval_sets",
    "eval_set_members",
    "eval_batches",
}
_SECRETS_TABLES = {"alembic_version", "api_keys"}
_CALL_LOG_TABLES = {"alembic_version", "calls", "heartbeats"}


def _tables(path: Path) -> set[str]:
    with sqlite3.connect(path) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    # sqlite_sequence is SQLite's own table for AUTOINCREMENT columns.
    return {str(row[0]) for row in rows} - {"sqlite_sequence"}


def _versions(path: Path) -> set[str]:
    with sqlite3.connect(path) as conn:
        rows = conn.execute("SELECT version_num FROM alembic_version").fetchall()
    return {str(row[0]) for row in rows}


def test_each_database_file_has_only_its_own_tables(settings: Settings) -> None:
    run_migrations(settings)
    assert _tables(settings.app_db_path) == _APP_TABLES
    assert _versions(settings.app_db_path) == {"0009_eval_scene_configs"}
    assert _tables(settings.secrets_db_path) == _SECRETS_TABLES
    assert _versions(settings.secrets_db_path) == {"secrets_0001_api_keys"}
    assert _tables(settings.call_log_db_path) == _CALL_LOG_TABLES
    assert _versions(settings.call_log_db_path) == {"call_log_0002_heartbeats"}
    with sqlite3.connect(settings.call_log_db_path) as conn:
        indexes = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'index' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    assert {str(row[0]) for row in indexes} == {"ix_calls_user_started"}


def test_an_app_database_stamped_at_0001_upgrades(settings: Settings) -> None:
    settings.data_dir.mkdir(parents=True)
    upgrade_database(settings.app_db_path, "0001_story_store")
    assert _versions(settings.app_db_path) == {"0001_story_store"}
    assert "config_documents" not in _tables(settings.app_db_path)
    with sqlite3.connect(settings.app_db_path) as conn:
        conn.execute(
            "INSERT INTO users (user_id, created_at) VALUES (?, ?)",
            ("local", "2026-01-01 00:00:00"),
        )
        conn.commit()

    run_migrations(settings)

    assert _versions(settings.app_db_path) == {"0009_eval_scene_configs"}
    assert "config_documents" in _tables(settings.app_db_path)
    assert "conversations" in _tables(settings.app_db_path)
    assert "turns" in _tables(settings.app_db_path)
    assert "fixtures" in _tables(settings.app_db_path)
    assert "runs" in _tables(settings.app_db_path)
    assert "api_keys" not in _tables(settings.app_db_path)
    with sqlite3.connect(settings.app_db_path) as conn:
        row = conn.execute("SELECT user_id FROM users").fetchone()
    assert row == ("local",)
    assert _tables(settings.secrets_db_path) == _SECRETS_TABLES
    assert _tables(settings.call_log_db_path) == _CALL_LOG_TABLES


def test_a_conversation_from_before_the_workflow_column_is_chat(
    settings: Settings,
) -> None:
    settings.data_dir.mkdir(parents=True)
    upgrade_database(settings.app_db_path, "0005_evaluations")
    with sqlite3.connect(settings.app_db_path) as conn:
        conn.execute(
            "INSERT INTO users (user_id, created_at) VALUES (?, ?)",
            ("local", "2026-01-01 00:00:00"),
        )
        conn.execute(
            "INSERT INTO stories ("
            "story_id, owner_id, schema_version, fields, names, revision, "
            "created_at, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "story-1",
                "local",
                1,
                "{}",
                "[]",
                1,
                "2026-01-01 00:00:00",
                "2026-01-01 00:00:00",
            ),
        )
        conn.execute(
            "INSERT INTO conversations ("
            "conversation_id, user_id, story_id, created_at"
            ") VALUES (?, ?, ?, ?)",
            ("conv-1", "local", "story-1", "2026-01-01 00:00:00"),
        )
        conn.commit()

    run_migrations(settings)

    with sqlite3.connect(settings.app_db_path) as conn:
        row = conn.execute("SELECT workflow FROM conversations").fetchone()
    assert row == ("chat",)


def test_a_turn_from_before_scene_runs_keeps_its_conversation_workflow(
    settings: Settings,
) -> None:
    settings.data_dir.mkdir(parents=True)
    upgrade_database(settings.app_db_path, "0006_conversation_workflow")
    with sqlite3.connect(settings.app_db_path) as conn:
        conn.execute(
            "INSERT INTO users (user_id, created_at) VALUES (?, ?)",
            ("local", "2026-01-01 00:00:00"),
        )
        conn.execute(
            "INSERT INTO stories ("
            "story_id, owner_id, schema_version, fields, names, revision, "
            "created_at, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "story-1",
                "local",
                1,
                "{}",
                "[]",
                1,
                "2026-01-01 00:00:00",
                "2026-01-01 00:00:00",
            ),
        )
        conn.execute(
            "INSERT INTO conversations ("
            "conversation_id, user_id, story_id, workflow, created_at"
            ") VALUES (?, ?, ?, ?, ?)",
            ("conv-chat", "local", "story-1", "chat", "2026-01-01 00:00:00"),
        )
        conn.execute(
            "INSERT INTO conversations ("
            "conversation_id, user_id, story_id, workflow, created_at"
            ") VALUES (?, ?, ?, ?, ?)",
            ("conv-narrative", "local", "story-1", "narrative", "2026-01-01 00:00:00"),
        )
        conn.execute(
            "INSERT INTO turns ("
            "turn_id, conversation_id, story_id, user_id, run_id, "
            "workflow_run_id, instance_id, status, started_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "turn-chat",
                "conv-chat",
                "story-1",
                "local",
                "run-1",
                "",
                "instance-1",
                "success",
                "2026-01-01 00:00:00",
            ),
        )
        conn.execute(
            "INSERT INTO turns ("
            "turn_id, conversation_id, story_id, user_id, run_id, "
            "workflow_run_id, instance_id, status, started_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "turn-narrative",
                "conv-narrative",
                "story-1",
                "local",
                "run-2",
                "",
                "instance-1",
                "success",
                "2026-01-01 00:00:00",
            ),
        )
        conn.commit()

    run_migrations(settings)

    with sqlite3.connect(settings.app_db_path) as conn:
        rows = conn.execute(
            "SELECT turn_id, conversation_id, workflow, unit_id FROM turns "
            "ORDER BY turn_id"
        ).fetchall()
    assert rows == [
        ("turn-chat", "conv-chat", "chat", ""),
        ("turn-narrative", "conv-narrative", "narrative", ""),
    ]


def test_a_call_log_stamped_at_0001_gains_heartbeats(settings: Settings) -> None:
    settings.data_dir.mkdir(parents=True)
    upgrade_database(settings.call_log_db_path, "call_log_0001_calls")
    with sqlite3.connect(settings.call_log_db_path) as conn:
        conn.execute(
            "INSERT INTO calls ("
            "call_id, kind, user_id, status, started_at, run_id, thread_id, "
            "workflow_run_id, story_id, workflow, node_id, config_id, "
            "parent_call_id, record"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "c1",
                "model_call",
                "local",
                "running",
                "t",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "{}",
            ),
        )
        conn.commit()

    upgrade_database(settings.call_log_db_path, "call_log@head")

    assert _versions(settings.call_log_db_path) == {"call_log_0002_heartbeats"}
    assert "heartbeats" in _tables(settings.call_log_db_path)
    with sqlite3.connect(settings.call_log_db_path) as conn:
        kept = conn.execute("SELECT call_id FROM calls").fetchone()
        columns = conn.execute("PRAGMA table_info(heartbeats)").fetchall()
    assert kept == ("c1",)
    assert [str(column[1]) for column in columns] == [
        "instance_id",
        "started_at",
        "beat_at",
    ]
