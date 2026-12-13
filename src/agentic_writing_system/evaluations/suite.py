"""Load the fixture files in samples/evals into the store.

A file is one fixture. The file name, without .json, is the fixture id. A
changed file inserts a new version. The same task does not.
"""

from __future__ import annotations

import json
from pathlib import Path

from agentic_writing_system.evaluations.models import Fixture, FixtureDraft
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore

SUITE_DIR = Path(__file__).resolve().parents[3] / "samples" / "evals"


def load_suite_files(directory: Path | None = None) -> list[tuple[str, FixtureDraft]]:
    """The drafts in the suite directory, in file name order."""
    root = SUITE_DIR if directory is None else directory
    drafts: list[tuple[str, FixtureDraft]] = []
    for path in sorted(root.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        drafts.append((path.stem, FixtureDraft.model_validate(raw)))
    return drafts


async def load_suite(
    store: SqlEvalStore, user_id: str, directory: Path | None = None
) -> list[Fixture]:
    """Put each file. Returns the version that was stored, newest task included."""
    stored: list[Fixture] = []
    for fixture_id, draft in load_suite_files(directory):
        stored.append(await store.put_fixture(user_id, fixture_id, draft))
    return stored
