# Story Bible

This is the conceptual model the build implements. It says what a story stores, how the records point at each other, and how a writer's edit differs from an agent's. Storage, ownership, and concurrent writes are in the persistence doc. How an agent is allowed to call tools is in the agents doc.

The bible is a partial account of a fictional world and of the narrative told about it. Missing information is unspecified. It is a record the writer and the agents can both read and change. It is not a simulation that has to explain every change with an effect.

## The story

Every record below belongs to one story.

The story has its own id, assigned by the store. That id may be opaque. Who owns the story is specified in the persistence doc.

The story also stores the writer's framing of the piece, and the reading order of the top-level Narrative Units:

| Field | Role |
| --- | --- |
| `title` | The name of the work. |
| `description` | A short account of the project. |
| `premise` | What the story is about. |
| `tone` | The intended feeling. |
| `themes` | The ideas the story is turning over. |
| `writing_style` | How the prose should sound, once prose exists. |
| `unit_ids` | The top-level Narrative Units in reading order. An act has no parent unit, so the story holds that order. |

Version 2 kept premise, tone, themes, and writing style as a separate narrative-style object. They are about the work, so they live on the story. They are not Entities, and they have no validity interval. The writer and an agent can both edit them.

## Records

Five kinds of record live inside the story. Properties are a sixth kind, owned by an Entity. They are not Assertions.

Ids inside the story are readable and stable. The rules are in [Identity](#identity). The field lists here are the schema. An implementation may add bookkeeping such as created-at timestamps. It may not add a second store of "current state" that can drift from these records.

### Entity

A persistent thing in the fictional world: a character, a place, an object, an organization, a concept. A city, a building, and a room are separate Entities when the story needs them at those scales. There is one Entity record, not a subtype per kind of thing.

| Field | Required | Role |
| --- | --- | --- |
| `id` | yes | Stable id. |
| `name` | yes | Display name. Renaming does not change `id`. |
| `notes` | no | Free text. Notes can stay prose. They do not have to be split into Properties. |

An Entity owns its Properties. Deleting the Entity deletes those Properties.

### Property

A short free-form statement about one Entity. "Mara is generally distrustful of strangers." "Mara has blue eyes." "The room smells of cedar."

The statement is natural language. It does not use a fixed vocabulary or a subject-predicate-object grammar.

| Field | Required | Role |
| --- | --- | --- |
| `id` | yes | Stable id. |
| `entity_id` | yes | The owning Entity. |
| `statement` | yes | The claim. |
| `when` | no | When the claim is known to hold. A list of spans. Empty means no time was recorded. |
| `caused_by` | no | The Event that brought the claim about, if there is one. |

### Assertion

A short free-form statement about a relationship. The relationship can be among Entities, Events, and Arcs. "Mara distrusts John." "The bedroom connects to the hallway." "The letter follows the arrival, and it is what changes Mara's mind." "Mara's leaving is her journey from distrust toward trust."

The sentence carries the meaning. It does not need a predicate slug, and it does not have to start with one participant and end with another. The id lists are what make the participants explicit. An Assertion does not connect Properties or other Assertions. The model does not propagate a change from one statement to another, and it does not read an Assertion as a sort key for story time. Story time comes from the spans on an Event.

| Field | Required | Role |
| --- | --- | --- |
| `id` | yes | Stable id. |
| `entity_ids` | no | Entities in the relationship. |
| `event_ids` | no | Events in the relationship. |
| `arc_ids` | no | Arcs in the relationship. |
| `statement` | yes | The claim. One independently meaningful relationship. |
| `when` | no | When the claim is known to hold. The same span list as on a Property. |
| `caused_by` | no | Same as on a Property. |

`entity_ids`, `event_ids`, and `arc_ids` together name at least two records. A causal claim between two Events is an Assertion with those Events in `event_ids`. Version 2 stored that kind of claim as a typed edge (`follows`, `directly_follows`, `depends_on`, `during`). There is no edge record here. An Assertion that names an Arc is how the story says what that Arc is about.

A character's belief, if the story needs one stored, is a Property of that character, or an Assertion when the belief is about a relationship. It uses the same fields as any other statement. There is no rank, score, or derived strength.

### Event

Something that happens in the fictional world, at whatever scale the story needs. An Event can involve Entities. It can be the moment a Property or Assertion starts or stops being valid. It does not have to record every off-page occurrence, and it does not have to explain every change of state. A relationship between Events is an Assertion.

| Field | Required | Role |
| --- | --- | --- |
| `id` | yes | Stable id. |
| `title` | yes | Short name. |
| `description` | no | What happens. |
| `entity_ids` | no | Entities that take part, including places. |
| `when` | no | When the Event occurs. The same span list as on a Property, which on an Event may also hold order spans. Empty means its time is unspecified. |

### Narrative Unit

A unit of presentation, such as an act, a chapter, a scene, or a section of a scene. Reading order is the order of these units. That order is independent of when the Events happen in the world.

The structure is a tree, read from the top. The story's `unit_ids` lists the top-level units in order. A writer can start with an act and break it downward. An act's `child_ids` lists its chapters. A chapter's `child_ids` lists its scenes. A scene is one continuous stretch, such as a meeting that becomes a fight and then a monologue, and it stays one scene because the stretch is continuous. A scene's `child_ids` lists its sections, the parts of that stretch that are drafted separately, or the scene has no sections and is drafted as one piece. A unit with no children is a leaf.

| Field | Required | Role |
| --- | --- | --- |
| `id` | yes | Stable id. |
| `title` | yes | Short name. |
| `type` | no | `scene`, `section`, or omitted. Omitted is an ordinary unit, such as an act or a chapter. |
| `summary` | no | What this unit presents. |
| `notes` | no | Planning notes. |
| `brief` | no | Why this unit is here, what should land, and the contract for its prose. Empty when the unit has none. |
| `child_ids` | no | The Narrative Units inside this one, in reading order. |
| `subject_ids` | no | What this unit depicts. A set of Entity, Event, and Arc ids. |
| `prose` | no | The text of this unit. Empty until the writer or a scene run writes it. |

`type` may be omitted. A missing type is an ordinary unit. A document written before the field is still valid, and the schema version stays 1, for the same reason the brief did not change it. The application doc records that.

`type` is `scene`, `section`, or omitted. Any other value is refused. A `section` has no children, and the unit that contains it is a `scene`. A `scene`'s children are `section`s. A scene may have none. A `scene` sits on the story or inside an ordinary unit. An ordinary unit's children are ordinary units or `scene`s. A save that would break one of these is refused. The refusal names the unit and `type`.

`subject_ids` is unordered. Duplicates are refused. A scene that presents what happens usually names Events, Arcs, or both. A section names the part of that set it depicts, and it may leave the set empty when the scene names the records. A unit that only describes a character names that Entity and may name nothing else. An act whose chapters do the depicting may leave the set empty. The same Event, Arc, or Entity may appear in more than one unit. Order inside the set is not story time and not reading order.

`child_ids` is the reading order of the units it contains. A Narrative Unit appears in exactly one list: the story's `unit_ids`, or one unit's `child_ids`. A list cannot contain the same id twice. A unit cannot contain itself, directly or further down the tree. A save that would break either rule is refused.

`brief` may be omitted. A missing brief is empty. A document written before the field is still valid, and the schema version stays 1, for the same reason the order spans did not change it: a new version would make the import refuse every export made so far. The application doc records that.

The brief is short. It says why this unit is here and what should land, what must happen, what must not happen, and what must not change. When this unit is told differently from the story around it, the brief also says how: whose point of view, what to push, and what to hold back. A scene's brief is about the whole stretch. A section's brief is about that part. The writer and the narrative planner both edit it. The outline a scene run writes, and the annotations it uses to mark a passage for rewriting, last for that run. They are not fields. [architecture/agents.md](architecture/agents.md) specifies the run.

Prose is written on a section, and on a scene that has no sections. A scene that has sections keeps whatever prose the writer stored on the scene itself. The scene run does not write that field. The scene's text is its sections, in reading order.

Version 2 stored a scene blueprint (purpose, point of view, stakes, stance, outline) beside the prose, and stored each scene's position as a number. The brief is the part of that blueprint this model keeps. Point of view, and what to push or hold back, are lines in the brief when they differ from the story. The outline still lasts only for the run. The model does not enforce "one unit per event."

### Arc

A narrative thread defined by the Events that belong to it. A plot, a subplot, a character's journey, and a relationship can all be Arcs. Several Arcs may include the same Event.

| Field | Required | Role |
| --- | --- | --- |
| `id` | yes | Stable id. |
| `title` | yes | Short name. |
| `description` | no | What the thread does and what it is about, in prose. |
| `event_ids` | no | The Events that make up the thread. List order is the thread's own order, which may differ from story time. An Event is listed once. |

The description can say who the thread follows and what changes. That prose is not a list of subjects. A character, a place, a relationship, or another Arc is tied to this one by an Assertion that names it. A character Arc will involve many other people through its Events. Those participants stay on the Events. The Assertion names only the link the story is actually claiming, such as "this Arc is Mara's journey" or "this Arc is Mara and John's relationship." An overarching plot may have no such Assertion.

## How the records connect

- An Entity owns its Properties.
- An Assertion names the Entities, Events, and Arcs in the relationship.
- An Event names the Entities involved.
- A span may name an Event as a time point, and a Property or Assertion may name an Event as `caused_by`. That reference keeps working if the Event's spans change.
- A Narrative Unit lists the units inside it, in reading order, and names the Entities, Events, and Arcs it depicts. The story lists the top-level units in reading order.
- An Arc names the Events that define it. Who or what it is about is an Assertion.

## When

A Property, an Assertion, and an Event each store story time in one field, `when`. The value is a list of spans. The list can be empty. Later kinds of span can be added to this list without adding a field to the records. `caused_by` stays on the statement. It says why a claim changed, not when it holds.

A **time point** is an object with one of these shapes:

- `{ timestamp }`, a story-time timestamp: an ISO 8601 date (`YYYY-MM-DD`) or date-time (`YYYY-MM-DDTHH:MM` or `YYYY-MM-DDTHH:MM:SS`)
- `{ event_id }` or `{ event_id, edge }`, an Event id, and optionally which end of that Event is meant. `edge` is `start` or `end`. [A time point that names an Event](#a-time-point-that-names-an-event) says what each form means.

The object wraps the value so that a new kind of time point can be added later without changing the records that hold one.

A timestamp is story-local time in the proleptic Gregorian calendar, with no time zone. Years run from `0001` to `9999`, the range common date libraries accept. Two timestamps compare chronologically, and a date-only value is the start of that day. The calendar is nominal: a world with no Gregorian calendar still uses these values, and the writer reads year 1000 as whatever the story calls it. Months and days are then ordinals, nothing more. A story that needs its own calendar, with its own names, month lengths, or a year outside that range, would add a new kind of time point to this list, beside the timestamp and the Event id. It would not add a field to any record. A generic integer timeline, with no calendar at all, was considered and set aside as more than this version needs.

A **span** is one of these kinds:

| Kind | Fields | What it records |
| --- | --- | --- |
| `at` | `at`, a time point | Known at that point. It says nothing about any other point, including the stretch between two `at` spans. |
| `range` | `start` and `end`, each an optional time point | Known across that period. Either bound may be absent. |
| `after` | `after`, a time point | Only on an Event. The Event does not start before that point. It gives no time. |
| `before` | `before`, a time point | Only on an Event. The Event does not end after that point. It gives no time. |

`at` and `range` are time spans. Each records a time. `after` and `before` are order spans. Each records an order and no time, and [An order with no time](#an-order-with-no-time) says what they mean and what a save checks.

On a Property or an Assertion, the list says when the claim is known to hold. Each `range` is its own period of validity, and the gaps between ranges stay empty. Each `at` is an observation at that point. Several observations do not make the claim valid between them, and they do not make it an ongoing fact. An empty list means no time was recorded. A standing claim, such as a description that the story treats as given, uses an empty list.

On an Event, the same list says when the occurrence happens. One `at` is an instantaneous Event. Several `at` spans mean it was occurring at those points, not that it continued between them. A `range` is a period with a start, an end, or both. A missing bound means that bound is unknown. It does not mean the Event is still happening, and it does not mean the Event covers the whole timeline. An empty list means the Event's time is unspecified. A momentary Event ordinarily has one `at`. The field is still a list, so a repeated or stretched occurrence uses the same field. An Event may also hold order spans, beside its time spans or with none.

When both bounds of a `range` are timestamps, `start` is not after `end`. A save that breaks this is refused. Equal bounds are allowed.

Known issue: a `range` with an Event as either bound is not checked. Whether it starts after it ends depends on that Event's own spans, which may not resolve to a timestamp and which can change after the range is saved. Such a range is saved as written, and nothing reports it. A check here would be good to have. It is not required.

A span on an Event cannot use that same Event as a time point. Following Event ids through spans cannot come back to an Event already on the chain. A save that would make such a cycle is refused. Order spans are followed like any other span, so an Event that is `after` a second Event, which is `after` the first, is a cycle. So is one order written on both Events, the first `before` the second and the second `after` the first. An order is written once, on either Event.

### A time point that names an Event

An Event can last a period, so a time point that names one means either the moment that Event starts or the moment it ends. `edge` says which: `start` or `end`.

When `edge` is left out, the place the time point sits decides:

| Where the time point is | With no `edge` it means |
| --- | --- |
| The `start` of a `range` | The Event's end. The period begins once that Event is over. |
| The `end` of a `range` | The Event's start. The period lasts until that Event begins. |
| The `at` of an `at` span | Nothing. An `at` span that names an Event must give an `edge`. |

So a `range` from one Event to another, with no `edge` on either bound, runs from the end of the first to the start of the second. A range that should begin when an Event begins, or last until an Event is over, says so with `edge`.

The record can say which end because no fixed reading fits every sentence a writer means. Always the Event's end, always its start, and the bound of the same name were each considered as the whole rule and set aside for that reason. Requiring `edge` on every time point that names an Event was also set aside: most Events a span names are single moments, where `edge` changes nothing, and the place the time point sits already gives the common reading.

A save with an `at` span that names an Event and gives no `edge` is refused. The refusal names the record and the span, and says that `edge` must be `start` or `end`. The rule holds whatever that Event's own time is, because the Event can be changed from a moment to a period after the span is saved.

The start and the end of an Event come from the time spans in its own `when`, the `at` and `range` spans. An order span gives no time and is not counted:

- One `at` span: the start and the end are both that point.
- One `range` span: the start is its `start` and the end is its `end`. A bound that is absent gives no moment.
- No time span, or more than one: the Event has no start and no end that a time point can use. An Event with only order spans is one of these.

A time point resolves to a timestamp when these rules reach one. That can pass through several Events, because the point or bound it lands on may itself name an Event, and the same rules apply there. It does not resolve when it reaches an Event with no time span, an Event with several time spans, or a bound that is absent. A time point that does not resolve is not an error. The record is saved as written, and a view that reads story time says that the point is unresolved and why.

This is one rule for every reader of story time: the in-force view below, the timeline, and the agent's read tools. The service computes it, and [architecture/application.md](architecture/application.md) gives the endpoints that return it.

### An order with no time

A description often gives an order and no dates: the letter comes, and some time later Mara leaves. A time point that names an Event cannot record that. It says the two moments are the same moment. An order span records it.

An order span is on an Event and holds one time point:

| Span | What it says | With no `edge`, a point that names an Event means |
| --- | --- | --- |
| `after` | This Event does not start before that point. | That Event's end. This Event comes once that one is over. |
| `before` | This Event does not end after that point. | That Event's start. This Event is over by the time that one begins. |

The defaults are the ones a `range` uses: `after` reads its point as a `start` does, and `before` as an `end` does. An `edge` on the point says otherwise. `after` with `edge: start` is an Event that begins once another has begun, such as something that happens during a war. The point may also be a timestamp, for an Event known only to come after a date.

The two moments may be the same. `after` means not before. A story's timestamps are often dates with no time of day, and two Events on one day could not follow each other under a stricter reading.

An order span gives the Event no time. An Event may hold several, and may hold them beside a time span: an Event with a date that the story also says comes after the letter. An Event with only order spans has no start and no end, so a time point that names it does not resolve.

An order is stored once, on one of the two Events. A read shows it from both. The Event an order span names is shown with that order read from its side, so an Event that another is `after` is shown as coming before it. The views and the agent's reads do this, and the Event that holds the span is still the only place the order is stored. A save that writes the same order on the second Event is the cycle in [When](#when). The refusal says that the order is already recorded, and names the Event that holds it.

An order span is only on an Event. A Property or an Assertion says when a claim holds, and the in-force reading needs a time for that. A save that puts an order span on either is refused, and the refusal names the record and the span.

A save is refused when an order span cannot hold with the timestamps the story records. The check uses these facts and no others:

- An order span holds, as the table reads it.
- An Event does not start after it ends.
- Every time an Event's own time spans record is not before its start and not after its end.
- A time point that names an Event is the moment that Event starts or ends, by the rules in [A time point that names an Event](#a-time-point-that-names-an-event).

Together they carry a timestamp from one Event to another through Events that have no time. Suppose the arrival has a date, the letter is `after` the arrival and has no time of its own, and the departure is `after` the letter. The departure then cannot start before the arrival's date, though the letter between them has no time. A save that gives the departure an earlier date is refused. So is a later save that moves the arrival to a date after the one the departure has. The whole story is checked at every save, so the refusal is the same whichever record the save changed.

The refusal names the Event that holds the order span, the span, the two timestamps that disagree, and the Events on the chain between them. One problem is reported for each order span on that chain. The Events it names are the ones walked from one timestamp to the other, including the Events those timestamps come from. A timestamp written on the span itself adds no Event.

Known issue: the check keeps only the tighter bound and drops the spans on a looser one. An Event that must not start before 1 June, must not start before 1 April, and must not end after 1 March is refused for the June span and the March span. The April span is not named, even though April is after March. The save is still refused. Removing the named spans leaves a story the next save can refuse.

In a story with no timestamps there is nothing for an order to contradict, and the only order a save refuses is a cycle.

This check is about order spans. A `range` that ends before it starts through Events alone, with no order span on the chain, is still the known issue in [When](#when): saved as written, and reported by the views.

The in-force reading does not use an order span. It compares timestamps, so a claim that starts at an Event with only an order is unresolved there, as it is for any Event with no time. Whether it should read an order is in [future-work.md](future-work.md).

### What is in force

This reading is for Properties and Assertions. It is the reading the in-force view uses. The service computes that view, the entities view shows it read-only, and the agent's read tool uses the same code. A stricter overlap rule can replace the view later. It must not add a new record type or a new field beside `when`. No such rule is planned. [future-work.md](future-work.md) holds it.

- A statement whose `when` is empty is included at every query point.
- A statement is in force at a query point when any `range` covers that point: the point is at or after `start` (or `start` is absent) and before `end` (or `end` is absent). An absent `end` on a statement means the claim still applies after it starts. Ranges do not fill the gaps between them.
- An `at` span records an observation at that point. It does not put the statement in force at that point or at any other point.
- Spans on the same statement are stored as written. The model does not merge them, and an `at` that falls outside a `range` is allowed.
- A time point that is a timestamp compares as that value. A time point that names an Event compares as the timestamp it resolves to, by the rules in [A time point that names an Event](#a-time-point-that-names-an-event). When it does not resolve, the comparison is unresolved. The view still includes the statement and marks the comparison unresolved, unless another bound of that same range resolves and places the query point outside the range. That bound decides the range: the range does not include the statement, and the unresolved bound is not marked.
- An Assertion that names Events is a claim about them. It is not a substitute for their spans.
- Two statements may contradict. A save keeps both. Nothing in the model detects a contradiction between two sentences, and nothing blocks the writer or the agent over one.

A Property or Assertion means what its `statement` says. The sentence does not change meaning as story time moves. An in-world change is a new record. The older record keeps its sentence, and its spans can be adjusted. `caused_by` is optional. No Event is required for every new statement. Nothing on the new record points at the old one. A link from a statement to the one it replaces is not part of the model, and [future-work.md](future-work.md) holds it.

When a new statement starts at an Event with no `edge`, it starts at that Event's end. An older statement that should hold until that same moment ends on the same Event with `edge: end`. With no `edge` the older statement would end when the Event begins, and neither would be in force while the Event lasts. A range left open stays in force, and two statements that overlap are both in force. That is allowed.

Histories are views over these records. They are not a second object. The persistence doc keeps a separate history of edits, which commit changed which record. That is bookkeeping about the records, not story time, and it is not a second copy of the current state.

```yaml
events:
  - id: event_arrival
    title: Arrival
    when:
      - kind: at
        at: { timestamp: t1 }
  - id: event_the_market
    title: The market
    when:
      - kind: at
        at: { timestamp: t2 }
  - id: event_the_letter
    title: The letter
    when:
      - kind: range
        start: { event_id: event_arrival }
        end: { timestamp: t3 }
  - id: event_mara_leaves
    title: Mara leaves
    when:
      - kind: after
        after: { event_id: event_the_letter }

entities:
  - id: entity_mara
    name: Mara
    properties:
      - id: prop_mara_distrustful
        statement: Mara is generally distrustful of strangers.
        when:
          - kind: range
            start: { event_id: event_arrival }
            end: { event_id: event_the_letter, edge: end }
      - id: prop_mara_cautious
        statement: Mara is cautiously willing to trust strangers.
        when:
          - kind: range
            start: { event_id: event_the_letter }
        caused_by: event_the_letter

arcs:
  - id: arc_mara_leaves
    title: Mara leaves
    description: Mara arrives unwilling to trust strangers. The letter is what changes that.
    event_ids: [event_arrival, event_the_market, event_the_letter, event_mara_leaves]

assertions:
  - id: assertion_mara_john
    entity_ids: [entity_mara, entity_john]
    statement: Mara distrusts John.
    when:
      - kind: at
        at: { event_id: event_the_market, edge: start }
      - kind: at
        at: { timestamp: t4 }
  - id: assertion_letter_follows_arrival
    event_ids: [event_arrival, event_the_letter]
    statement: The letter follows the arrival, and it is what changes Mara's mind.
  - id: assertion_mara_leaves_is_maras
    entity_ids: [entity_mara]
    arc_ids: [arc_mara_leaves]
    statement: Mara's leaving is her journey from distrust toward trust.
```

The ids in the example follow the identity rules below. `t1` and the other timestamp labels stand for ISO 8601 story-time values in order, such as `1847-03-02`. The time points are the objects defined above. `prop_mara_cautious` starts at the letter with no `edge`, which means once the letter is over. `prop_mara_distrustful` ends at the letter with `edge: end`, so it holds until that same moment; with no `edge` it would end when the letter begins. The `at` span on `assertion_mara_john` names an Event, so it gives an `edge`. `event_mara_leaves` has no time. Its `after` span says it does not start before the letter is over, and that is all the story records about when it happens. The example is the shape of the data, not a storage format. It nests each Property under its Entity so the ownership is easy to read. The story document the API returns, imports, and exports is flat: one list per kind of record, with each Property in its own list carrying its `entity_id`. [architecture/application.md](architecture/application.md) defines that document.

## The writer and the agent

Both write the same records.

The writer can create, view, reword, and delete, including wording that is unconventional or poorly formed. A save may refuse a broken reference, an empty required field, or a length cap the implementation has set. It may not refuse a save because the sentence is redundant, broad, or badly written.

An agent-written Property or Assertion should be concise, narrow, and clear. When the world changes, the agent leaves the old sentence in place, adjusts its spans, and creates a new record. The agent does not rewrite the old sentence so that it means something else. A writer's rewrite is a correction of the record. It does not need an Event.

## Identity

Record ids inside a story are readable slugs, minted once and then frozen. Renaming a record does not change its id. Anything that pointed at it keeps pointing at it. An import, and a revert that restores a deleted record, keep the id the record already had; they do not mint a new one.

Mint an id only when the primary text is non-empty. The primary text is the Entity `name`, the Property or Assertion `statement`, or the Event, Narrative Unit, or Arc `title`. A blank create does not mint a placeholder such as `char` or `event`. The screen collects the name or title before the record exists.

The id is a prefix plus a slug of that text:

| Record | Prefix |
| --- | --- |
| Entity | `entity_` |
| Property | `prop_` |
| Assertion | `assertion_` |
| Event | `event_` |
| Narrative Unit | `unit_` |
| Arc | `arc_` |

The slug is lowercase words from the primary text, separated by underscores, capped at the first eight words. An Event titled "The Letter" mints `event_the_letter`. A Property whose statement is "Mara is generally distrustful of strangers, especially men from the capital" mints `prop_mara_is_generally_distrustful_of_strangers_especially_men`. A collision appends `_2`, `_3`, and so on.

A slug minted from a statement can read differently from the sentence after a rewrite. That is acceptable. An agent does not reword a stored statement; it creates a new one and leaves the old. Only the writer edits a sentence in place, so a Property or Assertion slug goes stale only when the writer chose to change the sentence, and the id's job is to stay stable through that, not to describe it.

Version 2 froze slugs the same way, then minted `char` and `char_2` when the screen created a character before anyone typed a name. Those generic ids are the case this rule avoids.

## References

Every id field names a record in the same story.

A refusal that names a record names a stored record by its id. A record a refused save would have created was never stored, so the refusal does not give it an id. It names that write by its position and by the record's primary text.

- A save that introduces an unknown id is refused. The refusal includes the ids that do exist for that kind of record, so an agent can correct itself.
- An Assertion names at least two records, and each of them is an Entity, an Event, or an Arc.
- A Narrative Unit appears in exactly one of the story's `unit_ids` or some unit's `child_ids`. Neither list contains a duplicate. No unit contains itself through `child_ids`. A unit's `type` is `scene`, `section`, or omitted, and the tree rules on `type` in the Narrative Unit section hold. A save that breaks them is refused. The refusal names the unit and `type`.
- A list of ids does not name the same record twice. Besides the unit lists above, this covers an Event's `entity_ids`, an Assertion's `entity_ids`, `event_ids`, and `arc_ids`, an Arc's `event_ids`, and a Narrative Unit's `subject_ids`. A save that repeats an id in one of them is refused. The refusal names the record, the field, and the repeated ids.
- Deleting an Entity deletes the Properties it owns.
- Deleting any record that something else still names is refused. The refusal lists the referring records. The writer or the agent edits or deletes those first. List fields count: an Assertion's `entity_ids`, `event_ids`, and `arc_ids`, an Arc's `event_ids`, an Event's `entity_ids`, a Narrative Unit's `child_ids` and `subject_ids`, the story's `unit_ids`, and any Event id used as a time point.
- Version 2 warned about dangling effect targets and saved anyway. Replay then skipped them. This model has no effect list to skip. A dangling id is refused for the writer and for the agent.

## What the screens show

The records have to be editable as structured fields: Entities and their notes and Properties, Assertions, Events, Narrative Units, Arcs, and the story framing fields. Derived "in force" text is a view. The view is read-only.

Two pictures are part of the model, whatever widget draws them:

- Events arranged in story time from the spans in `when`. A `range` is a stretch between the bounds that resolve. Each `at` is its own point, with nothing drawn between separate points. An Event with no time that resolves to a timestamp is not on that picture's axis. It is listed apart, and where order spans relate those Events, the list follows the order they give. An order span does not give an Event a position among the dated ones. Selecting an Event opens it for editing. A relationship between Events is an Assertion, edited with the other Assertions.
- Arcs laid over those Events, so a thread shows the Events that belong to it.

Version 2 drew a graph of typed edges between Events and offered connect actions for those edges. This model arranges Events from their spans and shows Arcs over them. The widget is the one [ui/timeline.md](ui/timeline.md) chooses.

[ui.md](ui.md) lists the views that are built and what each must answer. The service resolves the spans to timestamps and computes the in-force view, and a view draws the result, so the agent's read tools and the screens read story time by one implementation of the rules above. Records are edited in the detail panel, and the framing on the records view, as [ui.md](ui.md) says. One of the views is a graph of every record and the references between them. That graph shows the id fields in [How the records connect](#how-the-records-connect). It is not version 2's graph of typed edges, and it adds no edge record to the model.

## Locations

A place is an Entity. An Event can name it. Routes, travel times, character whereabouts, and a scrubber for moving through a place belong to the Story Space & Timeline project. They are not records in this model. Which fields that project would own is decided if it is brought in, as [future-work.md](future-work.md) says.

## Where version 2's mechanisms went

Version 2 stored characters, world facts, and world-state entries as different types, and derived the state at a timeline position by replaying effects and intimacy signals over baselines. Chronology was four edge types between Events. Scenes were the prose unit and pointed at the Events they enacted.

This model keeps stable ids, Events as things that happen, and a split between world time and the order the story is told. State at a time is the in-force view over Properties and Assertions. Relationships, including a cause between Events, are Assertions. Story time is the span list on an Event, and an order between two Events with no time given is an order span in that list. Threads are Arcs. Presentation is a Narrative Unit. There is no replay, no signal record, no derived rank, and no edge record between Events.

Version 2's character identity fields (traits, appearance, background, voice), its world-fact tags, and its world-state kinds (pressure, thread, consequence) are not fields here. The same content is written as Properties and Assertions, which cover those cases without a fixed field set.

## Open modeling questions

No question about the model is open for the proof of concept. These are revisions a story may need later. None is planned, and [future-work.md](future-work.md) holds them:

- Whether the in-force view reads an order span, so a claim that starts at an Event with only an order can be compared with a later moment.
- Whether the timeline draws an Event that has only an order on its axis, between the moments its spans allow.
- Whether a `range` that ends before it starts through Events is refused, as an order the timestamps contradict is.
- Whether a stricter overlap rule replaces the in-force view above.
- Whether statements gain a marker for objective fact, belief, or plan. The model has no such marker. Adding one later must not block a writer's edit.
- Whether an Assertion's references need roles.
- Whether Properties should ever link to other Properties, or whether a change should propagate on its own. They do not. `supersedes`, which named the statement a new one replaced, was removed.
- Whether a story-specific calendar is ever added as a new kind of time point. The model uses the ISO 8601 timestamp above.
- Whether an Event can be recorded as happening once at an unknown moment inside a window. It would be a new kind of span.
