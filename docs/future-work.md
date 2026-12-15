# Future work

This is the work for after the proof of concept. [build-sequence.md](build-sequence.md) is the order the proof of concept is built in. Everything here waits until that is done, unless the owner pulls an item forward.

Nothing here is scheduled, and the items are in no order. An item is a note of intent, not a design. When the owner decides to build one, it moves into the build sequence, and the doc that owns its area is updated before any code changes.

A decision the proof of concept has to make is in [open-questions.md](open-questions.md). A decision that can wait is kept here, with the work it belongs to, and is made when that work is designed.

## The graph

The graph in [ui/graph.md](ui/graph.md) is built, and it answers its first two questions on the small sample stories. Two pieces of work on it are not finished.

### A large story that reads well

`samples/large_story.json` has about 180 records and 460 references, and the graph of it is hard to read. Part of the work is built: a layout that places one story the same way on every load, each Entity drawn in a box with its Properties, forces set by kind, the layout panel that tunes them, and the screenshot command that lets two layouts be compared from images.

What is left:

- An isolated group of five to ten records in the large sample, which connect to each other and to nothing else, so the question about isolated groups can be judged for a group and not only for a single record.
- The layout changes not yet chosen. "What stays open" in the graph doc lists the candidates: Narrative Units drawn inside their parent unit, and quieter lines. The owner chooses from screenshots, and a choice is written into the graph doc before it is built.
- Where the layout panel goes once the layout is settled. It is a development tool, and it is on the graph's screen only while the layout is being tuned.

The work is done when the graph doc's questions 1 and 2 can be answered from the screen on the large sample.

### Search and focus

Finding the records that mention some text, and narrowing the graph to the records around one record or one Arc, to what an Arc depends on, or to what depends on a record. These answer the graph doc's questions 3 to 6. Neither is designed. The design is added to the graph doc before it is built.

The graph doc also records two ideas for its questions 7 and 8: showing only the connections between two Entities, and measures of an Entity's reach.

## What the docs already say waits

These were never part of the proof of concept. The docs that own them already say they wait. Where an item has a decision still to make, the item says so.

- **Hosted deployment on Railway.** The store interface is what makes hosting a deployment and not a new ownership model. Postgres, the bucket, encryption of the API key, and how a request authenticates are the hosted half of [architecture/persistence.md](architecture/persistence.md). The local app is the first runtime. The retention routine from [architecture/application.md](architecture/application.md) is built with hosting: locally the log has no cap, and the only rows the routine would clear are old heartbeats. Hosting needs the stores, the story endpoints, and the frontend. It needs nothing the agent, the evaluations, or prose add, so it can be pulled forward without reordering the build sequence. Still to decide: how a hosted request proves who it is from. The API already resolves every request to a user id at its edge, and locally that is the one implicit user. The hosted mechanism is an adapter behind that step, as the application doc says, and it does not change the ownership model.
- **A workflow that survives a process restart.** A run lives in the process, and its durable artifact is the last successful commit. A turn has a durable row and a task that is not durable, and a turn whose process died is shown as interrupted. Nothing in the proof of concept needs more than that. Checkpointing a run and resuming it after a crash would be built on the turn row, and it is the condition under which a separate worker becomes worth having. [architecture/persistence.md](architecture/persistence.md) and [architecture/application.md](architecture/application.md) are revised when a workflow needs it.
- **The Story Space location agent, routes, and time scrubber.** A location can be an Entity now. The writer and the arc agent edit locations directly until that project is pulled in. Still to decide when it is: which fields of a location that project owns.
- **Candidate plot explorations and character-query interviews.** The arc chat reads through tools until then. [architecture/agents.md](architecture/agents.md) already fixes that a candidate is not canon until it is adopted, and that a character query is a read whose answer is not stored. Still to decide for candidates: how many directions, how they are produced and ranked, and whether exploration runs only when asked. Still to decide for a character query: exactly what a character can know at a story point.
- **Listing a story's earlier conversations.** The chat view shows the latest conversation of the selected agent and can start a new one for that agent, as the agents doc says. The store keeps the earlier ones, for both agents. A list of them, and reopening one, can be added without reordering the build sequence.

## After the first prose

The narrative planner and the scene graph are the proof of concept's prose. These wait until that is in use. None of them changes the first run's shape.

- **Marking prose stale.** When the brief, the subjects, or a neighbor's prose change, the unit can show that the prose was written from an older contract. The scene button already asks before it replaces prose. A fingerprint and a badge are the rest.
- **Watching the draft arrive.** The run commits the prose when the model finishes the reply. Showing the tokens in the panel while the draft streams is a later view of that reply.
- **A queue of scenes.** One scene run at a time is the first shape. A run writes one unit, or the sections of one scene. A list of scenes to write, or a way to write every scene that has no prose, waits. So does an evaluation that plans the units and writes several scenes. The first scene fixtures are one leaf each.
- **Another critique pass.** A scene with sections is critiqued once as a joined scene, after its empty sections are drafted. A second pass over the same prose waits.
- **The outline on the unit.** The outline lasts for the scene run. A field the writer can edit, and a run that reads it, waits until that is wanted.
- **The narrative planner editing Events.** It assigns records that are already in the bible. Creating or editing Events from that chat waits.
- **A judge for the unit structure.** The narrative fixtures are checks. A rubric for the tree waits until a check cannot see a failure that matters.
- **Instructions on Write scene.** The writer steers a scene by editing the brief and running it again. A note typed on the button, beside the brief, waits.
- **A bounded quote match.** A rewrite whose quote does not occur exactly once is skipped. The agents doc declines an unbounded scan of the unit. A cheaper match, if one is added, has to stay bounded.
- **An HTML reading package.** Version 2 exported an index and one HTML page per scene in reading order, markdown rendered to HTML, titles and summaries escaped, a shared stylesheet, and previous and next links. There was no import. The pages would follow the reading order of the Narrative Units. The package is for reading outside the app. It is not the story export.
- **Prose blobs in the export.** The JSON export includes the prose, because it is a field. A zip that stores prose as blobs beside the document waits until prose is stored that way. The persistence doc says the exclusion list does not change.

## Story Bible revisions a story may need

None of these is planned. Each is a revision to [story-bible.md](story-bible.md), made if a story needs it.

- **A stricter overlap rule for what is in force.** The Story Bible doc defines the current reading, and it is built. A later rule may tighten it. It must not add a record type or a field beside `when`.
- **A marker for objective fact, belief, or plan.** The model has none. A belief is a Property or an Assertion. Adding a marker must not block a writer's edit.
- **Roles on an Assertion's references.** An Assertion names its participants in id lists, and the sentence says what each is to the others. A role on each reference is added only if that stops being enough.
- **One statement pointing at another.** Properties and Assertions do not point at other statements, and a change does not propagate on its own. `supersedes`, which named the statement a new one replaced, was removed: how one claim replaces another needs more thought, and the spans are what say when a claim holds. The entities view shows why a claim changed from `caused_by`, and what holds when from the spans, so no link has been needed so far.
- **A story's own calendar.** A timestamp is an ISO 8601 value in a nominal Gregorian calendar. A story with its own month names and lengths, or with years outside `0001` to `9999`, would get a new kind of time point beside the timestamp and the Event id, inside the existing `when` list. No record gains a field.
- **An Event at an unknown moment inside a window.** A `range` is a period the Event lasts for, so a `when` list cannot say that an Event happens once at some moment between two bounds. The owner wants this eventually. It would be a new kind of span in the `when` list, with no new field on any record. Until then the timeline draws only what the model stores. The other looser record, an Event placed only as before or after another, is the order span in the Story Bible doc.
- **The in-force view reading an order.** The view compares timestamps, so a claim that starts at an Event with only an order is unresolved, and in a story with no timestamps a query at an Event includes only the statements with no time. Reading the order spans would let the view say that a claim which starts at one Event holds at an Event the story places after it. It is the comparison the order check already makes, used for a read.
- **An Event with only an order, drawn on the timeline's axis.** The timeline lists those Events below the axis, in order. Drawing one between the moments its spans allow needs rows on the axis that are not timestamps, and a way to draw two Events the spans leave unordered. [ui/timeline.md](ui/timeline.md) is revised first.
- **Refusing a range that ends before it starts through Events.** A save checks a range between two timestamps, and it checks an order span against the timestamps. A `range` whose bounds are Events is still saved as written and reported by the views, which the Story Bible doc lists as a known issue. The order check could cover it. The sample that shows the case on the timeline would change with it.
- **Reporting every order span a chain contradicts.** The Story Bible doc says one problem is reported for each order span on the chain. The check keeps only the tighter bound and drops the spans on a looser one, so a looser span is not named even when it cannot hold. The save is still refused. Removing the named spans leaves a story the next save can refuse. The Story Bible doc lists this as a known issue.
