# Application layer

This is what the Python API does and what the frontend gets from it. The API is the service every request enters: it turns a request into a user, checks ownership, calls the stores and the Story Bible layer, builds and invokes agents, streams a turn, delivers a stop, and runs the background routines. The frontend is a separate build that speaks only this contract. It never opens a store, never builds an agent, and never holds a secret.

This doc owns the contract and the service. It does not own the subsystems it calls. The Story Bible doc owns the rules a commit checks; the persistence doc owns the commit and the stores; the agents doc owns the tools and what a cancelled turn leaves in the thread; the model-configuration doc owns configs and the agent builder; the logging doc owns the call record; the evaluations doc owns the run. Where this doc names one of their rules, it is saying where the API calls it, not restating it.

The shape is a Python API with a separate frontend, a turn as a job with a durable row and a row-based stop, a stream of typed events over SSE, and the background routines in the service process. [The frontend](#the-frontend) says what the frontend is built with. How a hosted request authenticates is placed here and not chosen. It waits with hosting, in [future-work.md](../future-work.md).

## The service

The service is one Python process: an ASGI application serving HTTP and SSE, with the turn tasks, the heartbeat, the retention routine, and the evaluation runner as tasks on its event loop. There is one kind of process, and one `instance_id` per process, generated at start and stamped on every call record, turn row, and run row it writes. The application is FastAPI, served by Uvicorn, and the stream uses FastAPI's `EventSourceResponse`. The rest of the stack is listed in `AGENTS.md` at the repository root. The contract below does not depend on the framework.

Locally the service also serves the built frontend as static files from the same port, so the local app is one process started by one command, and the frontend and the API share an origin. Hosted, Railway runs the same process. Whether the hosted frontend is served from the service or from a static host is a deployment detail; the API does not change.

The service holds no story state between requests. A story lives in the store and changes only by a commit. The in-process state the service does keep is the set of running turn tasks and their event buffers, and both are allowed to die with the process, as [A turn](#a-turn) says. Nothing above a row is relied on for consistency.

Version 2's application was the NiceGUI process. The UI framework owned the wire, the chat ran as a task inside it, and background work was tracked by a process-wide singleton whose records lived in memory. The screen polled that singleton on a timer. That tied the application to one process and one framework, and the framework got in the way of the visualizations. It is the shape this design declines. What that design had right, an `asyncio` task for the chat turn and a live buffer a page could re-attach to on mount, is kept here as the turn task and the replay buffer.

## A request becomes a user

Every request is resolved to a `user_id` at the edge, before any handler, store, or agent is touched. The handler receives that id and passes it on every store call, as the persistence doc requires. There is no user id in a URL or a request body. A request that names a story, a conversation, a config, or a run is acting as the resolved user, and the store's ownership check decides whether that user may see it.

The resolver is an adapter chosen when the service starts:

- The local resolver returns the one implicit user, created on first run. Every request is that user. There is no login screen.
- The hosted resolver turns a credential on the request into a `user_id`, or rejects the request with `401`. Which credential, and which provider issues it, is decided when hosting is built. The adapter's output is the same `user_id` the local resolver returns, and nothing below the edge knows which resolver ran.

The service refuses to start with the local resolver unless it is configured as a local install. A hosted deployment that forgot to configure authentication fails at startup rather than serving every request as the implicit user.

Ownership is the persistence doc's rule: a story, a conversation, a config document, a fixture, a set, a batch, and a run belong to one user, and a store call by another user does not return them. The API reports a resource the acting user does not own as `404`. For the acting user, it does not exist. An evaluation run's story belongs to the evaluation user in that doc. The local resolver never returns that user, so the story list and a story read do not include the run's story.

## The contract

The contract is JSON over HTTP, plus one SSE stream for a turn. Ids are opaque strings. Times are ISO 8601 in UTC. The paths below are the working names. The service serves them under the prefix `/api`, which leaves the rest of the port for the built frontend. The resources and their outcomes are the contract.

A request body is validated against a schema before the handler runs. A body the schema rejects is `400`, naming the field. A schema the body passes and a rule then refuses is the subsystem's outcome, mapped as follows.

A commit has three outcomes in the persistence doc, and the API returns them as three responses:

| Outcome | Status | Body |
| --- | --- | --- |
| Committed | `200` | The `commit_id` and the new revision of every row the commit touched. For a create, the minted id. |
| Refused | `422` | The refusal from the Story Bible layer: the message, the field or record it names, and the legal ids for that kind. Nothing was written. |
| Conflict | `409` | The rows that moved since the request's revisions, each with its current state. Nothing was written. |

A busy error that outlives the store's retries is `503`, and the frontend may retry. The frontend holds the writer's edit on the screen through all four, as the persistence doc requires, and shows the current record beside the edit on a conflict.

The `400` body is `{ "detail": [...] }`, one entry per rejected value. An entry has exactly three keys: where it is in the request (`loc`), a message (`msg`), and an error type (`type`). It does not echo the request. One mistake produces one entry. The `404` and `503` bodies are `{ "detail": "..." }`, one sentence. The OpenAPI document lists, for each path, the statuses that path returns and no others. Every field of a record, a write, and a response, and every parameter, carries a description in that document, taken from this doc and from [story-bible.md](../story-bible.md), so a reader that has not read them can see what `when`, `edge`, `after`, `before`, and `caused_by` mean.

### Stories

The first endpoints. The story endpoints, the commit, import, the Event times, the statement times, the in-force view, the in-force stretches, the history, the revert, and the export are built, with the frontend that calls them. Until the agent exists, every commit is a hand edit, an import, or a revert.

| Method and path | What it does |
| --- | --- |
| `GET /stories` | The acting user's stories: id, title, created and updated times. The store's `list`. |
| `POST /stories` | A new empty story. The store's `create`. Returns the story as `GET /stories/{story_id}` would. |
| `GET /stories/{story_id}` | The whole story document, every record with its revision, from one `load`. This is what the frontend draws from. The revisions are what its next commit carries. |
| `GET /stories/{story_id}/framing` | The framing fields, `unit_ids`, the story's `revision`, and a count of records per kind. A client needs that revision for `set_story` without loading the document. [Reads of part of a story](#reads-of-part-of-a-story). |
| `GET /stories/{story_id}/records` | The id, the kind, and the primary text of each record of one kind, in document order. The `kind` query is required. [Reads of part of a story](#reads-of-part-of-a-story). |
| `GET /stories/{story_id}/records/{record_id}` | One record, with its revision and its kind. An Event also carries `orders_from_others`. An unknown record is `404`. [Reads of part of a story](#reads-of-part-of-a-story). |
| `GET /stories/{story_id}/records/{record_id}/named-by` | Each record that names this one, with its kind, its primary text, and the fields that name it. The story is included when `unit_ids` names it. [Reads of part of a story](#reads-of-part-of-a-story). |
| `DELETE /stories/{story_id}` | Removes the story, its records, its history, and its conversations with their threads. The store's `delete`. A story with a running turn is refused with `409` and that turn's id, as a conversation is. |
| `GET /stories/{story_id}/event-times` | The story's Events in story time: for each span of each Event, the timestamp each point and bound resolves to, or the reason it does not. [The Event times](#the-event-times) below. |
| `GET /stories/{story_id}/statement-times` | Each Property and each Assertion in story time, in the same point shape as the Event times. [Statement times](#statement-times) below. |
| `GET /stories/{story_id}/in-force` | The Properties and Assertions in force at one query point, with each comparison that did not resolve marked. Each statement carries its text and the ids it is about, and a repeatable `about` query limits the list. [The in-force view](#the-in-force-view) below. |
| `GET /stories/{story_id}/in-force-stretches` | The stretches of story time in which one Entity's in-force set stays the same, and the statements in each. [The in-force stretches](#the-in-force-stretches) below. |
| `POST /stories/{story_id}/commits` | One commit. Its source is `user`, or `api` when the body carries a `run_id`. The body is an ordered list of writes: create, update, or delete of one record, or a change to the framing fields or `unit_ids`, each update and delete carrying the revision the frontend loaded. A later write may name what an earlier one created. The three outcomes above. |
| `GET /stories/{story_id}/history` | The commit records, newest first. Each is the commit record without `user_id` and `story_id`, and each change carries its before and after. Filters on source, `thread_id`, `run_id`, and a time range. [The history](#the-history) below. |
| `POST /stories/{story_id}/revert` | A revert commit. The body is `{ "commit_ids": [...] }`, with at least one id, or `{ "turn": {...} }` to undo a whole turn, and a `run_id` when a client that is not the app's screens sends it. One commit; it lands whole or not at all. [The revert](#the-revert) below. |
| `GET /stories/{story_id}/export` | The story's export document, as the persistence doc defines it. No revisions, no history, no conversations, no application data. |
| `POST /stories/import` | A new story from an export document. The import is a commit; a refusal is `422` and nothing is created. A schema version that does not match is that refusal. Returns the new story. A `run_id` query parameter marks an import a client that is not the app's screens made. |

The pictures load the whole document, because `GET /stories/{story_id}` is one consistent snapshot and the frontend edits from it. A client that needs part of a story, an agent among them, uses the reads in [Reads of part of a story](#reads-of-part-of-a-story). Each is a projection of one `load`, not a new store operation.

#### The story document

The story read, the import, the export, and an evaluation's bible copies use one document shape. It is flat:

| Field | Contents |
| --- | --- |
| `schema_version` | The version of this shape. `1`. The order spans do not change it. They add kinds of span to `when`, a document written before them is still valid, and a new version would make the import refuse every export made so far. The brief is the same. A unit written before it has an empty brief, and the version stays 1 for that reason. `type` is the same. A unit written before it is an ordinary unit, and the version stays 1. |
| `title`, `description`, `premise`, `tone`, `themes`, `writing_style` | The framing fields. Each is text, and each may be empty. |
| `unit_ids` | The top-level Narrative Units in reading order. |
| `entities`, `properties`, `assertions`, `events`, `units`, `arcs` | One list per kind of record, each record with the fields [story-bible.md](../story-bible.md) gives that kind. |

A Property is in `properties` and carries its `entity_id`. It is not nested under its Entity. The lists match the store's row per record, and a record read from the document has the same fields as one sent in a write. Within a list, records are in the order they were created.

`GET /stories/{story_id}` returns that document plus the story's `id`, its `revision`, its created and updated times, and a `revision` on each record. The import and export document has none of those: no story id, no revisions, no times.

#### Reads of part of a story

These reads are projections of one `load`. An unknown story is `404`. A missing or rejected query is `400` in the schema-error shape.

`GET /stories/{story_id}/framing` returns the framing fields and `unit_ids`, the story's `revision`, and `counts`, one integer per kind: `entity`, `property`, `assertion`, `event`, `unit`, and `arc`.

`GET /stories/{story_id}/records` takes `kind`, one of those six. It returns `records`, each entry the record's `id`, its `kind`, and its primary text, in the order the story document lists that kind. The primary text is the one the identity rules name.

`GET /stories/{story_id}/records/{record_id}` returns that record's fields, its `revision`, and its `kind`. An Event also carries `orders_from_others`. A record that is not in the story is `404`, with a sentence that the record was not found. That is a different sentence from an unknown story.

`orders_from_others` has one entry for each order span on another Event whose time point names this Event. An entry has:

| Field | Contents |
| --- | --- |
| `holder_id` | The Event that stores the span. |
| `relation` | `before` or `after`, read from this Event. The holder storing `after` this Event is `before` from this side. The holder storing `before` this Event is `after`. |
| `this_edge` | The end of this Event the point uses: the stored `edge`, or `end` when the holder stores `after` and gives none, or `start` when the holder stores `before` and gives none. |
| `holder_edge` | The end of the holder the span constrains: `start` for an `after` span, `end` for a `before` span. |
| `span_index` | The span's position in the holder's `when` list. |

A span whose point is a timestamp does not name an Event and is not listed. The spans this Event stores stay in its own `when`. Another kind of record has no `orders_from_others`.

`GET /stories/{story_id}/records/{record_id}/named-by` returns `records`. Each entry is a record that names this one: its `id`, its `kind`, its primary text, and `fields`, the names of the fields that contain this id. A time point in `when` counts as the field `when`. The story is an entry when `unit_ids` names this record: `id` is null, `kind` is `story`, the text is the story's title, and `fields` is `unit_ids`. A record nothing names returns an empty list. An unknown record is the same `404` as the record read.

#### The Event times

The service resolves story time, and the frontend lays the result out. The reason is the agent. The owner wants an agent to be able to reason about when Events happen and where a new one could go, as the writer does on the timeline, and an agent cannot use a screen. Resolving in the frontend was set aside because the agent's read tools would then need the same rules written a second time in Python, and the two could drift.

The Story Bible layer resolves each Event's spans from one `load`, by the rules in [story-bible.md](../story-bible.md), and `GET /stories/{story_id}/event-times` returns the result. The timeline in [ui/timeline.md](../ui/timeline.md) draws from it, and the agent's read tool that tells it when Events happen returns the same result. The frontend does not resolve a time point itself.

The body is `{ "events": [...], "untimed_order": [...] }`. `events` has one entry for each Event, in the order the story document lists them. An entry has the Event's `id` and its `spans`, one for each span in the Event's `when` list, in the stored order. An Event with an empty `when` has an empty `spans`. `untimed_order` is described under [Events with an order and no time](#events-with-an-order-and-no-time) below.

A span has its `kind` and one entry for each point it stores: `at` on an `at` span, `start` and `end` on a `range`, `after` on an `after` span, and `before` on a `before` span. A bound the span does not store is absent here too. Each point has:

| Field | Contents |
| --- | --- |
| `point` | The time point as stored: `{ timestamp }`, `{ event_id }`, or `{ event_id, edge }`. |
| `edge` | For a point that names an Event, the end of that Event the point was read as: `start` or `end`. It is the stored `edge`, or the one its place in the span gives when none is stored. Absent for a timestamp. |
| `timestamp` | The value the point resolves to, as `YYYY-MM-DDTHH:MM:SS`, so two values compare as text. Null when it does not resolve. A point stored as a timestamp always resolves, to that value. |
| `unresolved` | Null when the point resolves. Otherwise a reason code, and the ids of the Events followed to reach the one that stopped the chain. |

A `range` whose two bounds resolve with the start after the end carries `ends_before_start` as true. A save does not refuse that range when a bound is an Event, which the Story Bible doc lists as a known issue, and this is where it is reported.

The reason codes follow the Story Bible doc's rule for a time point that names an Event:

| Code | The chain stopped at an Event that |
| --- | --- |
| `no_time` | Has no time span: an empty `when`, or only order spans. |
| `several_spans` | Has more than one time span, so it has no single start or end. |
| `bound_absent` | Is a period whose `start` or `end`, whichever the point means, is not recorded. |

The result is computed on each request and is not stored. It has no revision. The frontend loads it with the story and loads both again after a commit. An unknown story is `404`.

##### Events with an order and no time

An order span, `after` or `before`, is in `spans` like any other span, and its point is read by the same rules. With no stored `edge`, a point that names an Event is read as that Event's end on an `after` span and as its start on a `before` span, as the Story Bible doc says. The `timestamp` on that point is the time the Event does not start before, or does not end after. It is not a time the Event has, and a reader does not place the Event there.

`untimed_order` lists the ids of the Events that have no time span and that an order span connects: each one holds an order span, or is named by one. They are in an order that breaks none of the story's order spans, followed through any Event between them, dated or not. Where the spans leave two of them unordered, they are in the order the story document lists them. An Event with an empty `when` that no order span names is not in the list.

The service computes this list for the same reason it resolves a time point. The timeline draws it, and an agent's read of the order of Events returns it, so the order is worked out once.

#### Statement times

The same resolving covers a Property or an Assertion. `GET /stories/{story_id}/statement-times` returns it, from one `load`. The entities view in [ui/entities.md](../ui/entities.md) draws each span from it. An agent's read that needs a statement's time returns the same result. The frontend does not resolve a time point itself.

The body is `{ "properties": [...], "assertions": [...] }`. Each list is in the story document's order. An entry has the record's `id` and its `spans`, one for each span in its `when`, in the stored order. An empty `when` has an empty `spans`.

A span has the same shape as a span in [The Event times](#the-event-times): its `kind`, one entry for each point it stores, and `ends_before_start` on a `range` whose two bounds resolve with the start after the end. The point fields, the normalised timestamp, and the reason codes are the ones that section states. A bound the span does not store is absent here too.

The result is computed on each request and is not stored. An unknown story is `404`.

#### The in-force view

[story-bible.md](../story-bible.md) owns which Properties and Assertions are in force at a query point. The service computes that reading from one `load`, by those rules and by the resolving above, and `GET /stories/{story_id}/in-force` returns it. The entities view lists the part that belongs to the Entity on screen. The agent's read tool that asks what holds at a time returns the same result. The frontend does not decide what is in force.

The query point is one of these, and not both:

| Query | Meaning |
| --- | --- |
| `timestamp` | A story-time timestamp, in the same forms as a stored timestamp. A date alone is the start of that day. |
| `event_id` and `edge` | An Event, and which end of it. `edge` is `start` or `end`. A query sits in no span, so no edge is implied by where it stands. |

Giving neither, or both a timestamp and an event id, or an event id with no edge, or a timestamp or an edge the schema rejects, is `400` in the schema-error shape. An `event_id` that is not an Event in the story is the same `400`. An unknown story is `404`.

The body has `query` and `statements`. `query` is the point as given, read like a point in the Event times: the point itself, the edge it was read as (null for a timestamp), the normalised timestamp, and the unresolved reason when it does not resolve.

`statements` lists the Properties and Assertions the reading includes, the Properties in document order and then the Assertions in document order. An entry has the record's `id`, its `kind` (`property` or `assertion`), its `statement` (the text), `about`, and `unresolved`. `about` is the ids the statement is about: a Property's Entity, or an Assertion's `entity_ids`, `event_ids`, and `arc_ids`, in that order and without duplicates. `caused_by` is why the claim changed, and it is not in `about`. `unresolved` is the comparisons on that statement that did not resolve. Each of those names the span by its position in `when`, the bound (`start` or `end`), and the reason a point carries, a code and the Event ids followed. `unresolved` is empty when every comparison that the reading used had resolved.

A repeatable `about` query limits `statements` to the entries whose `about` contains one of the given ids. Omitted, the list is every statement the reading includes. Each value must be an Entity or an Event in the story. An id that is neither is `400` in the schema-error shape. The filter does not change which statements are in force. It drops entries after the reading.

A statement the reading includes only because a comparison did not resolve is in the list, with that comparison in `unresolved`. A range that also covers the point does not remove those marks: the statement is in force, and the comparison that did not resolve is still reported. A range whose resolved bound places the point outside it contributes nothing. The statement is not included on that range's account, and the range's other bound is not marked when it fails to resolve. That is the Story Bible doc's rule for an unresolved comparison.

When the query point itself does not resolve, there is no timestamp to compare against. `statements` then lists only the statements that hold with no comparison to make: an empty `when`, and a `range` with neither bound. The reason is on `query`.

The result is computed on each request and is not stored. It has no revision.

#### The in-force stretches

The entities view asks where one Entity's in-force set changes. `GET /stories/{story_id}/in-force-stretches` takes `entity_id` and returns those stretches, from one `load`, by the same rules as [the in-force view](#the-in-force-view). The view lists them. It does not decide the stretches, and it does not offer a timestamp that is not one of their bounds. A caller that names a single time still uses `in-force`.

A stretch is the time before the first resolved bound, the time from each bound until the next, and the time from the last bound onward. The bounds are the resolved starts and ends of the ranges on this Entity's Properties and on the Assertions that name it. An `at` span is not a bound. A bound that does not resolve is not a bound. A range with a start and an end therefore contributes the stretch before the start, the stretch from the start until the end, and the stretch from the end onward, unless another bound falls inside one of those and the statements there differ. Two successive stretches whose statements are the same, unresolved marks included, are returned as one.

The body is `{ "entity_id": "...", "stretches": [...] }`. `stretches` has at least one entry. Each stretch has `start`, `end`, and `statements`. `start` and `end` are each a normalised timestamp or null. A null `start` means the stretch begins before every bound. A null `end` means it runs on with no further bound. Both null means the Entity has no resolved bound, so the one stretch covers the whole story. `statements` has the same shape and order as in the in-force view, including the statement text and `about`, and it is already limited to this Entity.

A missing `entity_id`, or one that is not an Entity in the story, is `400` in the schema-error shape. An unknown story is `404`.

The result is computed on each request and is not stored. It has no revision.

#### The commit body

The body of `POST /stories/{story_id}/commits` is `{ "writes": [...] }`, at least one write, applied in order. Each write has an `op`:

| `op` | Fields | Effect |
| --- | --- | --- |
| `create` | `kind`, `fields`, and optionally `ref` | Creates one record. `kind` is `entity`, `property`, `assertion`, `event`, `unit`, or `arc`. `fields` are that kind's fields without `id`. The commit mints the id. |
| `update` | `kind`, `id`, `revision`, `fields` | Changes the fields named in `fields` on one record. A field left out keeps its value. The `id` does not change. |
| `delete` | `id`, `revision` | Deletes one record. Deleting an Entity deletes its Properties. |
| `set_story` | `revision`, `fields` | Changes the framing fields or `unit_ids` named in `fields`. `revision` is the story's. |

`revision` is the one the frontend loaded for that record or for the story. If the stored revision is different, or the record is gone, the commit is a conflict.

An agent outside the app sends this same body, with the revision it read for each record it updates or deletes. There is no form of the endpoint that leaves the revision out. An outside agent holds what it read between requests, as the frontend does, and a write with no revision would replace a hand edit made in between without either side being told. The app's own tools use the same commit and differ only in where the revision comes from: a tool takes none from the model, and guards with the revisions of the snapshot it loaded for that call, as [agents.md](agents.md) says.

The body may also carry `run_id`, a non-empty string the client chooses. It is how a client that is not the app's screens marks its commits. A commit whose body has a `run_id` is recorded with source `api` and that `run_id`. A commit whose body has none is recorded with source `user`, a hand edit. An agent outside the app gives a `run_id` on every commit, and gives the same one to every commit of one piece of work, so the history tells its commits from hand edits and shows what that piece of work changed. The service does not interpret the id. The local install resolves every request to one user, so the body is the only place a request can say where it came from. An empty `run_id` is `400`. A request cannot claim another source: `tool`, `import`, `draft`, `revert`, and `eval` are written by the service's own paths.

A revert and an import take a `run_id` too, with the same meaning, and an empty one is the same `400`. The revert carries it in its body, beside `commit_ids`. The import's body is the story document, which has no place for it, so the import takes it as a query parameter: `POST /stories/import?run_id=...`. The source of those commits stays `revert` and `import`, because the source says what the commit did. The `run_id` on the record says a client of the API made it. A revert or an import with no `run_id` is the writer's. An agent outside the app gives the `run_id` of the piece of work on these as it does on a commit, so everything that piece of work did to a story carries one id.

A create may carry a `ref`, a label the caller chooses. A later write in the same body names that record as `@label` wherever an id goes: in a field that holds an id, in a list of ids, in a time point's `event_id`, or as the `id` of an `update` or `delete`. The commit puts the minted id in its place before it checks the rules. An `update` or `delete` whose `id` is a ref carries no `revision`, because the record did not exist when the frontend loaded. A label no earlier create in the body carries is a refusal. This is how an Entity and its first Property land in one commit, and how a Narrative Unit is created and placed in `unit_ids` or a `child_ids` list in one commit, which it has to be, because a unit outside every list is refused.

The `200` body has the `commit_id`, the new `revision` of each record the commit created or updated, the story's new `revision` when the commit changed the story's own fields, the ids it deleted, and a `created` list with the `kind`, the minted `id`, and the `ref` of each create, in order. A commit whose writes leave the story as it was writes no commit record, and returns `200` with a null `commit_id`.

The `422` body has a message and a list of problems. Each problem has a code, a message, and what applies of: the record and the field, `write_index`, the ids at fault, the legal ids for that kind, and the referring records. Every problem from a commit that carried writes has `write_index`, the position of the write it belongs to, counting from zero. The position is the first write after which the problem is present and stays present. The document is checked after each prefix of the writes, and the problem is attributed to the earliest prefix that shows it and that every later prefix still shows. That attributes a problem on a record the commit did not write, and it runs only on the refusal path. An order span on one Event can be contradicted by a new date on another, and the problem then names the Event that holds the span, with `write_index` on the write that set the date, the Events on the chain between the two timestamps as the ids at fault, and both timestamps in the message. There is one such problem for each order span on that chain. The ids are those Events in the order the check walked them, including the Events the timestamps come from. Import and revert carry no writes, and a problem of theirs keeps `write_index` null.

A problem on a record a refused create would have minted does not carry that id. The id was never stored. `record_id` is null, and `write_index` names the create. Where another problem would have named that record, the refusal writes the create's `ref` as `@ref` when the create carried one. With no `ref`, the id is left out of the id lists, and the message names the write's position and the record's primary text. No minted id appears anywhere in the body.

The `409` body lists the rows that moved, each with its current fields and revision, or marked as gone.

The import does not use refs. Its ids come from the file.

#### The history

`GET /stories/{story_id}/history` returns a list of the story's commit records, newest first. Each entry is the commit record in the persistence doc without `user_id` and `story_id`: `commit_id`, `committed_at`, `source`, `thread_id`, `run_id`, `tool_call_id`, `reverts`, and `changes`. A change has the record id, the kind, the operation, and the fields before and after, as that doc says. A change on the story row has a null record id and kind `story`.

The read takes filters as query parameters, and each one narrows the list: `source`, which may be given more than once; `thread_id`; `run_id`; and `from` and `to`, two timestamps that keep the commits at or after `from` and before `to`. An empty `thread_id` or `run_id` keeps the commits that have none. A value that is not a source, or not a timestamp, is `400`, and so is a timestamp with no time zone, because a commit's time is an instant. An unknown story is `404`.

The list is flat. A group is the commits that share a `run_id` that is not empty and the same `thread_id`: one turn of the app's agent when `thread_id` is set, and one piece of a client's work when it is empty. A scene run is one of those turns. Its commits have source `workflow`, and its `thread_id` is the scene turn's id, as the persistence doc says. The reader groups them, and the history view does. Nesting the groups in the response was set aside, because the two ids are already on every commit, and a flat list is what a client, the agent's history tool, and the filters all read. A filter on `thread_id` and `run_id` returns one group.

#### The revert

The body of `POST /stories/{story_id}/revert` is `{ "commit_ids": [...] }`, with at least one id. An empty list is `400`. The body may also carry the client's `run_id`, as [The commit body](#the-commit-body) says. That `run_id` marks the revert itself. It does not choose what is undone. The body is instead `{ "turn": { "thread_id": "...", "run_id": "..." } }` to undo a group, as [The history](#the-history) defines one. `thread_id` is empty or left out for one piece of a client's work. The turn is named in a field of its own, so its `run_id` and the client's do not share a name. A body with both `commit_ids` and `turn`, or with neither, is `400`. The service undoes the group's commits, a revert among them included, and leaves out the ones a revert outside the group already undid, as the persistence doc says, in one revert commit. A turn with no commit in this story is `422` in the refusal shape, with code `unknown_turn`. A turn with nothing left to undo, because its commits are undone already or undid each other, is `422` with code `nothing_to_revert`, and the problem carries the group's commit ids.

The named commits are undone newest first, as the persistence doc says, whatever order the ids are given in. The `200` body is the commit body. `created` lists the records the revert recreated, each with its `kind`, its original `id`, and `ref` null.

A commit id that is not a commit of this story is `422` in the refusal shape: one problem, code `unknown_commit`, and the ids that are not. Nothing was written. A refusal from the rules is the commit's `422`, and a conflict is the commit's `409`. An unknown story is `404`. A busy error is `503`.

### Conversations, turns, configs, the key, and calls

The arc chat is the first endpoint that streams and the first that has to carry a stop to a running turn. The conversation and turn endpoints, the config endpoints, the key, and the model list are built. 
| Method and path | What it does |
| --- | --- |
| `GET /stories/{story_id}/conversations` | The conversation rows for a story, newest first: id, workflow (`chat` or `narrative`), created time, and the latest turn's id and status, with `interrupted` beside the status. `workflow` filters to one. The chat view asks for the agent the writer has selected and shows the first. |
| `POST /stories/{story_id}/conversations` | A new conversation row on this story for the acting user. The body is `{ "workflow": "chat" }` or `{ "workflow": "narrative" }`. Omitted, the workflow is `chat`, so a client written before the field still starts an arc conversation. The thread is created when the first turn runs. This is the chat view's "start a new conversation" for the selected agent, and the new row is then the latest of that workflow. |
| `GET /conversations/{conversation_id}` | The row, the latest turn's id and status, with `interrupted` beside the status, and the transcript: the thread's messages in order, as items of type `user`, `assistant`, `tool_call`, `tool_result`, and `commit`. The first two carry `text`, and the last three carry the fields of the stream's events of the same name. A `commit` item follows the result of the tool call that made it, as the event does, so a transcript read later names the same records the stream did. A `user` item is what the writer typed, without the note about what they had open. There is no system message in the thread, and none is projected. Reading a transcript needs no API key. |
| `DELETE /conversations/{conversation_id}` | Removes the row and the thread. A conversation with a running turn is refused with `409`. |
| `POST /conversations/{conversation_id}/turns` | Starts a turn on that conversation. [A turn](#a-turn) below. |
| `POST /stories/{story_id}/units/{unit_id}/prose` | Starts a scene run on that scene or section. [A scene run](#a-scene-run) below. |
| `GET /stories/{story_id}/turns` | The story's turns, newest first: id, workflow, status, with `interrupted` beside the status, `unit_id` (empty for a chat turn), and `conversation_id` (empty for a scene run). `workflow` filters to one. The story page uses it to find a scene run that is going. |
| `GET /turns/{turn_id}` | The turn row, with `interrupted` derived from the heartbeat. |
| `GET /turns/{turn_id}/events` | The SSE stream. [The stream](#the-stream) below. |
| `POST /turns/{turn_id}/stop` | Requests a stop. [The stop](#the-stop) below. |
| `GET /configs`, `GET /configs/{config_id}`, `PUT /configs/{config_id}`, `DELETE /configs/{config_id}` | The config store's list, get, save, and delete, with the model-configuration doc's rules: a role is edited in place and a delete restores its seed. |
| `GET /configs/nodes` | The node registry: each node id, its label and description, its default role, and the acting user's selection, resolved. The selector is drawn from this. |
| `PUT /configs/nodes/{node_id}` | The store's select. An unknown node or a missing config is `422`. |
| `GET /configs/export`, `POST /configs/import` | The config document as one JSON file, under that doc's import rules. |
| `GET /key` | Whether the acting user has an API key stored. Never the key. |
| `PUT /key` | The secrets store's `set`. The body is the key; the response says it is set. |
| `DELETE /key` | The secrets store's `delete`. |
| `GET /models` | The OpenRouter model catalog, each model's id and display name, fetched by the service. The config editor's model field is filled from it. |
| `GET /calls` | The call list, newest first, with the logging doc's filters. Each `running` record carries `interrupted`, derived by the API from the heartbeat rows so the frontend never reads them. [The call list](#the-call-list) says what a row carries and how the list is read in pages. |
| `GET /calls/{call_id}` | One record, whole, with the prompt as structured messages, and with `interrupted` and `tokens` as the list gives them. The frontend escapes markup before rendering. A call this user does not own is `404`. |
| `DELETE /calls` | The user's "clear log": the persistence doc's one deletion routine, for this user's uncited records. The response is `200` with `deleted`, the number of records removed. |

The heartbeat is not an endpoint. It is a routine in [Background routines](#background-routines), and `interrupted` on a turn or a call is the API reading what it wrote.

### The call list

`GET /calls` returns summaries and not records. A model call's record carries its whole prompt, and the local log has no cap, so a list of records would send every prompt of every call. The owner chose summaries read in pages over whole records. The record is at `GET /calls/{call_id}`.

The filters are the logging doc's: `run_id`, `thread_id`, `workflow_run_id`, `story_id`, `workflow`, `node_id`, `config_id`, `kind`, and `parent_call_id`, each a query parameter that matches by equality. `limit` is how many summaries to return, 100 when it is not given and 500 at most. The response is `calls`, newest first by `started_at`, and `next_before`. `next_before` is null when no older call matches. Otherwise it is given back as `before`, with the same filters, to read the next page. It is opaque to the client, and a `before` the service did not issue is `400`. A call that starts between two pages is not in the second, and none is listed twice.

A summary has `kind`, and the fields of that kind that are not a body:

| Kind | Fields |
| --- | --- |
| Both | `call_id`, `kind`, `status`, `interrupted`, `started_at`, `finished_at`, `duration_ms`, `run_id`, `thread_id`, `workflow_run_id`, `story_id`, `workflow`, `node_id`, `config_id`, `instance_id`, `error`. |
| `model_call` | `config_model`, `model`, `tokens`, and `requested_tools`, the names of the tool calls the model asked for, in order. |
| `tool_call` | `parent_call_id`, `tool_call_id`, `tool_name`. |

`interrupted` is true for a `running` record whose instance has no recent heartbeat, under the persistence doc's rule, and false for every other record. A tool record is written finished, so it is never interrupted.

`tokens` is `input`, `output`, `reasoning`, `cached_input`, and `total`, each a number or null. The service fills it by the logging doc's rule, the record's `usage` first and the provider's usage in `response_metadata` when `usage` is empty, so a client and the view read one answer. It is null when the record has neither.

The prompt, the response, the arguments, and the result are bodies, and are only on the record.

#### Configs, the key, and the model list

[model-configuration.md](model-configuration.md) owns the config document, the roles, the registry, and the rules. This section is the shape those take on the wire.

A config on the wire has the fields that doc gives a config, and `is_role`, which is true for the four roles. `GET /configs` returns `{ "configs": [...] }`: the four roles in the order that doc lists them, then the other configs by name. `GET /configs/{config_id}` returns one config, and an id the document does not have is `404`.

`PUT /configs/{config_id}` creates or updates the config with that id and returns it. The body is the config's fields without `id` and without `is_role`. The client chooses the id of a new config. An id is 1 to 64 characters, lowercase letters, digits, `-`, and `_`, and starts with a letter or a digit. `nodes`, `export`, and `import` are not ids, because they are paths here. An id or a body the schema rejects is `400`.

`DELETE /configs/{config_id}` returns `204`. On a role it restores the seed. On any other config it removes it and drops the selections that pointed at it. An id the document does not have is `404`.

`GET /configs/nodes` returns `{ "nodes": [...] }`, one entry for each registered node, in registry order: `node_id`, `label`, `description`, `default_config_id`, and `config_id`, the config that node resolves to for the acting user. `PUT /configs/nodes/{node_id}` takes `{ "config_id": "..." }` and returns that node's entry. An unknown node, or a config the document does not have, is `422` with `{ "detail": "..." }`, one sentence that names which.

`GET /configs/export` returns the config document, the JSON that doc shows. `POST /configs/import` takes that document as its body, replaces the acting user's document under that doc's import rules, and returns the stored document. A body that is not that document is `400` in the schema-error shape.

`GET /key` returns `{ "set": true }` or `{ "set": false }`. `PUT /key` takes `{ "key": "..." }` and returns `{ "set": true }`. Whitespace around the key is removed, because a pasted key often carries it, and a key that is then empty is `400`. `DELETE /key` returns `{ "set": false }`. No response carries the key.

`GET /models` returns `{ "models": [...], "fetched_at": "..." }`, each model its `id` and `name`, sorted by name. The service fetches the catalog from OpenRouter, because the frontend never calls OpenRouter, and keeps the list in the process. A request with `refresh=true` fetches it again. A fetch that fails is `503` with one sentence, and a list fetched earlier is kept. The config editor then accepts a typed model id, as that doc says. The catalog needs no API key.

### Fixtures, sets, and runs

These endpoints are the evaluations. The evaluations doc owns the fixture, the set, the batch, the run, the export, and the history.

| Method and path | What it does |
| --- | --- |
| `GET /fixtures`, `GET /fixtures/{fixture_id}` | The acting user's fixtures and their versions. |
| `PUT /fixtures/{fixture_id}` | `put_fixture`: a new fixture, or a new immutable version of one. |
| `GET /sets` | The acting user's sets, each with its members in order. |
| `POST /sets` | Creates a set. The body is the title and an optional note. |
| `PUT /sets/{set_id}` | Renames the set and replaces its note. |
| `DELETE /sets/{set_id}` | Drops the set and its membership. The fixtures and past runs stay. |
| `POST /sets/{set_id}/fixtures` | Adds a fixture the user has, by fixture id, at the end of the order. Membership stores the fixture id only. |
| `DELETE /sets/{set_id}/fixtures/{fixture_id}` | Removes that member. The fixture stays. |
| `POST /runs` | Launches one run: the fixture id and version, the workflow, optionally a writer `config_id`, `judge_config_ids`, and `probe_config_ids`, and on a scene run optionally `outline_config_id`, `critique_config_id`, and `rewrite_config_id`, and optionally a comment and a `base_commit`. Empty means that node was unnamed and uses its registry default. A chat or narrative launch that names an outline, critique, or rewrite config is `422` with `{ "detail": "..." }`, and the detail says that field applies only to a scene run. Creates the story and the conversation for the evaluation user, writes the run row at `running`, and starts the run task. Returns the run id. When the run finishes, that story and its thread are removed. Naming a config does not change the saved selection. A single-fixture run is not a batch, and its batch id is empty. The stored comment and base commit are the strings the launch sends. |
| `POST /runs/batch` | Launches one batch. The body names a set id, or every fixture the user has, plus the same optional writer, judge, probe, outline, critique, and rewrite configs as `POST /runs`, and the optional comment and base commit. The batch row stores those configs. Empty means unnamed. A batch that includes a chat or narrative fixture and names an outline, critique, or rewrite config is `422` with the same detail as `POST /runs`. The service starts the first fixture and starts the next only when that run ends `success` or `error`. Returns the batch: the ordered fixture ids, the shared comment and base commit, the set id when the launch was a set, the configs, the status, and the next index. One batch at a time per user. A second batch while one is running is refused. A batch the read reports as interrupted does not count as that running batch. |
| `GET /runs/batch` | The acting user's batch that is still running, or none. The same record the launch returned, including which fixture is running and which are waiting. A batch left `running` because the process died is reported as interrupted, and this read does not return it as the running batch. |
| `GET /runs`, `GET /runs/{eval_id}` | Runs, newest first, with the evaluations doc's filters. A `running` run carries `interrupted`. |
| `POST /runs/{eval_id}/stop` | Stops the run: a stop on its current turn, and no further fixture message is sent. The run's status becomes `cancelled` when that turn has ended. When the run belongs to a batch, the batch does not start the rest. |
| `GET /runs/{eval_id}/export` | A JSON file of that run's result: fixture id and version, workflow and version, model binding, status, comment, base commit, timestamps, checks, probes, scores with notes, tool summary, and usage for the writer, the probe, and the judge. The bible copies and the fixture message text are not in the file. |
| `GET /runs/history` | The history series over finished runs. An optional fixture filter limits it to one fixture. Each point carries the finish time, the fixture, the checks passed and the checks total, the duration, the estimated cost, and each judge dimension as the median across the judge models on that run. Each dimension carries its rubric version. The history chart draws one series per target, subject, and dimension, across those versions. A missing score is absent, not zero. |
| `GET /evaluations/base-commit` | `git rev-parse HEAD` in the service working directory. The result is that commit, or empty when git fails. The request does not fail. The launch still stores the string it is sent. |
| `POST /runs/{eval_id}/scores` | A human score on a finished run. `add_score` with source `human`. |
| `GET /fixtures/{fixture_id}/versions/{version}/comparison` | The runs of that fixture version lined up as the evaluations doc's comparison: version, hashes, binding, status, comment, base commit, checks, probes, tool summary, scores with notes, the median and range when one run has several judge models, usage, and the bible copies. The API lines them up; the frontend draws them. |

`POST /runs/pairs`, the optional pairwise comparison, waits. The evaluations doc specifies it. This slice does not build it.

The run task for `chat` and `narrative` is the turn task called once per fixture message with the run's `workflow_run_id` in the context, then the checks, the probes, and the judge, as [Background routines](#background-routines) says. A chat run is a sequence of turns on one conversation, each with its own turn row, so the run and the chat share one lifecycle and one stop. A `scene` run is one scene turn on the fixture's unit, with that `workflow_run_id`, and then the same checks and judge. It creates no conversation. A scene fixture names one leaf.

## A turn

A turn is a job the service owns. It has a durable row and a task that is not durable.

### The row

| Field | Role |
| --- | --- |
| `turn_id` | Key. Assigned by the store. |
| `conversation_id`, `story_id`, `user_id` | The conversation the turn runs on, its story, and the acting user. `conversation_id` is empty on a scene run. |
| `workflow` | `chat`, `narrative`, or `scene`. A chat turn takes it from the conversation. |
| `unit_id` | The scene or section the writer started, on a scene run. Empty on a chat turn. |
| `run_id` | The id the service minted for this invoke and put in the config, as the logging doc requires. The call records and the commit records of this turn carry the same value. A scene run passes it into every node. |
| `workflow_run_id` | Empty for the chat. The evaluation run's id when the runner started this turn. |
| `instance_id` | The process running the task. |
| `status` | `running`, then `success`, `error`, or `cancelled`. |
| `stop_requested_at` | Empty until the stop endpoint writes it. |
| `ended_by` | For `cancelled`: `stop` or `recursion_limit`. Empty otherwise. |
| `started_at`, `finished_at` | When the row was written and when the status left `running`. |
| `error` | The exception text when `status` is `error`. |

The row lives in the application database beside the conversation rows, `data/app.sqlite` locally and Postgres hosted. The turn store is `start_turn`, `request_stop`, `finish_turn`, `get_turn`, `list_turns` for a conversation, and `list_turns` for a story, each scoped by `user_id`. `request_stop` sets `stop_requested_at` if it is empty and changes nothing else. `finish_turn` sets the status, `ended_by`, `finished_at`, and `error`. Only the task that owns the turn calls `finish_turn`.

The status records what happened, not what was asked. A stop request is visible in `stop_requested_at`; `cancelled` is written by the task after the thread is closed. A turn whose process died stays `running` in the store, and the API reports it as `interrupted` under the heartbeat rule: its `instance_id` has no heartbeat in the last 90 seconds, or no heartbeat row at all. `interrupted` is derived on read and never stored.

### Starting a turn

`POST /conversations/{conversation_id}/turns` carries the user's message as `message` and, when the writer has a record selected, its id as `record_id`, as [ui.md](../ui.md) says. The service writes the note about what the writer has open from that id, one sentence, so a client cannot put text of its own in the note. An id that is not shaped like a record id is `400`. An id the story does not have is still named. That note becomes a content block on the user message, as the agents doc says; it travels on this request and not on the stream.

The handler, in order:

1. Resolves the conversation row for the acting user. Not theirs is `404`.
2. Checks that the conversation has no turn at `running`. A thread has one invoke in flight; a second prompt is `409` with the running turn's id, and the frontend waits or stops it. An `interrupted` turn is not running and does not block, here or where a conversation or a story is deleted. The handler reads which instances are alive from the call log and gives them to the turn store, which checks for a running turn of a live instance and writes the new row in one transaction. The call log is another file, so the read is a moment older than the write: a turn can be refused for an instance that has just died, and the client tries again.
3. Resolves the conversation's workflow to its node, `chat` or `narrative`, through the model-configuration doc's resolution, for this user. No API key is `422` before any call is made.
4. Builds the agent through the shared builder for that node. The builder's fixed middleware list applies: the prefix first, then the stop check from [The stop](#the-stop), then the retry from the agents doc, and the logging middleware last.
5. Mints a `run_id`, writes the turn row at `running` with this process's `instance_id` and an empty `workflow_run_id`, and starts the task on the event loop.
6. Returns `201` with the turn id in the body and in a `Turn-Id` response header. When the request accepts `text/event-stream`, the response is the stream itself, from sequence 1, whose first event is `started` carrying the same `turn_id`, so the common case is one round trip and the id is available either way. The frontend can drop that response and `GET /turns/{turn_id}/events` later; the turn does not notice.

The task invokes the agent on the conversation's `thread_id` with `run_id` in the invoke config and the agents doc's `recursion_limit`. The logging context on that invoke is the binding's: `user_id`, `story_id`, the conversation's `workflow`, that workflow's node, and the resolved `config_id`. `workflow_run_id` is the value stored on the turn row. This handler stores it empty, because the chat turn is the run. A caller that starts the same task for an evaluation run stores that run's id, and every call of the turn is logged with it. The task consumes the LangGraph stream, emits the events in [The stream](#the-stream) into the turn's buffer, and when the invoke returns, writes the terminal event and calls `finish_turn`. The task writes nothing to the story. The write tools commit, as the agents doc says, and the task only reports what they returned.

Before it sends the message, the task gives a result to any tool call the thread's last assistant message left without one. A turn whose process died can leave that behind, and a model refuses a thread in that state. The result is an error that says the turn was interrupted before the tool's result was recorded, that the tool may have run, and to read the story before writing again: a tool can commit and the process die before the thread records it. The task looks every time, not only after an interrupted turn, so no earlier failure can leave a conversation that takes no prompt. Those results are not events of the new turn.

A turn is not an HTTP connection. A held request, where the turn lives as long as the response does, was set aside: a refresh or a proxy timeout would have ended a long arc run that had already committed half its writes, with no way to re-attach. Here the task runs to its end whether or not anyone is subscribed.

### The stop

`POST /turns/{turn_id}/stop` calls `request_stop` and returns `202` with the row. It is idempotent. On a turn that has already ended it returns the row unchanged. It does not write `cancelled`, and it does not signal the task. The row is the signal.

The running turn reads its row at each superstep boundary. The check is a middleware the service supplies to the shared builder, with `before_model` and `after_model` hooks in sync and async form, like the other two. Before a model call, if `stop_requested_at` is set, the hook ends the run without calling the model. After a model call, if `stop_requested_at` is set and the call requested tools, the hook appends a tool result for each requested call saying the turn was cancelled and ends the run, so no tool in that batch runs and the thread is valid for the next prompt. A tool batch already running finishes and its commits stay; the check after it catches the stop before the next model call. That is the agents doc's cancellation, and the row read is how the stop reaches it. The same hooks close the thread when the recursion limit ends the run, so every tool call the model requested has a result either way.

The task then emits `cancelled` and calls `finish_turn` with `cancelled` and `ended_by`. The stop reached the replica running the turn by a row that replica already reads, with no routing and no message bus; a replica that is not running the turn never sees the request, and does not need to. One read per superstep is the whole cost.

Version 2 stored `cancel_requested` on its job and nothing read it. The check is the requirement, and here it is a hook on the agent, not a flag beside it.

### A scene run

`POST /stories/{story_id}/units/{unit_id}/prose` starts the scene graph on that unit. The body is `{ "replace": true }` when the writer has confirmed that existing prose may be replaced. Omitted, `replace` is false.

The handler, in order:

1. Resolves the story for the acting user. Not theirs is `404`. An unknown unit is `404`.
2. An ordinary unit with children is `422` with one sentence, that prose is written on a scene or a section. A unit with no children is the one-unit run: a scene with no sections, or a section. A scene with sections is the sectioned run. A one-unit run whose `prose` is non-empty, when `replace` is false, is `409` with one sentence, that the run would replace it. A sectioned run where any section's `prose` is non-empty, when `replace` is false, is `409` with one sentence, that the run would edit a section that already has prose. The scene's own prose does not count, because that run does not write it.
3. Checks that the story has no scene turn at `running`, by the same alive-instance rule as a second prompt. A second scene run is `409` with the running turn's id. A chat turn on the story does not block it, and it does not block a chat turn.
4. Resolves `scene_outline`, `scene_draft`, `scene_critique`, and `scene_rewrite` for this user. No API key is `422` before any call is made.
5. Mints a `run_id`, writes the turn row at `running` with `workflow` `scene`, this `unit_id`, an empty `conversation_id`, and an empty `workflow_run_id`, and starts the task. An evaluation run that starts the same task stores its id in `workflow_run_id`.
6. Returns `201` the way a chat turn does, including the stream when the request accepts it.

The task runs the scene graph from the agents doc. It passes the turn's `run_id` into every node. The graph commits the prose. The task reports those commits as `commit` events and the steps as `step` events. A draft that does not finish, an empty reply, a prose value that contains a tool-call tag, or a prose commit that conflicts, ends the turn with `error`. The agents doc says what each of those leaves in the unit.

The stop is the same row. The graph reads it before it starts a node, as the agents doc says, and the builder's hooks run inside each node.

## The stream

`GET /turns/{turn_id}/events` is Server-Sent Events. Each event has an `id` that is its sequence number within the turn, starting at 1, an `event` that is one of the types below, and `data` that is one JSON object. The service writes an SSE comment line every 15 seconds while the turn runs so a proxy does not close an idle connection.

| Event | Data | When |
| --- | --- | --- |
| `started` | `turn_id` | Always sequence 1. Gives a subscriber that received the stream as the start response the turn id to resubscribe with. |
| `assistant_delta` | `text` | A chunk of the assistant's reply. The frontend appends it to the reply. |
| `tool_call` | `tool_call_id`, `name`, `arguments` | The model requested a tool. Emitted when the model call that requested it completes. |
| `tool_result` | `tool_call_id`, `status`, `result` or `error` | The tool returned. `status` is `success` or `error`, the same two the call log's `tool_call` record stores. Both fields are present, and the one that does not apply is null. A tool call the stop check or the task closed, because it did not run, is an `error` whose text says why. |
| `commit` | `commit_id`, `record_ids`, `tool_call_id` | A write tool's commit landed. Emitted after that tool's `tool_result`, from the commit id and record ids the tool returned. The frontend loads the story again, and the chat view lists those records on the tool call's line, as [ui.md](../ui.md) says. |
| `cancelled` | `ended_by` | The turn ended by a stop or the recursion limit. Terminal. |
| `error` | `message` | The invoke raised. Terminal. |
| `step` | `name`, `status`, `unit_id`. A finished `critique` also carries `dropped`. A finished `rewrite` also carries `skipped`. A finished `apply` also carries `rewritten` and `skipped`. | A scene node started or finished. `name` is `outline`, `draft`, `critique`, `rewrite`, or `apply`. `status` is `started` or `finished`. `unit_id` is the unit that step is writing: the one unit, the section in a walk, or the scene on the scene critique. A scene-pass rewrite carries the section the annotation named. `dropped` is how many annotations past four were set aside. `skipped` on a rewrite is true when that quote was not applied. `rewritten` and `skipped` on `apply` are the counts. A chat turn does not emit `step`. |
| `done` | nothing | The turn finished. Terminal. |

The service consumes LangGraph's stream and maps by message type: an assistant chunk is `assistant_delta`; a completed assistant message's `tool_calls` are `tool_call` events; a tool message is `tool_result`, and a `commit` when its result carries a commit. An assistant message that arrives whole, from a model that does not stream, is one `assistant_delta` with all of its text. Text is the message's text blocks only, so a reasoning block is never a delta. A system message has no event type, so it cannot reach the transcript. That is the prompt-assembly doc's rule enforced on the wire. The frontend never sees a LangGraph message, and the filter is not its job. Forwarding LangGraph's stream modes was set aside for that reason: it would have put the filter in the frontend, against LangGraph's shapes, which is how version 2 rendered a system prompt as assistant text.

A scene run emits `started`, `step`, `commit`, and one terminal event. It does not emit `assistant_delta`. The draft's reply is the unit's prose, committed when the model finishes it, and the prompt-assembly doc says why it is not a reply. A scene `commit` carries a null `tool_call_id`. The frontend loads the story on it, as it does for a chat commit.

`tool_call` and `tool_result` carry the same fields as the call log's `tool_call` record, so the transcript and the debug view agree. The frontend renders `assistant_delta` as the reply. It also shows each `tool_call` and its `tool_result` as one line that opens, as [ui.md](../ui.md) says. That was a rendering choice, and nothing in this contract turned on it, because the stream carries them either way. `commit` is why the events are typed and the stream is not assistant text alone: the writer edits the same bible while the agent runs, and the frontend learns that records moved, and which, without polling the story. It loads the story whole when a `commit` arrives. Reading only the records the event names was set aside as more than the screens need: a story is small, the views already load it whole after a save, and what a view loaded about story time has to be loaded again either way. The write tool already has the commit id when it returns, so the event costs nothing to produce.

The service keeps a turn's events in an in-process buffer while the turn runs. A subscriber that connects partway, or reconnects after a drop, sends the last sequence it saw as `Last-Event-ID` and receives the events after it, then the live ones. With no `Last-Event-ID`, it receives the buffer from the start. A value that is not a sequence number is ignored the same way, because the header is a hint from a reconnecting browser, and refusing it would stop the browser from recovering. The buffer is kept for a short grace after the terminal event, long enough for a subscriber mid-reconnect, and is then dropped. A subscription to a turn whose buffer is gone receives one terminal event built from the row, `done`, `cancelled`, or `error`, and the connection closes; the transcript is in the thread at `GET /conversations/{conversation_id}`, and the frontend reads it from there. A scene run has no transcript. The prose is on the unit. A subscription to an `interrupted` turn receives `error` with that reason. The event built from the row has id 1, because the row does not keep the sequence and that response is the one event.

A model attempt that streamed part of a reply and then failed has already sent those deltas. When a later attempt succeeds, its text follows them, and no event takes the first part back. The thread holds only the message that attempt returned, so the transcript read after the turn is right. A live reply that shows a failed attempt's opening is accepted for a failure that is rare. When the last attempt fails, the exception ends the turn, as the agents doc says. The thread does not hold that attempt's text, so the transcript read after the turn is the thread, and the error is the turn's.

The buffer is not durable and is in one process. A subscriber reaches the process running the turn, which in the local install and in the single-replica hosted shape is the only process. Fanning a stream across replicas is deferred with the rest of hosting, and a single replica is the hosted shape until then.

SSE over a WebSocket: the stream is one-way, the stop is its own request, resume is `Last-Event-ID`, and no connection upgrade has to pass a proxy.

## Background routines

The routines run as tasks on the service's event loop, locally and hosted. There is no worker process and no queue, and the local install stays one process.

| Routine | Started by | What it does |
| --- | --- | --- |
| Heartbeat | Lifespan | Writes the instance's heartbeat row to the call-log store at start and about every 30 seconds, as the persistence doc defines it. The `interrupted` rule on calls, turns, and runs reads these rows. |
| Retention | Lifespan | The persistence doc's one deletion routine: heartbeat rows older than a day, and on Railway uncited call records older than 90 days. Runs at start and then once a day. It is one idempotent delete that excludes the cited ids, so two replicas running it at once do no harm. The local install deletes heartbeat rows only; the 90-day rule is built with the hosted deployment. |
| Turn task | `POST .../turns` or `POST .../prose` | [A turn](#a-turn) or [A scene run](#a-scene-run). One task per turn, on the instance that accepted the request. |
| Evaluation run | `POST /runs`, or the next fixture of a batch from `POST /runs/batch` | The turn task once per fixture message, then the checks, the probes, and the judge. One task per run. Its row carries the instance like a turn's. A batch starts the next fixture only when that run ends `success` or `error`. A stop does not start the rest. |

A task dies with its process. The row says so: the turn or run stays `running` in the store and is read as `interrupted`. The story is consistent because every change was a commit, and the agents doc's thread rules mean the next prompt on that conversation is valid once the stale turn is no longer counted as running. On shutdown the server first cuts the connections still open after three seconds, the stream of a running turn among them, so a subscriber does not hold the shutdown open. The service then sets `stop_requested_at` on its own running turns and gives them three seconds to reach a boundary, with the heartbeat still running; whatever is still running when the process exits is interrupted, and nothing is lost that a commit had not already kept.

A separate worker, with a queue such as Celery and the stream served from the database, was considered and set aside. Nothing the proof of concept runs is heavy: model calls are I/O, and the checks and the bible copies are small. The robustness a worker buys, retries and a durable task owner, is not what the proof of concept needs, and a task is already allowed to die with its process while the row says so. A worker would also move the stream buffer out of process at once, which is hosting work that waits. Keeping one process is also what keeps the local install one command. The condition for revisiting it is in [future-work.md](../future-work.md): when a workflow must resume after a restart, a durable task owner is worth having, and the buffer moves out of process with it. The turn row is the row that resume would be built on.

## The frontend

The frontend is React and TypeScript, built by Vite, with Mantine for its components. Its source is in `frontend/` at the repository root, with its own `package.json`, managed with npm. Building it and running its dev server need Node 22.12 or later. The Python service does not need Node to run.

Svelte and Vue would each have met the requirements. React was chosen because it has the widest choice of libraries for what the later screens draw. A framework that runs its own server, such as Next.js, was set aside because the service already serves the frontend, and a second server would make the local app two processes. A component library was chosen over Tailwind with copied-in components and over plain CSS because the UI is supporting work in this project: the editors need id pickers, dialogs, and refusal and conflict notices, and building those by hand is effort the project spends elsewhere. The widget that draws a view is not chosen here. The view's doc chooses it, as [ui.md](../ui.md) says.

The build writes static files to `frontend/dist`, which is not checked in. The service serves that directory from the same port as the API. A request whose path is not under `/api` gets the file at that path, and a path that is not a file gets `index.html`, so a frontend route such as one story's page survives a reload. A path under `/api` that matches no endpoint is still the API's `404`. When `frontend/dist` does not exist, the service still starts and serves the API, and a path outside `/api` returns `404` with one sentence that names the build command.

In development the frontend runs from the Vite dev server on its own port, and that server proxies `/api` to the service. The browser sees one origin in both setups, so the service sends no CORS headers and the frontend calls the API by path. Development is two processes. The local app is one.

The frontend's request and response types are generated from the service's OpenAPI document. The generated file is checked in, and it is regenerated when an endpoint or a schema changes. The frontend does not restate the contract by hand.

A frontend step passes its type check, its lint, and its build, and has Vitest tests for logic that does not render, such as laying spans out in story time. A screen is not tested by rendering it. It is checked by using it, as [ui.md](../ui.md) says.

## What the frontend may never do

- Open a store, a database file, or the data directory. Every read and write is a request to the API.
- Build or invoke an agent, or call OpenRouter. The API builds agents through the shared builder with the logging context; a frontend call would be unlogged and unattributed.
- Hold a secret. The API key goes to `PUT /key` and is never returned. The frontend shows whether one is set.
- Decide who the user is. The user is resolved at the API's edge, and the frontend never sends a user id.
- Render a message it did not receive as a typed event. The stream's types are the whole vocabulary of the transcript.
- Write `cancelled`, or any turn status. It requests a stop and reads the row.

The frontend does own rendering: the views in [ui.md](../ui.md), the structured editors, the history view with its diff and revert, the turn status, the call list, and the comparison. It is built separately, as [The frontend](#the-frontend) says, and speaks only the contract above.

## What stays open

These wait until after the proof of concept, and [future-work.md](../future-work.md) holds them. The hosted authentication mechanism is an adapter behind the edge described above and is chosen when hosting is built. A workflow that survives a restart is the condition for a worker and for an out-of-process stream buffer; this doc revises with the persistence doc when that is needed. Fanning the stream across replicas waits with hosting. A list of a story's earlier conversations is a frontend addition over `GET /stories/{story_id}/conversations`.