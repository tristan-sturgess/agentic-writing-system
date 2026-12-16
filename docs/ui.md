# User interface

This is the map of the screens: which ones exist, how they are reached, what they share, and what each one has to answer. A view with enough to specify has its own doc under `ui/`. When this page and a view doc disagree, the view doc is right and this page is fixed.

This doc owns the screens. It does not own what they are built on. [architecture/application.md](architecture/application.md) owns the API the screens call and how the frontend is built and served. [story-bible.md](story-bible.md) owns the records, their rules, and how story time is read. [build-sequence.md](build-sequence.md) decides when each planned screen is built.

## The bar

The UI is supporting work in this project. A screen takes the plainest form that does its job.

A view is specified by the questions it answers, not by its layout. The questions are what the writer is asking while looking at the view. They do not say how the screen answers them, and they are the starting point a design is built from.

A view answers every question in its doc unless the doc says otherwise. When it does not answer them all, its doc says which questions it answers, which it helps with only partly, for example by letting the writer open records in the detail panel, and which are not built yet. The view is done when a person can answer each question it claims to answer from the screen, on the sample stories, without opening the records view or the stored document. A feature that serves none of the questions waits until a question is added to the view's doc.

A development tool is the exception. It helps build or tune a view, such as the layout panel on the graph, and it answers none of the view's questions itself. A view may show one when its doc names it as a development tool and says what it is for and when it moves out of the writer's way.

The layout in a view doc is the first attempt at answering the questions. It can change once the view has been used. The questions change only when the owner changes them.

## Where the screens are

| Address | Screen |
| --- | --- |
| `/` | The story list. |
| `/stories/{story_id}` | One story. The address redirects to `/stories/{story_id}/records`. |
| `/stories/{story_id}/records` | The records view. |
| `/stories/{story_id}/timeline` | The timeline. |
| `/stories/{story_id}/entities` | The entities view. |
| `/stories/{story_id}/graph` | The graph. |
| `/stories/{story_id}/history` | The history. |
| `/stories/{story_id}/chat` | The chat. The writer selects the arc planner or the narrative planner. |
| `/calls` | The call list: the model calls and tool calls the user's agents made. |
| `/evaluations` | The history of finished evaluation runs. |
| `/evaluations/run` | Launch a fixture, a set, or every loaded fixture, and read that fixture's runs. |
| `/evaluations/fixtures` | The loaded fixtures, read only. |
| `/evaluations/sets` | The user's sets, and which fixtures each holds, in order. |
| `/settings` | The model configs, the node selections, and the API key. |

A story's page shows the story's title and a link to each view that is built, in a row under the title. The view on screen is marked. A view is linked once it has a screen, so the page does not offer a view that is not built yet. Each view has its own address, so a view can be added, replaced, or dropped without touching the others, and the view on screen survives a reload. The links keep the query string, so `?record=` carries from one view to the next. An **Export** action sits beside the story title and downloads the story's export document as JSON.

The selected record is part of the address, as `?record={record_id}`. It survives a reload, and it carries from one view to the next: an Entity selected on the graph is still selected when the writer opens the entities view. A view that does not show the selected record ignores it.

A view that turns out not to suit editing is kept as a view. Editing is then reached from the detail panel or from another view, and this table gains a row. It does not lose one.

## The story list

Built. The story list is at `/`. It is where the writer starts a story and where a story is removed. The app's agent does neither, as [architecture/agents.md](architecture/agents.md) says. A story an evaluation run creates is not in this list. [architecture/evaluations.md](architecture/evaluations.md) says who owns it and when it is removed. The list answers:

- Which stories are there, and when did each last change?
- How is an empty story started?
- How is a story removed?

Each row shows the story's title, or "Untitled story" when it has none, its id, and when it last changed. The title opens that story. An empty list says there are no stories yet, and still says how to import a sample from the command line, because the screen does not import.

**New story** calls `POST /stories` and opens the new story on the records view, on the Framing tab, where the title is set. The story starts with empty framing and no records. A failure is shown with its reason, and no story is opened.

**Remove** is on each row and asks first. The question names the story, and says that its records, its history, and its conversations are removed with it, and that call records that name it stay, as [architecture/persistence.md](architecture/persistence.md) says. On success the list is loaded again. A story with a running turn is left in place, and the screen shows the API's sentence. Any other failure is shown with its reason, and the story stays.

## What every view shares

### One load

A story's views draw from one `GET /stories/{story_id}` response, loaded when the story's page opens. Moving between views does not load it again.

A view that shows story time also loads what the service computed about it, because the service resolves story time and the frontend does not, as [architecture/application.md](architecture/application.md) says. The timeline loads the Event times. The entities view loads the statement times and the in-force stretches for the Entity on screen. A screen never resolves a time point itself, and it never decides what is in force.

### Selecting a record

Selecting a record in any view opens the detail panel beside the view. The panel shows that record's fields as stored, the records it names, and the records that name it. Each of those is a link that selects that record in turn.

On a wide window, the `md` breakpoint and wider, the panel is a column to the right of the view. On a narrower window it is a drawer over the view, open while a record is selected. Closing the panel clears `?record=`.

The panel edits every kind of record, as [Saving](#saving) says. Every view opens the same panel, so a view does not need an editor of its own, and a new view gets editing by letting the writer select a record.

The references the panel lists are the ones in "How the records connect" in [story-bible.md](story-bible.md). The graph draws the same list as its edges. There is one definition of a reference in the frontend, and both use it.

An order between two Events is stored on one of them, as [story-bible.md](story-bible.md) says, and the panel shows it on both. The Event that holds an `after` or a `before` span shows it in its `when`. The Event that span names shows the same order read from its side: an Event that another is `after` is shown as coming before that one, with a link to it. The writer does not have to know which of the two holds the span to see the order, and the form says where to edit it.

### How a record is named

A record is shown by its primary text: an Entity's name, a statement, or a title. Its id is available wherever the record's own fields are shown. A reference to another record is shown as that record's primary text, never as a bare id.

### Loading and failure

A view that is loading says so. A story the acting user cannot see is reported as no story at that address, which is what the API's `404` means. Any other failure is shown with its reason, and the screen does not show a partial story.

### Saving

The detail panel edits every kind of record. The story's framing is not a record in the panel: it is edited on the records view's Framing tab, as a `set_story` commit, and that save shows the same outcomes as a save in the panel. The application doc fixes what a save may return. This section says what the writer sees.

A save is a commit, the same commit an import or an agent makes. A failed save writes nothing: the stored story stays as it was, and the unsaved edit stays in the panel so the writer can correct it, retry, or discard it. A refusal has no override. The Story Bible rules hold for the writer as they do for the agent, and a save is refused only for structure, never for the quality of what was written, as [story-bible.md](story-bible.md) says.

#### Editing a record

- The panel shows the record read-only, with an **Edit** button. Edit turns the panel into a form with **Save** and **Cancel**. Cancel drops the unsaved edit and shows the record read-only again. An Entity's form edits its name and its notes. A Property's form edits its statement, its `when`, and `caused_by`, and a Property is created from its Entity's panel. An Event's form edits its title, its description, the Entities that take part, and its `when`. On an Event, the `when` editor also adds an `after` or a `before` span, each with one time point. It does not offer them on a Property or an Assertion. An Assertion's form edits its statement, the Entities, Events, and Arcs it names, its `when`, and `caused_by`. The "at least two records" rule is the service's refusal. An Arc's form and a Narrative Unit's form are described below.
- **Delete** is its own button, and it asks for confirmation first. Deleting an Entity says that its Properties are deleted with it. Deleting a Narrative Unit also takes it out of the list that holds it. A unit that still has units inside it is refused.
- A record is created from a **New** action for its kind. An Entity's is on the records view's Entities tab. A Property's is on its Entity's panel. An Event's is on the Events tab, and on the timeline from a selected moment or stretch, which fills that time in. An Arc's is on the Arcs tab. An Assertion's is on the Assertions tab. A Narrative Unit's is on the Narrative Units tab, and on a unit's panel, which places the new unit inside that one. The form collects the primary text before the record exists, as the identity rules in [story-bible.md](story-bible.md) require, so a blank create never mints an id.
- An update sends only the fields that changed, with the revision the panel loaded. Creating a Narrative Unit, moving it between lists, and deleting it each go out as one commit, because a unit has to stay in exactly one list.
- The panel belongs to the story's page and survives a switch between views. Selecting another record, closing the panel, or leaving the story while an edit is unsaved asks before discarding it. A switch between views keeps the edit.

#### What each outcome shows

- **Committed (`200`).** The story is loaded again, along with what the view loaded about story time, and the panel shows the record read-only. A create selects the new record. A delete closes the panel.
- **Refused (`422`).** The refusal's message is shown. Each problem is shown on the field it names, with the legal ids it lists. Referring records are shown as links, so the writer can open them and fix them first. A problem can be on a record other than the one being edited: a new date on one Event can contradict an order another Event holds. That problem is shown with its message, and the Event that holds the order is a link. A refused create has no stored id. The form matches that create's problems to its fields by the write's position, so they are shown on the new record and not on the story.
- **Conflict (`409`).** The response lists every row that moved. The panel lists each moved row by its primary text, with its current fields, or marked as gone. A row other than the edited record can be in that list. A delete of an Entity also deletes the Properties the commit's snapshot shows it owning. A Property created on that Entity after that snapshot still names it, so the store turns the delete into a conflict, and the panel lists that Property. A Property committed before the delete is sent is in the snapshot and is deleted with the Entity.
  - Beside an unsaved edit, **Save mine anyway** sends the same writes against the current revisions. **Discard mine** drops the edit and shows the stored record. A record that was deleted in the meantime offers only Discard mine.
  - A conflict on a delete has no form to keep. The panel shows the moved rows, with **Delete anyway** and **Cancel**. When the record being deleted is already gone, only Cancel is offered.
- **Busy (`503`).** The message is shown with a **Retry** button that sends the same commit again.

## The views

| View | What it must answer | Status | Doc |
| --- | --- | --- | --- |
| Records | What does each record store, field by field, exactly as stored? | Built. | [Below](#the-records-view). |
| Timeline | When does each Event happen, in what order, what is happening and who is involved at a given time, which Arc is each Event in, and where could a new Event go? | Built. | [ui/timeline.md](ui/timeline.md) |
| Entities | What is true of an Entity and when, what holds at a chosen time, why a claim changed, and which Assertions tie it to other Entities? | Built. | [ui/entities.md](ui/entities.md) |
| Graph | How are the records connected, where are the isolated groups, which records mention some text, what surrounds one record or one Arc, what does an Arc depend on, how would a change affect the story, how are the records related, and what role does an Entity play? | Built for how the records are connected and where the isolated groups are, and not yet readable on a large story. Search and focus are not built. [future-work.md](future-work.md) holds both. | [ui/graph.md](ui/graph.md) |

Each view's questions are stated in full in its doc.

The timeline draws both of the pictures the Story Bible doc requires. Events in story time is the axis. Arcs laid over the Events is the timeline with one Arc highlighted. The entities view and the graph are not required by the Story Bible doc. They are here because the owner asked for them. A view beyond these four is added to this doc first.

### The records view

The records view is the story as stored. It has a tab for the framing and one for each kind of record, with a count. Every field of every record is shown, with the record's id. A `when` list is written out as text, one span at a time, as the spans are stored, including which end of an Event a time point names. It does not decide what is in force.

This is the view that does not interpret. The other views each answer their questions by leaving things out. This one leaves nothing out, so it is where the writer checks what a record actually holds, and it is where every field can be reached. Editing a record opens the detail panel. Editing the framing stays on this view's Framing tab.

### The Arc editor

The Arc editor is the detail panel's form for an Arc. It edits the title, the description, and the Arc's Events. An Event is added from a select, moved up or down, and removed. That order is the Arc's own order, which may differ from story time. Creating and deleting an Arc use the same panel. The timeline, with that Arc highlighted, is where the order is seen against story time.

### Narrative Units

A Narrative Unit is edited in the detail panel as structure. The form edits the title, the type, the summary, the notes, the brief, and the Entities, Events, and Arcs it depicts. The type is scene, section, or ordinary, as [story-bible.md](story-bible.md) defines it. The brief is that same doc's brief. Where the unit sits is a parent, the story or another unit, and a position in that parent's list. The units inside it are reordered with up and down buttons.

On the Narrative Units list and in the detail panel's read view, a unit that has prose shows the first four lines of that text, with its line breaks kept, and a **View** button. **View** opens a modal titled with the unit. The modal renders the prose as Markdown. Raw HTML in the prose is not rendered. A unit with no prose shows neither the preview nor the button.

The form edits the prose as plain text with its line breaks. Nothing in the form is rendered as markup. **Write scene** starts the scene run from [architecture/agents.md](architecture/agents.md). It is offered on a scene that has no sections, on a section, and on a scene that has sections. It is not offered on an ordinary unit that has children. On one unit, when the prose is already non-empty, the button asks first and says that the run replaces it. On a scene that has sections, when any section already has prose, the button asks first and says that the run fills the empty sections and may edit any section so they read as one scene. When every section is empty, it does not ask. While the run goes, the panel names the step and **Stop** is offered. When the step names a section, the panel names that section too. A run that ends in error says why, and a draft that did not finish, or came back empty, leaves that unit's prose as it was. When the apply step skips a rewrite, the panel says how many it rewrote and how many it skipped. When the critique marked more than four passages, the panel says how many were set aside. A scene that has sections still shows its own prose field. The run does not write that field.

The story page names a scene run that is going, with the unit's title and **Stop**, so the writer can see it from another view. The run's commits load the story again, as a chat turn's do.

Creating a unit, moving it, and deleting it are each one commit. A create is the new unit plus an update of the parent list that names it. A move updates the list it leaves and the list it joins. A delete takes it out of its parent list and deletes it. A unit that still has units inside it is refused, because those units would be left in no list.

## History

Built. The history lists the story's commits. It answers:

- What changed in this story, when, and from where (a hand edit, an import, a revert, or a client of the API)?
- What did one commit change, field by field?
- Can this commit be undone, and if not, what is in the way?

Commits are listed newest first. Each shows its time, its source, and one line per change, such as "Created Entity Mara". A record that still exists is a link that opens the detail panel. A change can be expanded to show the fields it changed, before and after. A commit that a later revert undid is marked.

**Revert** asks for confirmation first. On success, the story and the history are loaded again. A refusal shows its referring records as links. A conflict lists the rows in the way with their current fields. There is no "anyway" option, because the revert does not force the story back. Busy shows **Retry**.

A commit from a client of the API that is not these screens has source `api` and a `run_id`, as [architecture/application.md](architecture/application.md) says. A revert or an import that client made keeps its source and carries the `run_id`. The view names the `api` source, and marks a revert or an import that carries a client's `run_id` as that client's.

The commits of one turn of the app's agent are shown together, as one group at the place of the turn's newest commit. The group's heading says it is the agent's turn, the time of its newest commit, and how many commits it made, and the commits are listed under it, each as a commit is shown anywhere. When the group's commits have source `workflow`, the heading says it is a scene write. The commits a client made with one `run_id` are a group in the same way, and the heading names the client's `run_id`. [architecture/application.md](architecture/application.md) defines a group. A commit that belongs to no group is listed on its own.

A group has **Revert turn**, which undoes the commits of the group that no revert from outside the group has undone already, as one revert. It asks first, and shows the same outcomes as reverting one commit. It is not offered once the group has nothing left to undo: every commit in it is undone, not counting a revert that only undid commits of the same group, because taking that revert back is not what is left. Each commit in a group keeps its own Revert.

The heading of an agent's turn, a scene write included, has a **Calls** link to the call list, filtered to that turn. A client's group has none, because a client's commits are not model calls.

The view does not offer the history's filters. They are for a client of the API.

The app's agent can revert too, when the writer asks it to, as [architecture/agents.md](architecture/agents.md) says. That revert is listed with the turn that made it, and the writer can revert it like any other commit.

## Chat

Built. The chat is a view of its own at `/stories/{story_id}/chat`, with a **Chat** link last in the row of views. The owner chose a view over a panel that stays beside the other views, because a view is the plainest form. [architecture/application.md](architecture/application.md) owns the conversation, the turn, and the stream this view draws from, and [architecture/agents.md](architecture/agents.md) owns what the agent does. The view answers:

- Which agent am I talking to?
- What did I ask that agent in its latest conversation, and what did it say?
- Is a turn running, and how did the last one end?
- Which tools did a turn call, did each call succeed, and which records did it change?

A control selects **Arc planning** or **Narrative planning**. The view shows the latest conversation of that workflow, oldest message first, and keeps the newest in sight while a turn runs. A workflow with no conversation yet shows the empty state and **New conversation**. Switching agents shows the other workflow's conversation. A turn running on the one the writer left keeps running.

- **The writer's messages** and **the assistant's text** are shown as plain text with their line breaks. Nothing in them is rendered as markup.
- **A tool call** is one line: the tool's name and whether the call is running, succeeded, or failed. A call in an earlier turn that never got a result says so. The line opens to show the call's arguments and its result as they were sent and returned. The owner chose the compact line over hiding the calls or showing them in full.
- **A commit** is shown on the line of the tool call that made it, as the records it changed. A record that still exists is a link by its primary text, and selecting it opens the detail panel beside the chat, as in every view. A record that is gone is shown by its id.

Under the transcript are a text field and **Send**. While a turn runs, the field and Send wait and **Stop** is offered, away from Send so that a second click on Send cannot stop the turn it started. Stop requests the stop and the view says it is stopping until the turn ends, because a model call or a tool batch already running finishes first. A turn that was stopped, that reached the limit on its length, or that failed says so under its last message, a failed one with its reason. A turn the API reports as `interrupted`, because its process died, says so in the same place. It is not running: the field and Send are offered, the Chat link is not marked, and the next message continues the conversation. Until the API reports it, which the application doc's heartbeat rule puts at up to 90 seconds after the process died, the turn still counts as running and a message is refused the way the API refuses it. A message the API refuses is shown with its reason and stays in the field. With no API key set, that reason is the API's sentence and a link to the settings screen.

**New conversation** starts a new conversation for the selected agent and shows it, empty. It asks first, and says that the agent will no longer see the earlier messages and that the story keeps everything already written to it. The action waits while a turn of that conversation runs. There is no list of earlier conversations; [future-work.md](future-work.md) holds it.

### While a turn runs

The turn belongs to the service and not to this view, as the application doc says. The story's page follows a running turn, a chat turn or a scene run, whichever view is on screen:

- Each commit the turn makes loads the story again, along with what the view on screen loaded about story time, so the records view, the timeline, the entities view, and the graph show the agent's writes as they land. The story is loaded whole, the way a save loads it. A load already under way is followed by one more and not by one for each commit.
- The Chat link is marked while a chat turn of either agent is running, so the writer on another view can see that the agent is still at work. A scene run is named on the story page, as [Narrative Units](#narrative-units) says.
- Loading the story again does not touch an unsaved edit in the detail panel or on the Framing tab. If the agent changed that record, the writer's save is a conflict and is shown as one, as [Saving](#saving) says.

When the view opens, or the page is loaded again, it shows the conversation's transcript, and when the latest turn is still running it joins that turn's stream.

### What the writer has open

A message carries the selected record, when there is one, so the agent knows what the writer is pointing at. The detail panel can be open beside the chat, and that record is the one named. The message does not name a view, because the view on screen when a message is sent is always the chat.

## The call list

Built. The call list is at `/calls`, behind a **Calls** link in the header of every screen, beside Settings. The owner chose a page of its own over a view inside a story, because a call belongs to the user and not to a story: the `call` command logs calls that have no story. [architecture/llm-debug-logging.md](architecture/llm-debug-logging.md) owns the record, and [architecture/application.md](architecture/application.md) owns the endpoints. The screen is read-only. It answers:

- Which model calls and tool calls were made, newest first, and which of them belong to one turn?
- Did a call succeed, fail, or never finish, how long did it take, and how many tokens did it use?
- What exactly was a model sent, message by message, and what did it answer and ask for?
- What did a tool receive, and what did it return?

The list shows a row per call: when it started, whether it is a model call or a tool call, the model or the tool's name, its status, its duration, and for a model call its tokens. A call that is still running says so, and one the API reports as interrupted says that. The list is read a page at a time, and **Older** adds the next page under the rows on screen. **Refresh** reads the list again; it does not update by itself.

The filters are in the address, as the API's query parameters: `/calls?run_id=...` is one turn's calls. The filters in force are shown above the list, each with a control that removes it, and the kind of call can be chosen there. A row's run is a link that filters to that run. There is no form for the other filters: they arrive from a link, such as the one on a turn in the history.

Selecting a row opens the record beside the list, and the address carries it as `?call={call_id}`. The record shows every field the logging doc lists. The prompt is shown message by message, each with its role, then the response text, the tool calls the model asked for with their arguments, the structured response, the usage and the scrubbed metadata, and the error. A tool call's record shows its arguments and its result, and links to the model call that asked for it; a model call links to its tool calls.

Everything in a record is shown as plain text with its line breaks, and JSON as indented text. Nothing in a prompt or a response is rendered as markup, so a tag or Markdown in a prompt is seen as it was sent.

**Clear log** removes the user's call records, as the persistence doc's deletion routine allows: a record an evaluation run cites and a call still in flight are kept. It asks first, and then says how many records it removed.

## Settings

The settings screen is at `/settings`, behind a **Settings** link in the header of every screen. It belongs to the user and not to a story. [architecture/model-configuration.md](architecture/model-configuration.md) owns what a config, a role, and a node are. The screen answers:

- Is my OpenRouter API key set?
- Which config does each node use?
- Which model and which options does a config send, and what prefix goes on every call that uses it?

The screen has three parts, in that order.

- **The API key.** It says whether a key is set. A password field sets or replaces it, and **Remove** deletes it after a confirmation. The key is never shown, because the API never returns it.
- **Nodes.** One row for each registered node: its label, its description, and a select of the configs. Choosing a config saves the selection.
- **Configs.** The list of configs, the four roles first. Selecting one opens its form: the name, the model, the temperature, the reasoning effort, the max tokens, and the prefix. The model field is a searchable select filled from the model list, with a **Refresh** action, and it accepts an id that is not in the list. When the model list cannot be loaded, the screen says so and the field takes a typed id. **Save** saves the config. A role has **Reset to default**, and any other config has **Delete**. Each asks first, and Delete names the nodes that will go back to their default. **New config** asks for a name and makes the id from it.

A save that the API rejects shows the message on the field it names. A failure to load or to save is shown with its reason, as on every screen.

The export and the import of the config document are endpoints only. The screen does not offer them yet.

## Evaluations

Built. The screens sit behind an **Evaluations** link in the header of every screen, beside Calls. The link opens `/evaluations`, the history. A row of links under the title switches among the history, a run, the fixtures, and the sets, and the screen on view is marked. They belong to the user and not to one story. [architecture/evaluations.md](architecture/evaluations.md) owns the fixture, the set, the batch, the run, the checks, the probe, the judge, the export, the history, and what a comparison lines up. [architecture/application.md](architecture/application.md) owns the endpoints.

### History

The history is at `/evaluations`. It answers:

- How have the judge scores, the check pass rate, the duration, and the cost moved across finished runs?

The user can limit it to one fixture, and to a finish-date range. Either date can be left empty. A run is kept when its finish falls on the from date, the to date, or a day between them. It charts the judge dimensions, the check pass rate, the duration, and the estimated cost with one point per finished run. The runs stay in finish order and sit an equal distance apart, so two runs from the same day stay apart. The axis and the tooltip name each run's finish time. A judge chart uses a fixed axis from 0 to 5, so two runs are drawn on the same scale. One dimension is one chart, including when the runs were scored under different rubric versions. A missing score is a gap. When there are no finished runs, the page says there is no history. When the dates leave no runs, the page says no runs finished in that range.

### Run

A run is at `/evaluations/run`. It answers:

- Which fixture is this, and which writer model ran it?
- Which checks failed, and which presence questions failed, and why?
- What did each judge score, and why, and where did the judges spread?
- What did the run cost, with the probe and the judge on their own lines?
- What comment and base commit did this launch send?

Choosing a fixture shows the runs of its latest version. **Run** launches that version. **Run set** launches the set chosen on this screen as one batch. **Run all** launches every loaded fixture, including one that sits in no set. The same comment, base commit, and configs go on every run in the batch.

A comment and a base commit can be sent with the launch. **Use current commit** fills the base commit from the service. If that lookup fails, the field stays empty. A launch that the API refuses is shown with its reason.

One config select is shown for each node the selected fixture's workflow calls, in registry order. A chat fixture offers the chat node, then the judge, then the probe. A narrative fixture offers the narrative node, then the judge, then the probe. A scene fixture offers the scene outline, the scene draft, the scene critique, the scene rewrite, then the judge, then the probe. Each select starts empty. It does not take the config saved for that node on the settings screen. The description names the node's default role, and an empty select leaves that node unnamed. The writer config is the chat node, the narrative node, or the scene draft. The outline, the critique, and the rewrite are named on their own. The judge and the probe each accept more than one config. The writer and the three scene nodes each accept one, and that choice can be cleared. Naming a config does not change the saved selection.

A batch in progress shows which fixture is running and which are waiting. **Stop** cancels the run in progress and does not start the rest. One batch at a time. A second batch the API refuses is shown with its reason.

Each run shows its writer model, its status, its comment, its base commit, the checks that failed, the presence questions that failed with the probe's reason, every judge score with its note, and the median and range when more than one judge model scored a dimension. A range wider than 1 is marked to read. The writer usage, the probe usage, and the judge usage are three lines. A cost the run could not price says so. **Export** downloads that run's result file. The file does not include the bible copies or the fixture messages. **Refresh** reads the comparison again. A run that is still going says so, and **Stop** asks it to stop. One the API reports as interrupted says that.

The story list does not include a run's story. The run removes that story when it finishes. The comparison reads the copies the run stored.

### Fixtures

The fixtures are at `/evaluations/fixtures`. The screen is read-only. It answers:

- Which fixture is this, and which version of it is on screen?
- What are its title, id, workflow, and note, which judge targets does it name, what messages, expectations, and probes does it hold, and does it have a starting document?

The page lists the fixtures already loaded. An empty list says to load them with `python -m agentic_writing_system eval load`, because the screen does not import the suite files and it does not author a fixture. Choosing a fixture shows one version of it. The versions can be chosen, and the version on screen stays read-only.

### Sets

The sets are at `/evaluations/sets`. The screen answers:

- Which fixtures are in this set, and in what order?

The page lists the user's sets. An empty list says there are no sets. `eval load` ensures the suite sets named in [architecture/evaluations.md](architecture/evaluations.md), and the next load restores their notes and membership. The user can create a set, rename it, and delete it. Delete drops the set and its membership, and the fixture stays in the fixture list. The user can add a loaded fixture to a set and remove a member. A set is launched from the run screen.

## Screens that are planned

No new screen is waiting in this list. The chat's agent selector and **Write scene** are specified in the sections above. [build-sequence.md](build-sequence.md) places them. A later slice adds a new screen to this doc, under its own heading, before it is built.

## What the writer does across views

A view answers its own questions. These are the tasks that take more than one view, and they are why selection carries between views.

| Task | Views |
| --- | --- |
| Read a story an import or an agent produced, and understand its shape. | The graph for what exists and how it connects, the timeline for what happens when, the records view for exact fields. |
| Decide where a new Event belongs. | The timeline, with the Entities the Event would involve highlighted, and the detail panel for the Events around the place being considered. |
| Find out why something is true of a character at a point in the story. | The entities view for the Property, then the Event that caused it on the timeline. |
| Find what is thin or disconnected. | The graph. |
| Build a bible by hand. | The records view and the detail panel, for creating and editing every kind of record. The timeline, the entities view, and the graph show the result. |
| Review what changed. | The history, for each commit and the fields it changed. A record that still exists opens in the detail panel. |

## Sample stories

A view is judged on stories, so each view has a sample that stresses it. The samples are import documents in `samples/`.

| Sample | What it is for | Stresses |
| --- | --- | --- |
| `samples/sample_story.json` | A small story with every kind of record. The baseline for every screen. | Every screen |
| `samples/timeline_story.json` | A story shaped by time: Events with every shape of span. [ui/timeline.md](ui/timeline.md) lists what it contains. | The timeline |
| `samples/ensemble_story.json` | Several Entities whose Properties change over time and bear on each other through Assertions and shared Events. [ui/entities.md](ui/entities.md) lists what it contains. | The entities view |
| `samples/large_story.json` | Enough records, about 150 to 200, to show whether the graph stays readable. The others hold at most about thirty. [ui/graph.md](ui/graph.md) lists what it contains. | The graph |

## How a screen is checked

Logic that does not render has Vitest tests: laying out resolved spans, assigning lanes, deriving the references between records. What the service computes has its own tests in Python. A screen is not tested by rendering it in a test. It is checked by using it in a browser, against a service on a scratch data directory with the samples imported, and the report says which of the view's questions were answered on which sample. The graph also has a command that saves a screenshot of it, as [ui/graph.md](ui/graph.md) says, so a layout can be judged and compared from images. A screenshot goes with the report of a check in the browser; it does not replace the check. `AGENTS.md` and [architecture/application.md](architecture/application.md) state this rule; this section applies it to the views.

## What stays open

How a screen is drawn is design work recorded in this doc and the view docs. It is not a question in [open-questions.md](open-questions.md). The widget each view is drawn with is chosen in the view's doc. The timeline is drawn with a grid, plain marks, and Mantine. The entities view is selects and lists. The graph is Cytoscape.js with the fcose layout. The owner judged the built views good enough for now. A built view can change once it has been used, and the change is made in its doc.

- What the planned screens look like. Each is designed here or in its own doc before it is built. What each must do is fixed by the doc that requires it, in [Screens that are planned](#screens-that-are-planned), and designing the screen does not change that.
- What each view doc lists under its own "What stays open".
