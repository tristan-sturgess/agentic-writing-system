"""Two commits planned from one snapshot, and the guards that make the second conflict.

The second changeset is the one planned before the first landed. Saving it
again is the race. Planning it again after the reload would see the new story
and might refuse, which is a different outcome.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

import pytest

from agentic_writing_system.stores.sql_story_store import SqlStoryStore
from agentic_writing_system.stores.story_store import (
    CommitSource,
    Conflict,
    DeleteRow,
    GuardRow,
    RecordRow,
    StoredStory,
)
from agentic_writing_system.story_bible.commit import (
    CommitPlan,
    Committed,
    commit,
    plan_commit,
)
from agentic_writing_system.story_bible.records import (
    AfterSpan,
    AssertionFields,
    AtSpan,
    BeforeSpan,
    EntityFields,
    EventFields,
    EventPoint,
    NarrativeUnitFields,
    PropertyFields,
    TimestampPoint,
)
from agentic_writing_system.story_bible.rules import Refusal
from agentic_writing_system.story_bible.writes import (
    CreateAssertion,
    CreateEntity,
    CreateEvent,
    CreateProperty,
    CreateUnit,
    DeleteWrite,
    SetStoryWrite,
    UpdateEvent,
    UpdateUnit,
    Write,
)

_SOURCE = CommitSource(source="user")


async def _story(store: SqlStoryStore, user_id: str) -> str:
    return (await store.create(user_id)).story_id


async def _land(
    store: SqlStoryStore, user_id: str, story_id: str, writes: Sequence[Write]
) -> Committed:
    outcome = await commit(store, user_id, story_id, writes, _SOURCE)
    assert isinstance(outcome, Committed)
    assert outcome.commit_id is not None
    return outcome


def _ids(committed: Committed) -> dict[str, str]:
    return {created.ref: created.id for created in committed.created if created.ref}


def _guards(plan: CommitPlan) -> set[str | None]:
    return {op.record_id for op in plan.changeset if isinstance(op, GuardRow)}


def _row(conflict: Conflict, record_id: str) -> RecordRow:
    row = next(item for item in conflict.rows if item.record_id == record_id)
    assert isinstance(row.current, RecordRow)
    return row.current


def _plans(
    stored: StoredStory, left: Sequence[Write], right: Sequence[Write]
) -> tuple[CommitPlan, CommitPlan]:
    planned_left = plan_commit(stored, left)
    planned_right = plan_commit(stored, right)
    assert isinstance(planned_left, CommitPlan)
    assert isinstance(planned_right, CommitPlan)
    return planned_left, planned_right


@pytest.mark.asyncio
async def test_two_parents_for_one_unit_conflict_on_the_guarded_unit(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateUnit(fields=NarrativeUnitFields(title="Child"), ref="child"),
            CreateUnit(
                fields=NarrativeUnitFields(title="Parent", child_ids=["@child"]),
                ref="parent",
            ),
            CreateUnit(fields=NarrativeUnitFields(title="Aunt"), ref="aunt"),
            CreateUnit(fields=NarrativeUnitFields(title="Branch"), ref="branch"),
            SetStoryWrite(fields={"unit_ids": ["@parent", "@aunt", "@branch"]}),
        ],
    )
    ids = _ids(created)
    child, parent, aunt, branch = (
        ids["child"],
        ids["parent"],
        ids["aunt"],
        ids["branch"],
    )
    stored = await story_store.load(user_id, story_id)
    before = next(row.fields for row in stored.records if row.record_id == child)
    to_aunt = [
        UpdateUnit(id=parent, fields={"child_ids": []}),
        UpdateUnit(id=aunt, fields={"child_ids": [child]}),
    ]
    to_branch = [
        UpdateUnit(id=parent, fields={"child_ids": []}),
        UpdateUnit(id=branch, fields={"child_ids": [child]}),
    ]
    plan_aunt, plan_branch = _plans(stored, to_aunt, to_branch)
    assert _guards(plan_aunt) == {child}
    assert _guards(plan_branch) == {child}

    landed = await _land(story_store, user_id, story_id, to_aunt)
    assert child not in landed.revisions
    assert landed.revisions[parent] == 2
    assert landed.revisions[aunt] == 2
    assert landed.story_revision is None
    history = await story_store.history(user_id, story_id)
    assert child not in {change.record_id for change in history[0].changes}

    conflict = await story_store.save(user_id, story_id, plan_branch.changeset, _SOURCE)
    assert isinstance(conflict, Conflict)
    guarded = _row(conflict, child)
    assert guarded.revision == 2
    assert guarded.fields == before
    parent_row = _row(conflict, parent)
    assert parent_row.revision == 2
    assert parent_row.fields["child_ids"] == []
    loaded = await story_store.load(user_id, story_id)
    assert next(row.revision for row in loaded.records if row.record_id == child) == 2


@pytest.mark.asyncio
async def test_moving_a_unit_under_its_own_descendant_conflicts_on_that_descendant(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateUnit(fields=NarrativeUnitFields(title="Cee"), ref="cee"),
            CreateUnit(
                fields=NarrativeUnitFields(title="Bee", child_ids=["@cee"]), ref="bee"
            ),
            CreateUnit(
                fields=NarrativeUnitFields(title="Alpha", child_ids=["@bee"]),
                ref="alpha",
            ),
            CreateUnit(fields=NarrativeUnitFields(title="Dee"), ref="dee"),
            CreateUnit(
                fields=NarrativeUnitFields(title="Eee", child_ids=["@dee"]), ref="eee"
            ),
            CreateUnit(
                fields=NarrativeUnitFields(title="Eff", child_ids=["@eee"]), ref="eff"
            ),
            SetStoryWrite(fields={"unit_ids": ["@alpha", "@eff"]}),
        ],
    )
    ids = _ids(created)
    stored = await story_store.load(user_id, story_id)
    move_bee = [
        UpdateUnit(id=ids["alpha"], fields={"child_ids": []}),
        UpdateUnit(id=ids["dee"], fields={"child_ids": [ids["bee"]]}),
    ]
    move_eee = [
        UpdateUnit(id=ids["eff"], fields={"child_ids": []}),
        UpdateUnit(id=ids["cee"], fields={"child_ids": [ids["eee"]]}),
    ]
    plan_bee, plan_eee = _plans(stored, move_bee, move_eee)
    assert _guards(plan_bee) == {ids["bee"], ids["cee"]}
    assert _guards(plan_eee) == {ids["eee"], ids["dee"]}

    await _land(story_store, user_id, story_id, move_bee)
    conflict = await story_store.save(user_id, story_id, plan_eee.changeset, _SOURCE)
    assert isinstance(conflict, Conflict)
    # Cee was not written by the first commit. It is in the way only because
    # the guard walked from Bee down through child_ids.
    cee = _row(conflict, ids["cee"])
    assert cee.revision == 2
    assert cee.fields["child_ids"] == []
    dee = _row(conflict, ids["dee"])
    assert dee.revision == 2
    assert dee.fields["child_ids"] == [ids["bee"]]


@pytest.mark.asyncio
async def test_two_spans_that_would_close_a_cycle_conflict_on_the_reached_event(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateEvent(fields=EventFields(title="Cee"), ref="cee"),
            CreateEvent(
                fields=EventFields(
                    title="Bee",
                    when=[AfterSpan(after=EventPoint(event_id="@cee"))],
                ),
                ref="bee",
            ),
            CreateEvent(fields=EventFields(title="Ex"), ref="ex"),
        ],
    )
    ids = _ids(created)
    stored = await story_store.load(user_id, story_id)
    before = next(row.fields for row in stored.records if row.record_id == ids["cee"])
    name_bee = [
        UpdateEvent(
            id=ids["ex"],
            fields={"when": [AfterSpan(after=EventPoint(event_id=ids["bee"]))]},
        )
    ]
    name_ex = [
        UpdateEvent(
            id=ids["cee"],
            fields={"when": [AfterSpan(after=EventPoint(event_id=ids["ex"]))]},
        )
    ]
    plan_bee, plan_ex = _plans(stored, name_bee, name_ex)
    assert _guards(plan_bee) == {ids["bee"], ids["cee"]}
    # The new span guards Ex. Cee's when also changes, and the snapshot already
    # has an order span between Bee and Cee, so that chain is guarded too.
    assert ids["ex"] in _guards(plan_ex)
    assert ids["bee"] in _guards(plan_ex)
    assert ids["cee"] not in _guards(plan_ex)

    await _land(story_store, user_id, story_id, name_bee)
    conflict = await story_store.save(user_id, story_id, plan_ex.changeset, _SOURCE)
    assert isinstance(conflict, Conflict)
    reached = _row(conflict, ids["cee"])
    assert reached.revision == 2
    assert reached.fields["when"] == before["when"]
    named = _row(conflict, ids["ex"])
    assert named.revision == 2


@pytest.mark.asyncio
async def test_two_dates_at_the_ends_of_an_order_chain_conflict_on_both_ends(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateEvent(fields=EventFields(title="Arrival"), ref="arrival"),
            CreateEvent(
                fields=EventFields(
                    title="Letter",
                    when=[AfterSpan(after=EventPoint(event_id="@arrival"))],
                ),
                ref="letter",
            ),
            CreateEvent(
                fields=EventFields(
                    title="Departure",
                    when=[AfterSpan(after=EventPoint(event_id="@letter"))],
                ),
                ref="departure",
            ),
        ],
    )
    ids = _ids(created)
    stored = await story_store.load(user_id, story_id)
    before = {
        row.record_id: dict(row.fields)
        for row in stored.records
        if row.record_id in {ids["arrival"], ids["departure"]}
    }
    date_arrival = [
        UpdateEvent(
            id=ids["arrival"],
            fields={"when": [AtSpan(at=TimestampPoint(timestamp="1847-06-01"))]},
        )
    ]
    date_departure = [
        UpdateEvent(
            id=ids["departure"],
            fields={
                "when": [
                    AtSpan(at=TimestampPoint(timestamp="1847-03-01")),
                    AfterSpan(after=EventPoint(event_id=ids["letter"])),
                ]
            },
        )
    ]
    plan_arrival, plan_departure = _plans(stored, date_arrival, date_departure)
    assert _guards(plan_arrival) == {ids["letter"], ids["departure"]}
    assert _guards(plan_departure) == {ids["arrival"], ids["letter"]}

    await _land(story_store, user_id, story_id, date_arrival)
    conflict = await story_store.save(
        user_id, story_id, plan_departure.changeset, _SOURCE
    )
    assert isinstance(conflict, Conflict)
    departure = _row(conflict, ids["departure"])
    assert departure.revision == 2
    assert departure.fields["when"] == before[ids["departure"]]["when"]
    arrival = _row(conflict, ids["arrival"])
    assert arrival.revision == 2
    assert arrival.fields["when"] == [{"kind": "at", "at": {"timestamp": "1847-06-01"}}]


@pytest.mark.asyncio
async def test_a_write_that_leaves_when_alone_guards_no_event(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateEvent(fields=EventFields(title="Arrival"), ref="arrival"),
            CreateEvent(
                fields=EventFields(
                    title="Letter",
                    when=[AfterSpan(after=EventPoint(event_id="@arrival"))],
                ),
                ref="letter",
            ),
            CreateEvent(
                fields=EventFields(
                    title="Departure",
                    when=[AfterSpan(after=EventPoint(event_id="@letter"))],
                ),
                ref="departure",
            ),
        ],
    )
    ids = _ids(created)
    stored = await story_store.load(user_id, story_id)
    plan = plan_commit(
        stored,
        [UpdateEvent(id=ids["arrival"], fields={"title": "Arrival day"})],
    )
    assert isinstance(plan, CommitPlan)
    assert _guards(plan) == set()
    await _land(
        story_store,
        user_id,
        story_id,
        [UpdateEvent(id=ids["arrival"], fields={"title": "Arrival day"})],
    )
    loaded = await story_store.load(user_id, story_id)
    revisions = {row.record_id: row.revision for row in loaded.records}
    assert revisions[ids["arrival"]] == 2
    assert revisions[ids["letter"]] == 1
    assert revisions[ids["departure"]] == 1


@pytest.mark.asyncio
async def test_reordering_a_child_list_guards_no_unit(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateUnit(fields=NarrativeUnitFields(title="Bee"), ref="bee"),
            CreateUnit(fields=NarrativeUnitFields(title="Cee"), ref="cee"),
            CreateUnit(
                fields=NarrativeUnitFields(title="Alpha", child_ids=["@bee", "@cee"]),
                ref="alpha",
            ),
            SetStoryWrite(fields={"unit_ids": ["@alpha"]}),
        ],
    )
    ids = _ids(created)
    stored = await story_store.load(user_id, story_id)
    plan = plan_commit(
        stored,
        [UpdateUnit(id=ids["alpha"], fields={"child_ids": [ids["cee"], ids["bee"]]})],
    )
    assert isinstance(plan, CommitPlan)
    assert _guards(plan) == set()


@pytest.mark.asyncio
async def test_five_parallel_creates_of_unrelated_records_all_land(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    names = ["Ada", "Bea", "Cia", "Dee", "Eve"]
    outcomes = await asyncio.gather(
        *(
            _land(
                story_store,
                user_id,
                story_id,
                [CreateEntity(fields=EntityFields(name=name))],
            )
            for name in names
        )
    )
    assert all(outcome.commit_id is not None for outcome in outcomes)
    loaded = await story_store.load(user_id, story_id)
    assert {row.fields["name"] for row in loaded.records} == set(names)


@pytest.mark.asyncio
async def test_five_properties_on_one_entity_all_land(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [CreateEntity(fields=EntityFields(name="Mara"), ref="mara")],
    )
    entity_id = _ids(created)["mara"]
    statements = ["One.", "Two.", "Three.", "Four.", "Five."]
    await asyncio.gather(
        *(
            _land(
                story_store,
                user_id,
                story_id,
                [
                    CreateProperty(
                        fields=PropertyFields(entity_id=entity_id, statement=statement)
                    )
                ],
            )
            for statement in statements
        )
    )
    loaded = await story_store.load(user_id, story_id)
    properties = [row for row in loaded.records if row.kind == "property"]
    entity = next(row for row in loaded.records if row.record_id == entity_id)
    assert {row.fields["statement"] for row in properties} == set(statements)
    assert entity.revision == 1


@pytest.mark.asyncio
async def test_claims_that_start_at_one_event_do_not_guard_it(
    story_store: SqlStoryStore, user_id: str
) -> None:
    """A span on a Property or an Assertion does not pin the Event it names.

    Only an Event's spans can close a cycle. Five claims that start at one
    Event touch five different rows and all land, and the Event stays at the
    revision the claims read.
    """
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateEntity(fields=EntityFields(name="Mara"), ref="mara"),
            CreateEvent(fields=EventFields(title="Wedding"), ref="wedding"),
        ],
    )
    ids = _ids(created)
    stored = await story_store.load(user_id, story_id)
    point = AtSpan(at=EventPoint(event_id=ids["wedding"], edge="start"))
    writes: list[Write] = [
        CreateProperty(
            fields=PropertyFields(
                entity_id=ids["mara"],
                statement=f"Claim {index}.",
                when=[point],
            )
        )
        for index in range(4)
    ]
    writes.append(
        CreateAssertion(
            fields=AssertionFields(
                entity_ids=[ids["mara"]],
                event_ids=[ids["wedding"]],
                statement="Mara attends the wedding.",
                when=[point],
            )
        )
    )
    for write in writes:
        plan = plan_commit(stored, [write])
        assert isinstance(plan, CommitPlan)
        assert _guards(plan) == set()
    await asyncio.gather(
        *(_land(story_store, user_id, story_id, [write]) for write in writes)
    )
    loaded = await story_store.load(user_id, story_id)
    claims = [row for row in loaded.records if row.kind in {"property", "assertion"}]
    wedding = next(row for row in loaded.records if row.record_id == ids["wedding"])
    assert len(claims) == 5
    assert all(
        row.fields["when"][0]["at"]["event_id"] == ids["wedding"] for row in claims
    )
    assert wedding.revision == 1


@pytest.mark.asyncio
async def test_deleting_an_entity_conflicts_with_a_property_created_after_the_snapshot(
    story_store: SqlStoryStore, user_id: str
) -> None:
    story_id = await _story(story_store, user_id)
    created = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateEntity(fields=EntityFields(name="Mara"), ref="mara"),
            CreateProperty(
                fields=PropertyFields(entity_id="@mara", statement="Old."),
                ref="old",
            ),
        ],
    )
    ids = _ids(created)
    stored = await story_store.load(user_id, story_id)
    delete_plan = plan_commit(stored, [DeleteWrite(id=ids["mara"])])
    assert isinstance(delete_plan, CommitPlan)
    assert {
        op.record_id for op in delete_plan.changeset if isinstance(op, DeleteRow)
    } == {ids["mara"], ids["old"]}

    added = await _land(
        story_store,
        user_id,
        story_id,
        [
            CreateProperty(
                fields=PropertyFields(entity_id=ids["mara"], statement="New.")
            )
        ],
    )
    new_id = added.created[0].id
    conflict = await story_store.save(user_id, story_id, delete_plan.changeset, _SOURCE)
    assert isinstance(conflict, Conflict)
    assert len(conflict.rows) == 1
    row = conflict.rows[0]
    assert row.record_id == new_id
    assert row.reason == "dangling_name"
    assert ids["mara"] in row.missing_names
    assert isinstance(row.current, RecordRow)
    assert row.current.fields["statement"] == "New."
    loaded = await story_store.load(user_id, story_id)
    assert any(record.record_id == ids["mara"] for record in loaded.records)


async def _letter_at_the_storm(
    store: SqlStoryStore, user_id: str
) -> tuple[str, dict[str, str]]:
    story_id = await _story(store, user_id)
    created = await _land(
        store,
        user_id,
        story_id,
        [
            CreateEvent(fields=EventFields(title="Storm"), ref="storm"),
            CreateEvent(
                fields=EventFields(
                    title="Letter",
                    when=[AtSpan(at=EventPoint(event_id="@storm", edge="start"))],
                ),
                ref="letter",
            ),
        ],
    )
    return story_id, _ids(created)


def _order_the_letter(ids: dict[str, str]) -> list[Write]:
    return [
        UpdateEvent(
            id=ids["letter"],
            fields={
                "when": [
                    AtSpan(at=EventPoint(event_id=ids["storm"], edge="start")),
                    AfterSpan(after=TimestampPoint(timestamp="1850-01-01")),
                ]
            },
        )
    ]


def _date_the_storm(ids: dict[str, str]) -> list[Write]:
    return [
        UpdateEvent(
            id=ids["storm"],
            fields={"when": [AtSpan(at=TimestampPoint(timestamp="1840-01-01"))]},
        )
    ]


@pytest.mark.asyncio
async def test_an_order_span_the_write_adds_guards_the_chain_it_joins(
    story_store: SqlStoryStore, user_id: str
) -> None:
    """The snapshot has no order span, and the write brings the first one.

    The Letter is at the Storm. One write says the Letter is after 1850. The
    other dates the Storm in 1840. Each is legal alone, and the rules refuse
    the two together.
    """
    story_id, ids = await _letter_at_the_storm(story_store, user_id)
    await _land(story_store, user_id, story_id, _date_the_storm(ids))
    together = await commit(
        story_store, user_id, story_id, _order_the_letter(ids), _SOURCE
    )
    assert isinstance(together, Refusal)
    assert together.problems[0].code == "order_contradicted"

    for first, second in (
        (_date_the_storm, _order_the_letter),
        (_order_the_letter, _date_the_storm),
    ):
        story_id, ids = await _letter_at_the_storm(story_store, user_id)
        stored = await story_store.load(user_id, story_id)
        _plan_first, plan_second = _plans(stored, first(ids), second(ids))
        await _land(story_store, user_id, story_id, first(ids))
        outcome = await story_store.save(
            user_id, story_id, plan_second.changeset, _SOURCE
        )
        assert isinstance(outcome, Conflict)
        assert _row(outcome, ids["storm"]).revision == 2


def _create_before_the_letter(ids: dict[str, str]) -> list[Write]:
    return [
        CreateEvent(
            fields=EventFields(
                title="Warning",
                when=[
                    AtSpan(at=TimestampPoint(timestamp="1850-01-01")),
                    BeforeSpan(before=EventPoint(event_id=ids["letter"])),
                ],
            )
        )
    ]


@pytest.mark.asyncio
async def test_a_created_event_with_an_order_span_guards_the_events_it_reaches(
    story_store: SqlStoryStore, user_id: str
) -> None:
    """A create has no row to guard, and its span still pins what it names.

    The Letter is at the Storm. One write creates a Warning in 1850, before
    the Letter. The other dates the Storm in 1840, which dates the Letter.
    """
    story_id, ids = await _letter_at_the_storm(story_store, user_id)
    await _land(story_store, user_id, story_id, _date_the_storm(ids))
    together = await commit(
        story_store, user_id, story_id, _create_before_the_letter(ids), _SOURCE
    )
    assert isinstance(together, Refusal), together
    assert together.problems[0].code == "order_contradicted"

    for first, second in (
        (_date_the_storm, _create_before_the_letter),
        (_create_before_the_letter, _date_the_storm),
    ):
        story_id, ids = await _letter_at_the_storm(story_store, user_id)
        stored = await story_store.load(user_id, story_id)
        _plan_first, plan_second = _plans(stored, first(ids), second(ids))
        await _land(story_store, user_id, story_id, first(ids))
        outcome = await story_store.save(
            user_id, story_id, plan_second.changeset, _SOURCE
        )
        assert isinstance(outcome, Conflict), (first.__name__, outcome)
