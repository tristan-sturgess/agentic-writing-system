"""Application settings from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    """Paths and install mode for the local or hosted application."""

    data_dir: Path
    frontend_dir: Path
    """Where the frontend's build is. It may not exist; the API runs without it."""
    install: str | None

    @property
    def app_db_path(self) -> Path:
        return self.data_dir / "app.sqlite"

    @property
    def secrets_db_path(self) -> Path:
        return self.data_dir / "secrets.sqlite"

    @property
    def call_log_db_path(self) -> Path:
        return self.data_dir / "call_log.sqlite"

    @property
    def checkpoints_db_path(self) -> Path:
        return self.data_dir / "checkpoints.sqlite"

    @classmethod
    def from_env(cls) -> Settings:
        data_dir = Path(os.environ.get("WRITING_DATA_DIR", "data"))
        if not data_dir.is_absolute():
            data_dir = Path.cwd() / data_dir
        frontend_dir = Path.cwd() / "frontend" / "dist"
        install = os.environ.get("WRITING_INSTALL")
        return cls(data_dir=data_dir, frontend_dir=frontend_dir, install=install)
