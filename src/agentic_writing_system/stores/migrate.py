"""Run Alembic migrations for each local database file.

Each file is one line of migrations, labeled `app` or `secrets`, and is
brought to the head of that line. A file holds only that line's tables.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config

from agentic_writing_system.settings import Settings


def run_migrations(settings: Settings) -> None:
    """Upgrade `app.sqlite` to `app@head` and `secrets.sqlite` to `secrets@head`."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    upgrade_database(settings.app_db_path, "app@head")
    upgrade_database(settings.secrets_db_path, "secrets@head")


def upgrade_database(path: Path, revision: str) -> None:
    """Upgrade one SQLite file to an Alembic revision, such as `app@head`."""
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    cfg = Config()
    cfg.set_main_option("script_location", str(migrations_dir))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, revision)
