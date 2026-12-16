# Build sequence

This is the order the proof of concept is built in, and what each slice needs before the next one starts. The proof of concept is the seven slices below: a Story Bible, the views that show it, editing it by hand, a pass over what an agent reads and writes, an agent that plans arcs into it, evaluations of that agent, and prose. Each slice is usable on its own. Later slices add workflows on the same Story Bible. They do not replace it.

Work for after the proof of concept is in [future-work.md](future-work.md). An item there is not part of this sequence until the owner moves it here.

The subsystem docs describe the finished design. This doc decides when each part of it lands. A requirement this doc places in a later step is still a requirement; it is built when that step comes, and it is not dropped. When a subsystem doc and this doc disagree about timing, this doc is right and the subsystem doc is fixed.

This is the only doc that names slices and steps. The other docs say what is built and what is planned, and they leave the order to this one.

An open question that does not block a slice stays in [open-questions.md](open-questions.md). A decision a subsystem doc already closed is not reopened here.

Version 2 was built in phases that are already finished. These slices are not those phases, and they are not numbered to match them. The accepted docs are the gate. Nothing in this file is a reason to read the version 2 snapshots to find out what to build.

## How the work is cut

The order puts the writer's view of the story first. The Story Bible and a minimal API come first, then the screens to see it, then editing it by hand, then the shapes an agent reads and writes the bible in, then the first agent, then the evaluations that judge that agent, then prose. The machinery that only matters once an agent and the writer write to one story at the same time is built with the agent, where it can be tested against the case it exists for.

A slice is a milestone. The numbered steps inside it are the units of work. Each step leaves something visible: a test that passes, a command whose output shows the new behavior, or a screen that does something new. A step is small because it does less, not because it does it worse. It follows the docs it is bound by, and it leaves nothing a later step has to undo. If a step turns out bigger than expected, it is split.

A slice that is built is summarized here without its steps. The docs it is bound by say how it works.

| Slice | Status | Bound by | Starts when |
| --- | --- | --- | --- |
| 1. Story Bible and a minimal API | Built | [story-bible.md](story-bible.md). [architecture/persistence.md](architecture/persistence.md), for the story store, the commit, ownership, the commit record, and import. [architecture/application.md](architecture/application.md), for the story endpoints. | The tech stack is chosen and the repository is scaffolded. |
| 2. Views | Built | The early pictures in the Story Bible doc. [ui.md](ui.md) and the view docs under `ui/`, for the views and what each must answer. The application doc, for the endpoints the views call and for how the frontend is built and served. | A story can be created, edited, and reloaded through the API. |
| 3. Editing | Built | [ui.md](ui.md), for the detail panel, saving, and the screens this slice adds. The application doc, for the commit's outcomes and the history, revert, and export endpoints. The persistence doc, for the history, the revert, and the export. The same commit as slice 1. | A person can see the events, the arcs, and the entities of a story without reading storage. |
| 3.5. The Story Bible for an agent | Built | [architecture/agents.md](architecture/agents.md), for the tools' actions and what each returns. The application doc, for the story endpoints and what a commit returns. The persistence doc, for the source of a commit. [story-bible.md](story-bible.md), for the records, the refusals, and the order spans. [ui.md](ui.md) and [ui/timeline.md](ui/timeline.md), for an order on screen. | A person can build a bible by hand, see it, and revert an edit, and the tweak step has ended. |
| 4. Arc-planning agent | Built | [architecture/agents.md](architecture/agents.md), [architecture/model-configuration.md](architecture/model-configuration.md), [architecture/prompt-assembly.md](architecture/prompt-assembly.md), [architecture/llm-debug-logging.md](architecture/llm-debug-logging.md). The persistence doc, for the config, secrets, conversation, and call-log stores, and for the commit's guards and conflict handling. The application doc, for the turn, the stream, and the stop. | The agents doc specifies the tools, and a client of the API can make the reads and the writes they need. |
| 5. Evaluations | Built | [architecture/evaluations.md](architecture/evaluations.md). The logging doc, by citation. This slice does not capture a prompt a second way. | The arc chat's calls are in the log. |
| 6. Prose | Not started | [architecture/agents.md](architecture/agents.md), for the narrative planner and the scene graph. [story-bible.md](story-bible.md), for the brief. [architecture/evaluations.md](architecture/evaluations.md), for each workflow's fixtures and the prose scores. [architecture/application.md](architecture/application.md) and [ui.md](ui.md), for the chat's agent selector and the scene run. [architecture/model-configuration.md](architecture/model-configuration.md) and [architecture/prompt-assembly.md](architecture/prompt-assembly.md), for the nodes and the draft reply. | Slices 1–5 are in place. |

## Slice 1 — Story Bible and a minimal API

Built. The model in [story-bible.md](story-bible.md) is implemented on the story store in [architecture/persistence.md](architecture/persistence.md), with the first endpoints in front of it. A story can be created, edited, and loaded through the API, the integrity rules hold, two writes to one record have a defined outcome, every commit leaves a history record with before-images, and a JSON story document imports as a new story.

- **Records and rules.** The record schemas for every record in the Story Bible doc, including Narrative Units and the story's framing, id minting, and the Story Bible rules as code that touches no storage: unknown ids refused with the legal ids, a delete something still names refused with the referring records, the Narrative Unit tree, and span cycles. A unit's `prose` field exists and stays empty, so prose is not a migration later.
- **The store and the commit.** The story store on SQLite: a story row and a row per record, each with its own revision. A write is a commit. It loads, applies, checks, and saves, and it is committed, refused, or in conflict. The save writes the commit record with its before-images in the same transaction. A story has an owner. Locally there is one implicit user, and the owner is still stored.
- **The story endpoints.** List, create, get, and delete a story, and post a commit, with the three commit outcomes mapped to responses as the application doc says. `scripts/story_api.py` is a command-line client for them.
- **Import.** One JSON story document imports as a new story: a `create` followed by one commit of the file, ids kept. `samples/sample_story.json` is a small story to import.

Left for slice 4: the commit's guards on the unit tree, on span chains, and on the Events an order span connects, the conflict reapply, and the busy retry. They exist for an agent writing beside the writer, and they are tested against that case. Until then a conflict is returned to the caller as it is. The config, secrets, call-log, and conversation stores are also built in slice 4, behind the interfaces the persistence doc gives them, in the same data directory.

## Slice 2 — Views

Built. The frontend shows the model from slice 1 in four read-only views, each checked against sample stories. A person can see the events, the arcs, and the entities of a story without reading storage. [ui.md](ui.md) lists the views and the questions each one must answer, and each view has its own doc under `ui/`.

- **The frontend and the records view.** The frontend is React and TypeScript, built by Vite, with Mantine components, and it is built and served as [architecture/application.md](architecture/application.md) says. It lists the stories and shows every field of every record in one story.
- **Which end of an Event a time point means.** The `edge` on a time point that names an Event, as [story-bible.md](story-bible.md) says, and the refusal of an `at` span that names an Event without one. This revised the model slice 1 built, because the timeline was the first thing to read it.
- **Story time from the service.** The Story Bible layer resolves spans to timestamps and computes what is in force, so the views and the agent's read tools use one implementation of the rules. The event-times, statement-times, in-force, and in-force-stretches endpoints return the results, and a view draws them.
- **The timeline.** [ui/timeline.md](ui/timeline.md): the axis, the lanes, the Events with no place, selecting an Event, a moment, or a stretch, and the highlight of one Entity or one Arc. These are the two pictures the Story Bible doc requires: Events in story time, and Arcs laid over them.
- **An address per view and the detail panel.** Each view has its own address under the story. Selecting a record in any view opens the same read-only detail panel.
- **The entities view.** [ui/entities.md](ui/entities.md): one Entity with its Properties over story time, their `caused_by` links, the Assertions that name it, and what is in force in a chosen stretch.
- **The graph.** [ui/graph.md](ui/graph.md): every record as a node and every reference as an edge, a filter by kind of record, and the list of records that connect to nothing. The first work on a readable layout is also built: a layout that places one story the same way on every load, each Entity drawn in a box with its Properties, forces set by kind, the layout panel that tunes them, and `scripts/graph_screenshot.py`, which saves a screenshot of the graph so layouts can be compared.
- **Sample stories.** `samples/timeline_story.json`, `samples/ensemble_story.json`, and `samples/large_story.json`, each added to stress one view.

Editing on screen is slice 3. The rest of the graph's work, a large story that reads well and search and focus, is in [future-work.md](future-work.md).

## Slice 3 — Editing

Built. Every kind of record can be created, edited, and deleted on the screens slice 2 built, a commit can be seen in the history and reverted, and a story can be exported. A person can build a small bible by hand and revert an edit from the history. Accounts and a hosted login are not part of this slice. Locally there is still one implicit user, and the API resolves every request to it.

Selecting a record in any view opens the same detail panel. The panel is the editor for every kind of record, so a view does not get an editor of its own. The records view stays, as the screen where every field of every record can be reached. The framing is edited on that view's Framing tab.

A hand edit is a commit. A failed save writes nothing. The stored story stays as it was, and the unsaved edit stays in the panel so the writer can correct it, retry, or discard it.

A refusal has no override. The Story Bible rules hold for the writer as they do for the agent, and a save is refused only for structure, never for the quality of what was written, as [story-bible.md](story-bible.md) says.

How the panel shows a save, a refusal, and a conflict is in [ui.md](ui.md), and so is how each screen is drawn.

- **The save path and Entities.** Posting a commit from the frontend and showing each of its outcomes, as [ui.md](ui.md) says. Entities created, edited, and deleted as structured fields, in the detail panel. A refusal or a conflict leaves the story unchanged and the unsaved edit in the panel.
- **Properties.** Created from their Entity's panel, edited, and deleted. The editor for a `when` list, which Events and Assertions reuse.
- **Events.** Create, edit, and delete. Selecting an Event on the timeline opens it for editing.
- **Arcs.** The Arc editor: create, edit, and delete, and the order of an Arc's Events. The timeline with that Arc highlighted is where the result is seen.
- **Assertions and the framing.** Create, edit, and delete Assertions, and edit the story framing.
- **Narrative Units.** A Narrative Unit is edited as structure: its place in the reading order, its children, and its subjects. Its prose stays empty, and this slice did not grow a prose editor.
- **The history.** The history endpoint and the read-only History view. The story's commits, newest first, with what each commit changed. It returns the full history. Slice 3.5 adds a client's commits, reverts, and imports, marked with the `run_id` that client gave. Slice 4 adds the agent's commits to the same list, grouped by turn, and the turn-level revert. The history filters (source, `thread_id`, `run_id`, a time range) arrive with them.
- **Revert and export.** Revert of one commit from the History view. The export endpoint, and an export action.
- **Tweak.** No new features. The writer used the screens by hand, and the owner judged the step ended.

"A little" is the bar. The screens make the model inspectable and hand-editable. They do not cover later workflows. The questions in a view's doc are where its design starts: a feature that serves none of them waits. A screen beyond the ones in [ui.md](ui.md) is added to that doc first.

## Slice 3.5 — The Story Bible for an agent

Built. A pass over what an agent reads and writes, before the arc-planning agent's tools are built on it. No model is called. An Event can be recorded as before or after another with no time given, and a save refuses an order the timestamps contradict. A client of the API can read the part of a story it needs without loading the whole document. A refusal tells it what to correct, and does not give an id to a record that was never stored. Its commits are listed in the history as `api` with the `run_id` it gave, and its reverts and imports carry that `run_id` too. [architecture/agents.md](architecture/agents.md) specifies the tools the next slice builds. The form a tool result takes in a model's context is a first version there. It is tuned with the arc-planning agent, from the call log.

An agent outside the app is a supported client of the API, as [architecture.md](architecture.md) says. It reads and changes a story through the story endpoints. The app's own agent still reads and writes only through tools.

- **An order with no time.** The `after` and `before` spans on an Event, in the model and on screen. A Property or an Assertion cannot hold one. An order written from both Events is refused, and the refusal says where it is already recorded. An Event's start and end are read from its time spans only. The timeline lists the Events that have only an order below the axis.
- **An order the timestamps contradict.** A new date on one Event can contradict an order another Event holds, and the refusal names that span and the Events between the two timestamps. The detail panel shows a problem on a record other than the one being edited.
- **The tools, specified.** Each read and each write, to the level a tool is built from: one tool per kind and action, one write per call, and a write returns only the commit result. A read of an Event includes the order spans other Events store that name it. A delete a Narrative Unit blocks tells the writer which unit depicts the record, because no tool changes a unit.
- **Fields that say what they mean.** Every field of a record, a write, a response, and every parameter carries a description, taken from [story-bible.md](story-bible.md) and the application doc, so the OpenAPI document explains `when`, `edge`, `after`, `before`, and `caused_by`.
- **Refusals a client can act on.** Each problem from a commit carries the position of the write it belongs to, including a problem on a record the commit did not write. A refused create has no minted id. A schema error is `loc`, `msg`, and `type`, and it does not echo the request.
- **Reads of part of a story.** The framing, the records of one kind, one record with its revision, and the records that name a record. What is in force at a time includes each statement's text and what it is about, and can be limited to the Entities or Events asked about.
- **Writes from a client.** A commit body may carry a `run_id`, and that commit is recorded with source `api`. A revert and an import take the same `run_id` and keep their own source. The History view names the `api` source, and marks a revert or an import that carries a client's `run_id` as that client's.

Left for the arc-planning agent: the tools themselves, the history summary and the read of one commit, the bounded retry when a commit conflicts, the check for markup that leaked into a field, and the history filters and grouping.

## Slice 4 — Arc-planning agent

A chat agent that takes a description and writes framing, entities, properties, assertions, events, and arcs into the bible the person just edited. [architecture/agents.md](architecture/agents.md) is the authority for that workflow. It is one agent: the chat is the arc planner, and there is no nested planner. The user can edit between prompts on the screens from slices 2 and 3, and can send another prompt.

This is the first slice that calls a model, so the docs that exist only to support that call land here, not as a later pass. The agent runs from a command before it runs from the screen, so the workflow is visible and testable before the stream and the chat view exist.

The questions in [open-questions.md](open-questions.md) about the agent are answered in this slice, each in the doc that closes it and before the step that needs it: which LangChain integration reaches OpenRouter before step 1, and whether a model call retries before step 2. How long a conversation thread may grow is answered once the chat has been used on a long conversation, in step 4 or after it.

1. **Model configuration and the key.** The config store and the secrets store from the persistence doc. Configs, the four roles, the node registry with the `chat` node, the prefixed agent from the shared builder, and the user's API key, from the model-configuration doc. The config and key endpoints, and the screen where the user edits a config, assigns it, and sets the key, in the frontend from slice 2. Visible as a model chosen and a key set on screen.
2. **The call log.** The call-log store, the logging middleware on every call the shared builder makes, and the tool-result record, from the logging doc. Prompt layers from the prompt-assembly doc. Visible as a command that makes one tool-less call and prints its record.
3. **The agent from a command.** The read and write tools, as slice 3.5 specified them in the agents doc, the base prompt from that doc, and the checkpointer for the conversation thread. A command sends one prompt to a story and prints the tool calls, their results, and the records that changed. Every call is in the log, attributed to the story, the `chat` node, and the config. Visible as a description turned into arcs, seen on the slice 2 views.
4. **Chat on screen.** The conversation endpoints, the turn row, the stream of typed events, and the stop, from the application doc. A chat view renders `assistant_delta` as the reply, and a `commit` event loads the story again. The view shows the story's latest conversation and can start a new one. Visible as a prompt sent from the screen and the bible changing while it runs.
5. **The turn in the history.** The agent's commits grouped by turn, and the turn-level revert. A client's commits are grouped by the `run_id` it gave in the same list, and a group is reverted together. The history filters (source, `thread_id`, `run_id`, a time range) land in this step. Slice 3's history returns the full history, newest first.
6. **Writing beside the agent.** The work left from slice 1: the commit's guards, the conflict reapply, and the busy retry from the persistence doc, and the bounded retry in the write tools from the agents doc. The heartbeat and `interrupted`, and the stream's replay after a reconnect, from the application doc. Visible as tests where the writer edits during a run and a parallel tool batch writes one record twice.
7. **The call list.** The read-only call list, with prompt markup shown literally. The page layout follows the frontend from slice 2 and is not specified.

Steps 1 to 7 are built, and slice 4 with them.

A chat that cannot be attributed to the story, the `chat` node, and the config is not done, because slice 5 would otherwise have to capture the prompt a second way.

The workflow does not write prose. It does not hold a draft for review, and no run waits for the writer to approve a commit; the history view with its turn-level revert is the review, as the agents doc says. Candidate explorations and character interviews stay out, as the agents doc says. The chat view shows a workflow's latest conversation and can start a new one, as the agents doc says. Slice 6 adds the selector, so the arc planner and the narrative planner each have their own. A list of earlier conversations is in [future-work.md](future-work.md). The transcript shows the tool calls the stream already carries, each as one line, as [ui.md](ui.md) says.

Slice 4 is done when a prompt can produce arcs in that same bible, the user can revise the result by hand or with another prompt, the history shows what that turn changed and the turn can be reverted, an in-flight run can be cancelled, the writer can edit during a run without losing either write, and the calls of that turn are in the log.

## Slice 5 — Evaluations

Built. A fixture version is loaded from `samples/evals/`, a run sends its messages through the chat workflow, and the comparison lines up the checks, the presence answers, the judge scores, and the cost. [architecture/evaluations.md](architecture/evaluations.md) is the authority. The runner does not capture a prompt a second time: the cited call ids point at the call log. Fixtures and runs are rows in the application database. They are not a second store and they are not part of a story export. There is no budget, and this does not run in CI.

The first suite is three bible fixtures. The arc rubric and the prose rubric stay specified and are not run. Pairwise comparison stays specified and is not built. A launch may name a writer config, and on a scene run an outline, critique, or rewrite config, and several judge and probe configs, without changing the saved selections. An omitted config uses the node's registry default. The median and the range are computed when the comparison is read. The run's story belongs to the evaluation user. It is not in the story list, and the runner deletes it when the run finishes.

Slice 5 is done when two runs of one fixture can be compared, including the checks, the scores, and what the runs cost.

## Slice 6 — Prose

Two workflows the writer starts. The narrative planner is a chat agent that builds Narrative Units from the bible the arc planner wrote. A scene is one continuous stretch, and it may contain sections. The planner writes a brief on the scene and on each section. The scene graph fills the prose of one scene or one section from that brief. Started on a scene that has sections, it fills each empty section in order and then critiques the stretch as one scene. [architecture/agents.md](architecture/agents.md) is the authority for both. The arc chat is unchanged: it still does not create units or write prose.

The writer picks the agent in the chat. The scene graph is not a third conversation. **Write scene** starts it on a scene or a section, one scene run at a time. The narrative planner has two fixtures. The scene fixtures are one leaf each, and they are scored on the prose dimensions the evaluations doc already specifies. That doc lists the writing set. Those runs cite the same call log.

1. **The brief.** `brief` on the Narrative Unit, in the model, the API, and the detail panel. A document written before the field is still valid, and a missing brief is empty. The schema version stays 1. Prose stays empty, and this step does not edit it. Visible as a brief saved on a unit.
2. **The narrative planner from a command.** The unit tools and the agent, from the agents doc. A command sends one prompt to a story and prints the units it wrote. Every call is in the log, attributed to the story, the `narrative` node, and the config. Visible as a description turned into acts, chapters, and scenes.
3. **The narrative planner on screen.** A conversation belongs to `chat` or `narrative`. The chat view selects which agent and shows that workflow's latest conversation. The turn, the stream, and the stop are the ones the arc chat uses. Visible as a prompt sent to the narrative planner from the screen.
4. **The scene graph from a command.** The outline, the draft, the critique, and the parallel rewrites, from the agents doc, for one unit: a scene with no sections. A command names a story and a unit and prints the prose. A draft that does not finish leaves the unit unchanged. A quote that does not match exactly once leaves that span as the draft wrote it. Visible as a leaf's prose filled from its brief.
5. **Write scene.** The button on a scene with no sections, the confirm when the unit already has prose, the prose field edited by hand, the stop, and the other views loading the story as each prose commit lands. Visible as the button, and as the prose changing while the run goes.
6. **Evaluations.** Two narrative fixtures and two scene fixtures, from the evaluations doc. The scene fixtures are one leaf each. The scene runs are judged on `prose`. Visible as two runs of one fixture compared, for each workflow.
7. **Scene and section.** `type` on the Narrative Unit, in the model, the API, the detail panel, and the planner's tools. Omitted means an ordinary unit. A document written before the field is still valid, and the schema version stays 1. The planner writes a scene, its sections, and a short brief on each: why it is here, the contract, and how to tell it when that differs from the story. Visible as a scene with sections and a brief on each, with the prose still written by hand.
8. **A section run.** A scene run on a section reads the scene brief, every sibling brief, and any sibling prose, and drafts that section around them. Visible as one section written while another section of the same scene already has prose.
9. **Write scene on a scene with sections.** The run fills empty sections in order, then critiques the joined scene and rewrites passages in any section. A section that already has prose is not redrafted. The scene critique may still edit it. Visible as one button on the scene.

Slice 6 is done when a prompt to the narrative planner can build a unit tree that assigns records already in the bible, including a scene and its sections, the writer can revise that tree by hand or with another prompt, a scene run can fill a scene's prose from its brief and the bible, a run on a scene with sections fills the empty sections around prose already there and can edit any section so they cohere, a draft that does not finish leaves that unit unchanged, a rewrite whose quote does not match exactly once leaves that span as the draft wrote it, the writer can edit the brief and the prose by hand, and two runs of one narrative fixture and two runs of one scene fixture can be compared.

A stale badge, a queue of scenes, a second critique pass over the same prose, an outline stored on the unit, and a reading export wait in [future-work.md](future-work.md). The JSON export already includes the brief and the prose, because both are fields. A scene's `type` is included for the same reason.

## After the proof of concept

The slices end with prose. [future-work.md](future-work.md) holds what comes after: the rest of the graph's work, hosted deployment, and the other things the docs already say wait. They are not missing slices. An item is moved into this sequence, as a step or a new slice, when the owner decides to build it.
