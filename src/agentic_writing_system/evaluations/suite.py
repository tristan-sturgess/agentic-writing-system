"""Load the fixture files in samples/evals into the store.

A file is one fixture. The file name, without .json, is the fixture id. A
changed file inserts a new version. The same task does not.

samples/evals/sets/manifest.json names the suite's sets. Loading ensures
each of them for that user. A set with the same title has its note and its
membership restored to the file. A set under any other title is left alone.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from agentic_writing_system.evaluations.models import Fixture, FixtureDraft, FixtureSet
from agentic_writing_system.stores.sql_eval_store import SqlEvalStore

SUITE_DIR = Path(__file__).resolve().parents[3] / "samples" / "evals"


class SuiteSet(BaseModel):
    """One set the suite file names. The store mints the id."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    note: str = ""
    fixture_ids: list[str] = Field(min_length=1)


def load_suite_files(directory: Path | None = None) -> list[tuple[str, FixtureDraft]]:
    """The drafts in the suite directory, in file name order."""
    root = SUITE_DIR if directory is None else directory
    drafts: list[tuple[str, FixtureDraft]] = []
    for path in sorted(root.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        drafts.append((path.stem, FixtureDraft.model_validate(raw)))
    return drafts


def load_suite_set_files(directory: Path | None = None) -> list[SuiteSet]:
    """The sets named beside the fixtures, in file order.

    A directory with no manifest loads fixtures only.
    """
    root = SUITE_DIR if directory is None else directory
    path = root / "sets" / "manifest.json"
    if not path.is_file():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [SuiteSet.model_validate(item) for item in raw]


async def load_suite(
    store: SqlEvalStore, user_id: str, directory: Path | None = None
) -> list[Fixture]:
    """Put each file, then ensure the suite sets.

    Returns the version that was stored, newest task included.
    """
    stored: list[Fixture] = []
    for fixture_id, draft in load_suite_files(directory):
        stored.append(await store.put_fixture(user_id, fixture_id, draft))
    await ensure_suite_sets(store, user_id, directory)
    return stored


async def ensure_suite_sets(
    store: SqlEvalStore, user_id: str, directory: Path | None = None
) -> list[FixtureSet]:
    """Create each suite set, or restore its note and membership."""
    ensured: list[FixtureSet] = []
    existing = {item.title: item for item in await store.list_sets(user_id)}
    for spec in load_suite_set_files(directory):
        current = existing.get(spec.title)
        if current is None:
            current = await store.create_set(user_id, spec.title, spec.note)
        elif current.note != spec.note:
            renamed = await store.rename_set(
                user_id, current.set_id, spec.title, spec.note
            )
            if renamed is None:
                msg = f"could not restore the note on {spec.title}"
                raise RuntimeError(msg)
            current = renamed
        member_ids = [member.fixture_id for member in current.members]
        if member_ids != spec.fixture_ids:
            for fixture_id in member_ids:
                removed = await store.remove_member(user_id, current.set_id, fixture_id)
                if removed is None:
                    msg = f"could not remove {fixture_id} from {spec.title}"
                    raise RuntimeError(msg)
            updated = current
            for fixture_id in spec.fixture_ids:
                added = await store.add_member(user_id, current.set_id, fixture_id)
                if added is None:
                    msg = f"could not add {fixture_id} to {spec.title}"
                    raise RuntimeError(msg)
                updated = added
            current = updated
        existing[spec.title] = current
        ensured.append(current)
    return ensured
