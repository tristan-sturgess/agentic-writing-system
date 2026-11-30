"""Run Alembic migrations for each local database file.

Each file is one line of migrations, labeled `app`, `secrets`, or `call_log`,
and is brought to the head of that line. A file holds only that line's tables.
A call log that is not a database is renamed aside and created again. The
other files are not.
"""

from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config

from agentic_writing_system.call_log.recovery import (
    is_busy,
    is_corrupt,
    quarantine_call_log,
)
from agentic_writing_system.settings import Settings

logger = logging.getLogger(__name__)


def run_migrations(settings: Settings) -> None:
    """Upgrade each database file to the head of its own line."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    upgrade_database(settings.app_db_path, "app@head")
    upgrade_database(settings.secrets_db_path, "secrets@head")
    upgrade_call_log(settings.call_log_db_path)


def upgrade_database(path: Path, revision: str) -> None:
    """Upgrade one SQLite file to an Alembic revision, such as `app@head`."""
    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    cfg = Config()
    cfg.set_main_option("script_location", str(migrations_dir))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, revision)


def upgrade_call_log(path: Path) -> None:
    """Bring `call_log.sqlite` to `call_log@head`, replacing an unreadable file.

    A locked file is left where it is. The failure is the caller's to see,
    because another writer still has the log.
    """
    try:
        upgrade_database(path, "call_log@head")
    except Exception as exc:
        if is_busy(exc) or not is_corrupt(exc):
            raise
        logger.error(
            "call log database is unreadable (%s); starting a new log",
            type(exc).__name__,
        )
        quarantine_call_log(path)
        upgrade_database(path, "call_log@head")
