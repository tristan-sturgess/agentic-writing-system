"""Decide when a call-log error is a bad file, and set that file aside.

Call logs are disposable. A file that is not a database is renamed and a new
log is started. A busy database is not that case: renaming it would throw away
a healthy log that another writer was using.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

_BUSY_MARKERS = ("database is locked", "database is busy")
_CORRUPT_MARKERS = (
    "file is not a database",
    "not a database",
    "malformed",
    "unable to open database file",
    "disk i/o error",
)


def is_busy(exc: BaseException) -> bool:
    """True when SQLite is locked or busy. That is not corruption."""
    text = _text(exc)
    return any(marker in text for marker in _BUSY_MARKERS)


def is_corrupt(exc: BaseException) -> bool:
    """True when the file cannot be opened or is not a valid database."""
    if is_busy(exc):
        return False
    text = _text(exc)
    return any(marker in text for marker in _CORRUPT_MARKERS)


def quarantine_call_log(path: Path) -> Path | None:
    """Rename the call log, and a WAL or SHM file beside it, out of the way.

    Returns the new path, or None when there was nothing to rename. A second
    caller that finds the file already gone has nothing to do: the first
    rename already set it aside.
    """
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    destination = path.with_name(f"{path.name}.unreadable-{stamp}")
    renamed = False
    if path.exists():
        path.replace(destination)
        renamed = True
    for suffix in ("-wal", "-shm"):
        side = Path(f"{path}{suffix}")
        if side.exists():
            side.replace(Path(f"{destination}{suffix}"))
            renamed = True
    return destination if renamed else None


def _text(exc: BaseException) -> str:
    parts = [str(exc)]
    original = getattr(exc, "orig", None)
    if original is not None and original is not exc:
        parts.append(str(original))
    return " ".join(parts).lower()
