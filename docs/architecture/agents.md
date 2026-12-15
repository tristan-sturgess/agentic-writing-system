# Agents

This is how an agent changes the Story Bible, and what the workflows do. The arc-planning chat takes a description and writes the arcs and the records those arcs need. The narrative-planning chat builds the Narrative Units and assigns records already in the bible to them. The scene-writing graph fills the prose of one scene, or of one section of a scene, from that unit's brief. Started on a scene that has sections, it fills each empty section in order and then critiques the stretch as one scene. The Story Bible doc is the authority for the records and the save rules. The persistence doc is the authority for the commit. The model-configuration doc owns the nodes and the prefix. The prompt-assembly doc owns which layer a piece of context belongs in. This doc owns the tools, each workflow's job, and the choices that are still open.

## What an agent may change

This doc is about the agents the app runs. An agent outside the app is a client of the API. It reads and changes a story through the story endpoints, under the contract in [application.md](application.md), and of what follows only the Story Bible rules that every commit checks apply to it.

A chat agent reads and writes the Story Bible only through tools. It does not receive a live story object, and it does not edit the stored document by any other path. The scene graph's model nodes have no tools and no story object. The graph loads what a step needs and commits the prose through the same Story Bible layer a tool calls. [The scene-writing graph](#the-scene-writing-graph) specifies that. A user edit uses the same commit. The paths differ in who calls the commit, not in the rules the commit checks.

The story and its owner come from the agent context the logging doc passes on the invoke. The tool reads them from `runtime.context`. They are not arguments the model supplies. The owner is the user the call is logged for. An evaluation run sets the owner to the evaluation user in [persistence.md](persistence.md), and the call stays on the launching user's log. A tool argument that named a story would let the model write a story this conversation does not belong to. Creating a story and deleting one are the writer's, from the story list in [ui.md](../ui.md). There is no tool for either, so the agent stays on the story this conversation belongs to. The runner that removes an evaluation story is not a tool, and it removes only the story that run created.

A write tool builds one commit, as the persistence doc defines it: load a snapshot, apply that tool's writes, check the Story Bible rules, save a changeset guarded by the revisions of the records it touches. A create does not take an id from the model. The commit mints the id from the primary text, under the identity rules in [story-bible.md](../story-bible.md), and the tool result returns that id. A retry after a conflict mints against the story it reloaded, so two creates cannot land on one id. An update, a delete, or a reference uses an id a tool already returned.

A Story Bible refusal is a tool result with status `error`. An unknown id, a delete of a record something else still names, leaked markup, and a failed rule check are that result. The message names the field or the record. An unknown id includes the ids that exist for that kind. A delete something still names includes the referring records. Nothing was stored. The run continues. The model reads the error and issues a corrected call. The tool does not retry the refused write. Tools are local and deterministic, so a blind retry would repeat the same refusal.

A string returned as an ordinary result is a success, and the model will treat the write as stored. A refusal uses the error status.

An unexpected exception leaves the tool and stops the run. `create_agent` does that for an exception the tool raises. A schema mismatch is already a tool message, before the tool body runs. These tools do not use retry middleware. The conflict retry below is the tool rerunning its own commit a bounded number of times. It is separate from that middleware.

On a conflict, the tool reloads and runs the same commit again, as the persistence doc says. A revision belongs to a record, not to the story, so a sibling that wrote a different record causes no conflict at all, and the conflicts that remain are on the record this write is about: a create whose slug a sibling just took, a guard that moved, or an update of a record someone else changed. A create reapplies and mints the next slug. A guard that only moved a revision reapplies. So does a write whose guarded record changed, such as another Event of the same chain that a sibling just dated: the write does not touch that record, and the rules are checked again against the story as it now is. If the writer, or another call, changed the fields of a record this write updates or deletes, the tool returns the error and the record now stored, and does not reapply. The writer's edit stands. If a reapply breaks a Story Bible rule, the refusal is the tool result. The tool makes three attempts in all, then returns the conflict as an error result with the current records. A conflict that survives them means something is writing the same record repeatedly, and the model should read before it writes again.

A write tool passes the source of its commit: `tool`, the conversation's `thread_id` and the agent `run_id` from `runtime.execution_info`, and its own tool-call id from `runtime.tool_call_id`, which the logging doc's tool record also carries. The `run_id` is the one the caller put in the invoke config, as the logging doc says. The persistence doc writes those on the commit record, so the history view can show what one turn changed and the writer can revert that turn.

The agent has a revert tool, so the writer can ask it to undo something instead of finding the commit on the history view. The tool calls the revert in the persistence doc, the one the history view calls, under the same rules: a record edited since is a conflict, and a delete something still names is a refusal, and each is an error result that says what is in the way. The agent's revert is a commit of its turn. It is recorded with source `revert` and the same three ids a `tool` commit carries, so the history shows that the agent undid something, in which turn, and which commits. A revert erases nothing. The commits it undid stay in the history, and reverting the revert puts them back, so the writer can undo a revert the agent got wrong. The tool may undo any commit of this story, the writer's hand edits included, because the writer may ask for any of them to be undone. The story comes from the agent context, as it does for every tool, so the tool cannot reach another story's commits. The agent finds the commits to undo with `read_history`, and reads one of them in full with `read_commit`, as [Tools](#tools) specifies.

A write tool rejects markup that leaked into a string argument. Version 2 saved field values that still contained the tool-call XML, including a `<parameter>` tag or the tag of a sibling argument concatenated into an earlier string. The check is on the tool, before the commit. A string argument is refused when it contains a tool-call tag. The refusal names the field. The value is not stored. A writer's edit is not checked this way. The writer can type those characters on purpose.

A batch of tool calls from one message may run at the same time. The persistence doc already makes that safe: each call commits its own snapshot, revisions are per record so unrelated writes never conflict, a conflict on the same record reapplies only when that record's fields are unchanged, and a call that names an id a sibling has not created yet is refused with the legal ids. The model sees the sibling's result in the same round and issues the dependent call again. That costs a turn, and only for a dependent batch. This doc keeps that behavior. There is no middleware that serializes every tool call in the process, and there is no middleware that keeps only the first write in a message. Version 2 added both after concurrent calls raced on one in-memory world. The race was the shared object. The gates are not ported. The three tools that place a Narrative Unit are the exception named in [The narrative-planning chat](#the-narrative-planning-chat): on one story they run in the order the message lists them, because that order is the reading order.

Read tools do not write. They return stored records, the in-force view when the question is what holds at a time, or the story's commits when the question is what changed. A read does not paraphrase a record into a new claim.

A read of story time returns what the service computed: the resolved Event times, the statement times, and the in-force view in [application.md](application.md), which are the results the views draw. The rules are not written a second time for the agent. A read of what is in progress at a time is not one of the tools below.

An order between two Events is stored on one of them, as [story-bible.md](../story-bible.md) says. A read of an Event returns the order spans it holds and the order spans on other Events that name it, each read from this Event's side, so the agent sees the order whichever Event it asked for. The agent then has no reason to write the order a second time on the other Event, which the Story Bible refuses as a cycle. When it does, the refusal says the order is already recorded and names the Event that holds it. The spans stored on other Events are `orders_from_others` on `read_record`, as [Tools](#tools) specifies.

## The arc-planning chat

The first workflow is the chat agent. It is one `create_agent` agent, built by the shared agent builder, on the registry node `chat`. Its default role is `orchestration`. The conversation it runs in is the LangGraph thread from the persistence doc. The logging context is `workflow` `chat`, `node_id` `chat`, and that thread's id. `workflow_run_id` stays empty, because the agent is the run.

There is no nested plot agent. Version 2 took event writes off the chat agent and ran them inside `plan_plot`, a tool-loop sub-agent that drafted in a sandbox, interpreted intimacy on each write, and blocked the chat turn until it finished. The blocking call is the failure in version 2's known issues. This workflow does not have that call. The chat agent writes the records itself, and the turn streams while it does. There is no intermediate plan and no step that converts a plan into records. The chat transcript is the explanation of what the agent did.

The planning unit is the story the conversation belongs to. The user describes the story they want. The agent writes a small set of arcs and the records those arcs need. Later prompts revise that same story. The user can edit the bible by hand between prompts, and the next turn reads whatever the commits have stored. A beat, a scene, a sequence, an act, or a graph window is not a mode of this workflow. When a story is large, the user says what to change, and the agent reads the records that request needs.

One turn does this:

1. The user sends a description, or a revision of what is already stored.
2. The agent reads what it needs and writes framing, Entities, Properties, Assertions, Events, and Arcs.
3. Each write commits as it succeeds. The story on disk changes at that commit. The writer can inspect it and edit it during the run. When the turn ends, the history shows every commit it made, and the writer can revert the turn or any one commit in it. Another prompt on this conversation waits until the run has ended. A turn whose process died is not running: the application doc reports it as interrupted under the heartbeat rule, and it does not block the next prompt.

Narrative Units are out of this workflow. The agent does not create them, and it does not write scene text. It does not touch `unit_ids`, any unit's `child_ids`, or any unit's `brief` or `prose`. The narrative planner owns the units. The scene graph owns the prose of a scene or a section. This agent leaves both alone.

Plot is the Events and the Arcs. The agent does not decide what happens by simulating a character's reaction, and it does not run an interpretation step that derives a rank or a signal. Version 2's plot loop was constrained by that chain: a desired later beat had to be justified by replaying character state forward. Here a later Event is just an Event the agent writes. Coherence is the writer's judgment and the agent's reading of the records. The tools check references. They do not check whether a beat is dramatically plausible, and they do not check whether two statements contradict. Both save, as the Story Bible doc says.

A place is an Entity. The agent creates and edits it with the same tools as any other Entity. Routes, travel times, and whereabouts stay in the Story Space project. This agent does not call a location agent.

### The base prompt

The node's base prompt is the system prompt passed to `create_agent`. The user's prefix is a different string. The prefix middleware applies it. The prompt builder does not read the prefix.

The base prompt carries these instructions. The wording is the prompt builder's. The obligations are these:

- The job is to turn the user's description, and later prompts, into Story Bible records for this story.
- Write the story framing and the Entities, Properties, Assertions, Events, and Arcs the request needs. Do not write prose or Narrative Units.
- Plan the plot as Events and Arcs. A closer look at a character or a place is a read. It is not a simulation that decides the plot.
- Use the tools. Do not treat a record as stored until an ordinary tool result says so. A result with status `error` is a refusal. Correct that call. Do not repeat the refused write. Use the ids the tools return.
- When the world changes, leave the old Property or Assertion in place, adjust its spans, and create a new record. Do not rewrite the old sentence so that it means something else.
- Keep an agent-written statement concise and narrow. Do not "correct" wording the writer saved unless the writer asks.
- Revert when the user asks for something to be undone. Read the history first, and undo the commits the user means.
- When a delete is refused because a Narrative Unit names the record, no tool changes a unit. Tell the writer which unit depicts the record, and do not retry the delete.
- Missing information stays unspecified. Do not invent a fact to fill a gap the user did not ask for.
- Give an Event the time the description supports and no more. A date is a timestamp. The same moment as another Event starts or ends is that Event as a time point. An order with no time, such as "later" or "before the wedding", is an `after` or a `before` span. Do not invent a date to place an Event, and do not use another Event as a time point when the description only gives an order. With nothing to go on, leave `when` empty.

Known issue: that instruction records "later" or "before" as an `after` or `before` span and does not invent a date. The in-force reading compares timestamps, so a claim that starts at an Event with only an order stays unresolved. `read_in_force` does not show that claim as in force at a later dated Event. A read of the Event still shows the order. The rule is in [An order with no time](../story-bible.md#an-order-with-no-time), and reading an order is in [future-work.md](../future-work.md).

- Write an order once, on one of the two Events. A read of either Event shows it.
- Do not create an Event for a detail nothing depends on. A large development is several Events, not one.
- Locations are Entities. Do not invent routes or travel times.

### Tools

The tools are built with the arc-planning agent. This section is the specification they are built from. One tool per kind and action, and one write per call. A call does not take a list of writes, and it does not take a `ref`. The model uses the minted id from one call on the next.

A tool result is the JSON of the Story Bible layer's result, the same body the story endpoints return. A refusal is the `422` body as the error content. A conflict is the `rows` of the `409` body with a `message` beside them, because the model acts on a sentence: the message says the record changed since this write read it, or that the write conflicted on every attempt, and in both cases that nothing was written and to read the record before writing again. This is the first version of that form. It is tuned when the arc-planning agent is built, from the call log.

The read tools other than the history reads call the same functions as the reads in [application.md](application.md), and they return those bodies. `read_history` and `read_commit` are tools only. The history endpoint already returns each commit in full, and the summary exists so a turn does not resend every before and after.

| Tool | Commit | What the model supplies | What the tool returns |
| --- | --- | --- | --- |
| `read_framing` | no | Nothing | The framing fields, `unit_ids`, the story's `revision`, and a count per kind |
| `read_records` | no | `kind` | The id, the kind, and the primary text of each record of that kind, in document order |
| `read_record` | no | The id | The stored record, its `revision`, and its kind. An Event also has `orders_from_others` |
| `read_named_by` | no | The id | Each record that names it, with its kind, its primary text, and the fields that name it. The story, when `unit_ids` does |
| `read_event_times` | no | Nothing | The Event times body |
| `read_statement_times` | no | Nothing | The statement times body |
| `read_in_force` | no | A timestamp, or an Event id and an `edge`, and optionally `about` | The in-force body. Each statement has its text and the ids it is about. `about` limits the list to statements about those Entities or Events |
| `read_history` | no | `limit`, and optionally `record_id` | Commits, newest first, as the summary below |
| `read_commit` | no | The commit id | That commit as the history endpoint returns one entry, with before and after |
| `set_framing` | yes | The framing fields that change | The commit result |
| `create_entity`, `create_property`, `create_assertion`, `create_event`, `create_arc` | yes | That kind's fields, flat | The commit result, including the minted id in `created` |
| `update_entity`, `update_property`, `update_assertion`, `update_event`, `update_arc` | yes | The id, and the fields of that kind that change | The commit result |
| `delete_record` | yes | The id | The commit result, or the refusal and the referring records |
| `revert_commits` | yes | `commit_ids`, at least one | The commit result, or the conflict rows with their current fields, or the refusal |

A create takes the fields of an Entity, a Property, an Assertion, an Event, or an Arc. It does not take an id. An update takes the id and the fields that change, and a field left out keeps its value. The model does not supply a revision. The tool guards with the revisions of the snapshot it loaded for that call. A shape the schema rejects fails before the commit. A shape the schema accepts and the Story Bible refuses is the error result above.

A create of an Entity, a Property, an Assertion, an Event, or an Arc is in the set. A Narrative Unit is not, and `set_framing` does not take `unit_ids`. The narrative planner's tools write units, in [The narrative-planning chat](#the-narrative-planning-chat). `writing_style` may be set when the user stated it. The field does not start a scene run.

A write returns only what the caller does not already know. That is the commit's `200` body as it is: `commit_id`, the new revisions, the deleted ids, and `created`, which carries the minted id. The stored record is not echoed. Every tool result stays in the thread and is resent on each model call, and the model already sent the fields it wrote. An agent that wants the merged record after an update reads it. Deleting an Entity deletes its Properties, and `deleted` lists those ids too.

A write that changes nothing is an ordinary result with a null `commit_id`. Nothing was stored, and the result is not an error.

A delete that a Narrative Unit blocks is the `422` body, plus a note for each referring unit. The note names that unit and its primary text, and says that no tool changes a unit, that the model should tell the writer which unit depicts the record, and that it should not retry the delete. The base prompt carries the same obligation.

`revert_commits` calls the revert in the persistence doc. It returns the commit result when the revert lands, the `409` rows with their current fields when a record has moved, or the `422` refusal when a rule refuses it. The earlier section says how the commit is recorded.

`read_history` takes `limit`, a positive integer, and returns that many commits, newest first. `record_id`, when given, keeps the commits that changed that record. Each commit in the summary has its id, its time, its source, whether this conversation made it, the commits it reverts, and whether a later revert undid it. Each change has its operation, its kind, its id, its primary text, and the names of the fields that differ. The summary does not carry the before and after. `read_commit` returns those, for one commit. A commit id that is not in this story is an error result that says so.

`orders_from_others` is on a read of an Event, one entry for each order span on another Event whose time point names this one. An entry has the holder's id, the relation read from this side, the two edges, and the span's position in the holder's `when`. The holder storing `after` this Event is `before` from this side, and the holder storing `before` this Event is `after`. One edge is the end of this Event the point uses: the stored `edge`, or `end` on an `after` with none and `start` on a `before` with none. The other is the end of the holder the span constrains: `start` for an `after` span and `end` for a `before` span. A span whose point is a timestamp does not name an Event and is not listed. The spans this Event stores stay in its own `when`.

A refusal the commit returns follows the `422` rules in the application doc, including a refused create. The problem names that create by `write_index`. It does not name it by an id that was never stored.

### What the user has open

A note about the page or record the user currently has open is a content block on the user message for that turn. The thread stores it, so a later turn can see what the user was pointing at. The next turn carries its own note when the user has moved. The note is not part of the system prompt. The assistant's visible reply is still only assistant text, as the prompt-assembly doc says.

### Conversations on a story

A conversation belongs to one workflow, `chat` or `narrative`. The workspace shows the latest conversation of the workflow the writer has selected, and the writer can start a new one for that workflow. It becomes the one that workflow shows. The store keeps the earlier conversations of both. The agent runs on the conversation it was given. A list of the earlier ones, with a way to reopen one, waits in [future-work.md](../future-work.md).

A new conversation is how the writer resets what that agent carries from earlier turns. The two workflows do not share a thread. Nothing trims or summarizes a thread, and each turn reads whatever the commits have stored. The bible holds the story's state, so a new conversation loses the dialogue and not the work. Whether a long thread needs more than that is question 1 in [open-questions.md](../open-questions.md), for both chats.

## The narrative-planning chat

The second workflow is a chat agent on the registry node `narrative`. Its default role is `orchestration`. It is one `create_agent` agent, built by the shared builder, with its own base prompt and its own tools. The logging context is `workflow` `narrative`, `node_id` `narrative`, and that thread's id. `workflow_run_id` stays empty on an interactive turn, because the agent is the run, and an evaluation run sets it, as the logging doc says.

The job is the telling. The writer asks for acts, chapters, and scenes, and the agent builds that tree from the records already in the bible. It assigns Entities, Events, and Arcs to units. It does not create or edit those records, and it does not write prose. When the structure needs an Event the bible does not have, the agent tells the writer and leaves that subject off the unit. The writer goes back to the arc planner for the Event.

One turn does what the arc chat's turn does: the writer sends a description or a revision, the agent reads and writes, each write commits as it succeeds, and the history shows the turn. The writer can edit between prompts. A model-call failure, the stop, and the recursion limit are the arc chat's, on this agent. The command and the screen run the same agent, so the limit is the same 164. The two chats can run at the same time, on their own conversations. A scene run can run beside either. The application doc owns that.

### The base prompt

The node's base prompt is the system prompt passed to `create_agent`. The user's prefix is a different string. The prefix middleware applies it. The wording is the prompt builder's. The obligations are these:

- The job is to turn the user's description, and later prompts, into Narrative Units for this story.
- Read the bible. Assign Entities, Events, and Arcs that are already stored. Do not create or edit them, and do not edit the framing. When the structure needs a record that is not there, tell the writer and leave it off the unit. On a scene with sections, assign a record to the section that depicts it.
- A scene is one continuous stretch. Set its `type` to `scene`. When that stretch has parts the writer would draft separately, those parts are sections, children of the scene, in reading order, each with `type` `section`. A section has no children. A scene that is one piece has no sections. An act or a chapter is an ordinary unit, and `type` is left off. The story's `unit_ids` are the top level, in reading order.
- Write a brief on a scene, and a brief on each of its sections. The brief stays short. It says why the unit is here and what should land, what must happen, what must not happen, and what must not change. When the telling differs from the story around it, the brief says how: whose point of view, what to push, and what to hold back. A section's brief is about that part. An act or a chapter gets a brief when the writer asks. The brief is the contract. Notes are for anything else the writer should see. Do not put the contract only in the notes.
- Do not write prose, and do not pass `prose` to a tool.
- When a unit already has prose, change its brief, its summary, or its subjects only when the writer asks, and tell the writer the prose was written for the old contract. The same holds for a scene when any of its sections has prose.
- Do not delete a unit that has prose. Tell the writer, and do not retry the delete.
- Use the tools. Do not treat a record as stored until an ordinary tool result says so. A result with status `error` is a refusal. Correct that call. Do not repeat the refused write. Use the ids the tools return.
- `create_unit`, `move_unit`, and `delete_unit` in one message run in the order they are listed. Each sees the list the earlier calls wrote. Several creates that leave `index` out land in that order, each at the end. An `index` counts units those earlier calls already placed.
- Revert when the user asks for something to be undone. Read the history first.
- Missing information stays unspecified. Do not invent a fact to fill a gap the user did not ask for.

### Tools

The read tools and `revert_commits` are the arc chat's, in the table above. A write is one of these. One write per call, and a call does not take a list of writes. A result is the same commit body, refusal, or conflict the arc chat's writes return.

| Tool | Commit | What the model supplies | What the tool returns |
| --- | --- | --- | --- |
| `create_unit` | yes | `title`, and optionally `type`, `summary`, `notes`, `brief`, and `subject_ids`. `type` is `scene`, `section`, or omitted. `parent_id` is the unit this one sits inside, or omitted when it sits on the story. `index` is the position in that list, and omitted means the end. | The commit result, including the minted id |
| `update_unit` | yes | The id, and the fields that change: `title`, `type`, `summary`, `notes`, `brief`, `subject_ids` | The commit result |
| `move_unit` | yes | The id, `parent_id` as on create, and `index` | The commit result |
| `delete_unit` | yes | The id | The commit result, or the refusal |

`create_unit` does not take an id, and it does not take `prose` or `child_ids`. The commit is the new unit plus the update of the list that names it, because a unit outside every list is refused. `move_unit` updates the list it leaves and the list it joins, in one commit. The same parent and a new index reorders it. `update_unit` does not take `prose`, `child_ids`, or a parent. A field left out keeps its value.

`delete_unit` takes the unit out of its list and deletes it. A unit that still has units inside it is refused, with those units. A unit whose `prose` is non-empty is refused. The error names the unit and says the writer deletes a unit that has prose, and that the model should tell the writer and not retry.

`create_unit`, `move_unit`, and `delete_unit` on one story run one at a time, in the order the message lists them. A later call reads the list the earlier call wrote. Several creates that leave `index` out therefore land in that order, each at the end, and an `index` counts the units those earlier calls already placed. A call still reloads when the writer changes that list during the call, as [What an agent may change](#what-an-agent-may-change) says. The writer's unit stays, and this call is placed into the list as it is then. An index past the end of that list is refused. These three tools wait only on each other. The other tools in the message do not, and two stories still run together.

## When a model call fails

The shared builder lists LangChain's `ModelRetryMiddleware` before the logging middleware, so every agent it builds retries the same way, and each attempt is its own record in the call log, as the logging doc says.

A call is retried only when the failure is one that another attempt can fix: a connection error, a timeout, or a response from OpenRouter with status `408`, `429`, or `500` and above. Any other failure is not retried. A rejected API key, a request the provider refuses, a response the provider stops with `finish_reason` `content_filter`, or a model id that does not exist would fail the same way again. That exception leaves the agent and ends the turn with an error, as an unexpected exception from a tool does. A `content_filter` finish is the provider stopping the response, and it is not an HTTP error. The logging middleware records that call as an error and raises. The filtered message is not added to the thread.

A call gets three attempts: the first, and two retries. The wait is about one second before the second attempt and about two before the third, each moved by up to a quarter either way so that parallel calls do not retry together.

When the third attempt fails, the middleware raises that exception. It leaves the agent and ends the turn with an error, as a failure that is not retried does. The chat shows the error under the transcript. The error is not an assistant message, so it is not in the thread, and the next prompt's model does not read it. The writer sends another message, and that turn continues the conversation from the thread as the failed turn left it. The three attempts are in the call log. The commits the turn's earlier tool calls made stay, and they are in the history. Returning an assistant message whose text is the error, and finishing the turn as one that succeeded, was the other choice, and the owner set it aside: the error would stay in the thread as something the model had said.

Each attempt is a call the provider may bill, and each is in the log and in an evaluation's usage.

The chat model's own client does not retry, as [model-configuration.md](model-configuration.md) says. This middleware is the only retry of a model call. The tools do not use retry middleware, as [What an agent may change](#what-an-agent-may-change) says.

## Cancellation

The user can stop an arc run while it is going. The stop takes effect at the next superstep boundary. A model call or a tool batch already running finishes. Version 2 stored a `cancel_requested` flag on the job and never consulted it. This check is the requirement. A flag that nothing reads is not a cancel.

If the stop is already set when a model call finishes and that call requested tools, those tools do not run. If a tool batch is already running, its commits stay, and the turn ends before the next model call.

A stop ends the turn. The caller closes the thread before another prompt is accepted. Every tool call the model requested has a tool result, and each call that did not run says the turn was cancelled. The user can then send another prompt. The cancelled run is not resumed. Resuming it would run the tools the stop held back.

The conversation accepts one run at a time. The writer can edit the story while the agent is running. Those edits are ordinary commits. A tool whose records are unchanged reapplies, as above. The chat input for this conversation waits until the run has ended, or until the application doc's heartbeat rule reports the turn as interrupted. The workspace is not locked for the duration of the run, and the chat turn is not held silent until a nested planner finishes. There is no nested planner.

The chat invoke sets `recursion_limit`. The framework default is 10,007 super-steps. This invoke sets 164, which is forty rounds. A round is four super-steps: the stop check before the model call, the model call, the stop check after it, and the tool batch. The last four are for a closing model call, so the fortieth tool batch can run and the model can answer it. At the limit the turn ends the same way a stop ends, and the stop check ends it: the hook that would start work the limit cannot finish gives every requested tool call a result that says the limit ended the turn, and ends the run. LangGraph's recursion error is not raised on this path, because a node that runs on the last step raises it even when it ends the run. Commits that landed stay. The command and the screen run the same graph, so the number is the same for both.

A busy indicator may say that a run is in progress. It is not what keeps the story consistent.

## A draft, when a batch must land together

The ordinary path is one commit per tool call, and that is the path the arc chat uses. A draft is the other commit in the persistence doc: the writes accumulate on a private snapshot, and one commit at the end is guarded by the revisions of every record the draft wrote or read.

The first workflow does not open a draft. The writer sees each successful tool call in the story, and can edit between prompts. The draft stays available for a later run whose writes must land together or not at all. Version 2's plot sub-agent used that shape. Its sandbox, its intimacy feedback, its one-write-per-message gate, and the process-wide claim it held are not part of the shape this doc keeps.

If any record the draft wrote or read has moved since the draft started, the commit conflicts and writes nothing. The caller tells the user the story moved. It does not reapply the whole draft onto the new state. The user can ask for the work again against the story as it is. If the process dies before the commit, the draft is gone and the story stays at the last successful commit.

No run waits for the writer to approve a commit, including a run that uses this draft. The writer's review is after the fact: the history view lists what the turn changed, record by record with the before and after, and the writer can revert one commit or the whole turn. That is the workflow this product aims at. A gate in front of the commit was considered and set aside: it would make every agent turn block on the writer, when the history already gives the writer the same control without stopping the work. Approval on each write tool was set aside for the same reason, and it would have changed the direct-write path this workflow uses. The draft is a way to make a batch land together. It is not a way to make the writer wait.

## The scene-writing graph

Some work needs an order the model must not skip. That workflow is a LangGraph graph. The edges fix the step order. Each node that calls a model is an agent from the shared builder, with its own registry entry and its own base prompt. The graph is an entry point of its own. Neither chat agent carries it as a tool it can reorder or skip.

The scene graph is that workflow. The writer starts it on a scene that has no sections, on a section, or on a scene that has sections. On one unit, a scene with no sections or a section, it writes an outline, drafts the prose, critiques the draft, and rewrites the passages the critique marks. One pass. On a scene that has sections, it gives that same pass to each section whose prose is empty, in reading order, and then critiques the stretch as one scene and rewrites the passages that critique marks. The outline and the annotations last for the run. They are not fields, and they are not commits. The prose commits are what the run keeps. A process that dies keeps the last prose commit and loses the outline, which is the persistence doc's rule for a run that lives in the process.

The arc chat stays a tool loop, because the writer is in that loop and the next prompt is the revision. The same is true of the narrative planner. Version 2's scene-writing graph and its intimacy graph are not ported. The intimacy workflow depended on replay and signals, which the Story Bible dropped. A belief, if a story needs one, is a Property or an Assertion the arc chat writes.

### What the run reads

The gather step calls no model. It loads the unit and the material the later nodes see, through the same reads the story endpoints use.

When the gather reads another unit's text and that unit is a scene with sections, the text is those sections' prose in reading order. When every section's prose is empty, the gather uses the scene's title, summary, and brief and each section's title, summary, and brief, labeled as a plan. It does not use the prose stored on the scene itself. For any other unit, non-empty prose is the text, and empty prose is the unit's title, summary, and brief, labeled as a plan.

For one unit, a scene with no sections or a section, the material is:

- The unit's title, summary, notes, and brief.
- When the unit is a section, the parent scene's title, summary, notes, and brief, and every sibling section. A sibling contributes its brief. A sibling whose prose is non-empty also contributes that prose. A sibling whose prose is empty contributes its title, summary, and brief, labeled as a plan.
- The title, summary, and brief of each unit above the scene, from the scene's parent to the top. When the unit is a scene with no sections, from that scene's parent to the top.
- The story's `writing_style` and `tone`.
- The stored records in the unit's `subject_ids`. When the unit is a section, also the records in the scene's `subject_ids`.
- The previous sibling of the scene in reading order, as text by the rule above. When the unit being written is itself a scene with no sections, that sibling is its previous sibling.
- The next sibling of the scene: its title, summary, and brief, and, when it is a scene with sections, each section's title, summary, and brief. Labeled as a plan. Its prose is not included.
- Up to four other units that share a subject with this one, the nearest in reading order, excluding the sibling sections, the previous sibling, and the next sibling. Each contributes its title, summary, and brief, labeled as a plan when it has no prose. A scene with sections contributes the scene brief and each section brief, labeled as a plan when the sections have no prose.

The scene critique, the pass over a scene that has sections, reads the scene's title, summary, notes, and brief, and every section's title, summary, brief, and prose, in reading order. It also reads the ancestors, the style and tone, the subjects of the scene and of its sections, and the previous and next sibling of the scene, by the same rules as a one-unit gather.

Reading order is the unit tree. Version 2 picked the previous scene by event chronology and fell back to list order. Event time is a different order from the order the story is told, and this run uses the order the tree stores.

An empty brief does not refuse the run. The nodes then work from the summary, the notes, and the subjects. An ordinary unit with children is refused before any model call. A scene with sections is the sectioned run, not a refusal. The application doc owns that refusal, the one scene run at a time, and the confirm before a run replaces or edits prose that is already there.

### One unit

The nodes are classified in the model-configuration doc. The wording of each base prompt is the prompt builder's. The obligations are these. A passage is a quoted span of prose. A section is a Narrative Unit.

1. **Outline.** Node `scene_outline`. One structured call, a single text field `outline`. It writes the outline of the prose the brief asks for, from the gathered material. The outline is for the draft. It is not prose. It does not add events the brief and the records do not support. Missing information stays unspecified. Nothing is committed.
2. **Draft.** Node `scene_draft`. No tools, and no structured output. The model's reply is the prose of this unit. It follows the outline and the brief, and the scene's brief when the unit is a section. What the briefs say must not happen does not happen, and what they say must not change stays. The reply fits the sibling prose the gather included. It does not rewrite those siblings. The reply is only this unit's prose. Long prose is not a JSON field and not a tool argument.
3. **Critique.** Node `scene_critique`. One structured call. It reads the draft against the brief, the outline, and the gathered material. It returns `outline`, the outline the rewrites should follow, changed where the draft's outline is what should change and unchanged where it is right. It returns `annotations`, up to four. Each annotation is a `quote` copied exactly from the draft, a `commentary` that says what is wrong with that quote, and an `instruction` that says what the rewrite should do. The commentary is the problem. It does not say what to write instead. The instruction is the change, and it is not a restatement of the commentary. It annotates a passage that misses the brief, contradicts the material, or is the part a wrong outline produced. It leaves a passage that is doing its job. No annotations is a finished draft. The critique does not rewrite the bible to match the prose.
4. **Rewrite.** Node `scene_rewrite`, once per annotation kept, at the same time. No tools, and no structured output. The reply is the prose that replaces that quote, in the voice of the draft. Each call sees the brief, the revised outline, and the draft with every kept annotation marked in the prose. A quote that occurs exactly once, and does not overlap a quote already marked, is wrapped in `<passage id="N">...</passage>`, and `<commentary id="N">...</commentary>` follows it with what is wrong. The tags are markers the graph inserts. They are not part of the prose, and the reply does not include them. The call is told which id is its passage, and it is given that annotation's instruction only. It does not see the other instructions, and it does not see another rewrite's replacement. A quote that cannot be marked is named in that call's message, still with only its instruction. Four is the bound, so one critique cannot start an unbounded set of calls. Past four, the first four are kept and the rest are dropped. A reply that does not finish, or that contains a tool-call tag, is not applied, and that quote stays as the draft wrote it.
5. **Apply.** No model. In the critique's order, each replacement whose quote occurs exactly once in that unit's current prose, and does not overlap a quote already applied, is one commit of that unit's `prose`. A quote that matches nothing or more than once is skipped. The apply step does not search for a near match. Version 2 fell through from a missed exact match into a windowed fuzzy search, and on a long scene that search stalled the run. A cheaper match, if one is ever added, has to stay bounded. [future-work.md](../future-work.md) holds that.

Started on one unit, a critique that returns no annotations ends the run on the draft.

### A scene with sections

The graph walks the scene's sections in reading order. A section whose prose is non-empty is left as it is. An empty section gets the one-unit pass above. Each of those passes gathers again, so a section drafted later in the walk sees the prose this run has already committed, and a section drafted earlier sees a later section the writer had already written. The one-unit critique on a section ends that section's pass. The walk continues.

When the walk finishes, one scene critique uses `scene_critique` on the joined scene. It reads the sections as one continuous scene. It returns `outline`, the outline the rewrites should follow for the whole stretch. It returns `annotations`, up to four. Each annotation is `unit_id`, the section the quote comes from, a `quote` copied exactly from that section's prose, a `commentary` that says what is wrong, and an `instruction` that says what the rewrite should do. The commentary and the instruction are split the same way as on one unit. It marks a passage that breaks the scene brief, a section brief, or the join between parts: a transition, a repeated beat, a tone that does not carry. It leaves a passage that is doing its job. It does not rewrite the bible to match the prose. No annotations ends the run with the sections as they are.

`scene_rewrite` then runs once per annotation kept, at the same time, with no structured output. Each call sees the scene brief, every section brief, the outline, and the prose of every section. The passages are marked in the section they come from, with the same tags as a one-unit rewrite, and the call is given only its own instruction. The reply is the prose that replaces that quote, in the voice of the section it comes from. It does not see another rewrite's replacement, and it does not see the other instructions. Past four, the first four are kept and the rest are dropped. A reply that does not finish is not applied.

Apply is the one-unit apply, against the section named by `unit_id`. A quote is matched in that section's prose.

The scene pass does not run `scene_outline` and does not draft the scene again. The sections already hold the prose. An outline the critique wrote reaches the story only through the rewrites that use it.

A section whose draft does not finish stays as it was, the run ends in error, later sections are not started, and the scene critique does not run. Sections this run already committed stay.

### What a prose commit does

The draft's consumer reads the token stream. When the model finishes the reply, one commit writes that text to the unit's `prose`. A reply cut off by the length limit, a stream that drops, or an error leaves that unit as it was, and the run ends in error with that reason. The partial is not saved. An empty reply is the same. The write uses the same check as a write tool: a value that contains a tool-call tag is not stored, and the run ends in error.

Each prose commit updates `prose` only, guarded by the unit's revision. When the writer, or another run, has changed a field of that unit since the run read it, the commit conflicts and does not reapply, and the run ends in error with the unit as that edit left it. The writer's edit stands. A commit that landed stays. The stop below can leave the draft in place and skip the rest. On a scene with sections, a failure or a conflict during a section ends the run there: later sections are not started, and the scene critique does not run.

An outline a critique revised reaches the story only through the rewrites that use it. The run does not draft the unit again from the new outline.

The graph invokes each node with the scene turn's `run_id`, so the call list groups the outline, the draft, the critique, and the rewrites as one turn. The logging context is `workflow` `scene` and that node's id. An interactive run leaves `workflow_run_id` empty. An evaluation run sets it.

A prose commit is source `workflow`. Its `thread_id` is the scene turn's id, its `run_id` is that turn's run id, and its `tool_call_id` is empty. There is no conversation row. The history groups those commits as one turn, and the writer can revert the turn. The persistence doc records the source.

### The stop

The scene turn uses the same stop row as a chat turn. The graph reads it before it starts a node. A node already started finishes, because a model call in flight finishes, as a chat turn's does. A node not started does not start. Rewrites that finish are applied. Their commits stay. A stop during the draft, after the prose has committed, skips the critique and the rewrites of that unit, and the draft stays. A stop during the outline commits nothing for that unit. On a scene with sections, the walk stops too: later sections are not started, and the scene critique does not run.

The shared builder's stop hooks also run inside each node, so a stop that arrives during a node ends that node at its next boundary. The application doc owns the row and the stream. The scene stream has no assistant reply. The draft's reply is the unit's prose, as the prompt-assembly doc says.

## Later, and not this workflow

Exploring several candidate arc directions, and asking what a character would think, wait until this workflow exists. They are not tools on the arc chat, and the arc chat does not call them.

When exploration is added, a candidate is not a Story Bible record. It stays off to the side until the writer, or an explicit step the writer asked for, adopts it. Adopting it writes records through the same tools and the same commit. Nothing in the exploration becomes canon by being generated.

When a character query is added, it is a read. The input is a character and a story point. The answer uses only what that character could know there, from stored records, and it is not written into the bible. Persisting an answer would be a separate decision. The query does not decide the plot. The choices still to make for both additions, including how many candidates, how they are ranked, and the exact knowledge boundary, wait with them in [future-work.md](../future-work.md).

The turn stream carries the assistant text and the tool calls and results as typed events, as [application.md](application.md) defines them. The reply the frontend renders is the assistant text. The chat view also shows each call as one line that opens to its arguments and result, as [ui.md](../ui.md) says.

## What stays open

[open-questions.md](../open-questions.md) holds the choice this doc has to close for both chats: how long a conversation thread may grow. The shape of later exploration and character queries waits in [future-work.md](../future-work.md). Review before a commit is not an open choice. There is none, and the history view with its revert is the writer's review, as [A draft, when a batch must land together](#a-draft-when-a-batch-must-land-together) says. The scene graph has no review gate either. The writer reverts the scene turn, edits the prose or the brief, or starts the run again.
