# Architecture

This is the map of the system: what the parts are, and which document is the authority for each one. A rule is repeated here only where the map would mislead without it. When this page and a subsystem doc disagree, the subsystem doc is right and this page is fixed.

## The parts

| Part | What it is | Authority |
| --- | --- | --- |
| The product | A workspace for writing fiction. The writer describes a story, agents turn it into a Story Bible and later into prose, and the writer inspects, edits, and steers. | [vision.md](vision.md) |
| Story Bible | The shared state. One story holds its framing fields and its Entities, Properties, Assertions, Events, Narrative Units, and Arcs. Readable frozen ids. Dangling references refused. Story time is the span list on a Property, an Assertion, or an Event. | [story-bible.md](story-bible.md) |
| The commit | The one path every change to a story takes: load a snapshot, apply the writes, check the Story Bible rules, save a changeset guarded by the revision of each record it touches. Committed, refused, or conflict. A user's edit, a tool call, a draft, an import, and a revert all use it. Every commit leaves a history record with before-images, and a revert is a commit built from one. | [architecture/persistence.md](architecture/persistence.md) |
| The application layer | A Python API. The service every request enters: it resolves the user, checks ownership, resolves a conversation row, builds and invokes agents with the logging context and a minted `run_id`, streams the turn as typed events, delivers a stop by a row the running turn reads, and runs the turn task, the evaluation runner, the heartbeat, and the retention routine in its own process. The frontend is a separate build that speaks only this contract. | [architecture/application.md](architecture/application.md) |
| The frontend | A client of the API: React and TypeScript, built by Vite, with Mantine components. It draws the views of the story, edits every record as structured fields, shows the history and the call list, and renders assistant text from the stream. It never opens a store or builds an agent. | [architecture/application.md](architecture/application.md), for how it is built and served, and why it is built with these. [ui.md](ui.md), for the screens and what each must answer. The requirements are in the subsystem docs. |
| Stores | Adapters over an engine: SQLite locally, Postgres on Railway. The story store holds a row per record with its own revision, so unrelated writes never conflict. The config store, the secrets store, the call-log store, the conversation thread, and the evaluation store sit beside it. Every call takes a user id. A story is the isolation boundary and has one owner. | [architecture/persistence.md](architecture/persistence.md) |
| Tools | The way a chat agent reads or changes a story. A write tool is one commit. A refusal is an error tool result the model corrects; it is not retried blindly. Leaked tool-call markup is refused. The scene graph's nodes have no tools. The graph commits the prose through the same layer. | [architecture/agents.md](architecture/agents.md) |
| The arc-planning chat | One `create_agent` agent on the registry node `chat`. It writes framing, Entities, Properties, Assertions, Events, and Arcs, one commit per tool call. No prose, no Narrative Units, no nested planner. Cancellable at a superstep boundary. | [architecture/agents.md](architecture/agents.md) |
| The narrative-planning chat | A second chat agent, on the registry node `narrative`. It writes Narrative Units and assigns records already in the bible to them. It does not write prose, Events, or Arcs. | [architecture/agents.md](architecture/agents.md) |
| The scene-writing graph | A fixed-order graph the writer starts on a scene or on a section of a scene. It writes an outline, drafts the prose, critiques it, and rewrites the passages the critique marks. Started on a scene that has sections, it fills each empty section in order and then critiques the stretch as one scene. The outline lasts for the run. The prose commits are what the run keeps. | [architecture/agents.md](architecture/agents.md) |
| Model configuration | Per-user configs for OpenRouter models, four role configs always present, a node registry, and resolution from the user's selection to a role to `orchestration`. A system-prompt prefix rides on every call that uses a config. | [architecture/model-configuration.md](architecture/model-configuration.md) |
| Prompt assembly | Which layer a piece of context belongs in: prefix, base prompt, Story Bible context through tools, conversation. Static text stays on the model request, not the message channel. A chat stream renders assistant chunks as the reply. A scene draft's reply is the unit's prose, not assistant text. | [architecture/prompt-assembly.md](architecture/prompt-assembly.md) |
| Call logging | One `wrap_model_call` middleware, last in the list, records the request the provider receives and the response. A `tool_call` record for each tool invocation. Debug data, scoped by user, never in a story export. | [architecture/llm-debug-logging.md](architecture/llm-debug-logging.md) |
| Evaluations | A fixture, a run, deterministic checks, a presence probe, a three-dimension judge scored 1 to 5, and a comparison of runs on one fixture. Cost and latency are read from the cited call records. No budget, no CI. | [architecture/evaluations.md](architecture/evaluations.md) |
| Build sequence | The order the proof of concept is built in: the Story Bible, the views, editing, what an agent reads and writes, the arc chat with the model-call subsystems, evaluations, then the narrative planner and the scene graph. It says what is built so far. | [build-sequence.md](build-sequence.md) |
| Future work | What waits until after the proof of concept: the rest of the graph's work, hosting, and the other things the docs say wait, each with the decisions that wait with it. | [future-work.md](future-work.md) |
| Open questions | The decisions the proof of concept still has to make, each naming the doc that closes it. A decision that has been made is stated in the doc that owns its area, not there. | [open-questions.md](open-questions.md) |

## How they fit

```text
                 Writer
                   │
               frontend ── separate build, speaks only the API
                   │
              Python API ── user, owner, run_id, stream, stop
          ┌────────┴──────────────┐
       hand edit              workflows
          │            ┌─────────┼──────────┐
          │         arc chat   narrative   scene graph
          │         node chat  node        outline, draft,
          │                    narrative   critique, rewrite
          │            └─────────┬──────────┘
          │                   commits
          └──────► Story Bible layer ◄──── import
                      (commit)
                         │
                    story store              call-log store
                         │                        ▲
                   SQLite / Postgres              │
                                             evaluation run
                                     cites call_ids, copies the bible
```

A chat turn: the writer sends a prompt on a conversation, and the frontend sends it to the API. The API resolves the user, the story, and the conversation row, resolves that conversation's node to a config, builds the agent through the shared builder with the context the logging doc names, and invokes it on that thread. The model reads the bible through tools and writes through tools. Each write is a commit. Each model call and each tool call is a record in the call log. The stream carries typed events to the screen: the assistant text, the tool calls and results, and a `commit` event for each write so the frontend knows which records moved. The writer can edit the bible by hand during the run; those edits are commits on the same story.

A scene run: the writer starts it on a scene or on a section. The graph drafts the prose and commits it, then commits each rewrite that matches. On a scene that has sections, it does that for each empty section in order, then critiques the stretch and commits the rewrites that match. The stream carries the step and the commits. The outline stays in the run.

An evaluation run drives the workflow the fixture names, with a `workflow_run_id` so the calls can be found. The run copies the bible before and after, runs the checks, runs the judge when the fixture names a target, and cites the call records for tokens, cost, and latency.

## Boundaries the map depends on

- Python is the application and agent language. The agent layer is LangChain's `create_agent` on LangGraph. Every model call, including a one-shot structured call and the evaluation judge, is an agent from one shared builder with one fixed middleware list: the prefix middleware first, the logging middleware last, each with its sync and async hook. There is no second call path. A fixed-order workflow, when one is needed, is a LangGraph graph whose nodes are those agents. Pydantic defines the record and tool schemas, as it did in version 2. The API is FastAPI, and the stores use SQLAlchemy with Alembic migrations. `AGENTS.md` at the repository root lists the full stack.
- The Python application is a service with an explicit API, and the UI is a separate frontend that is a client of it. Every request enters through the API, which resolves it to a user id before any store or agent is touched. The frontend never opens a store, never builds an agent, and never holds a secret. Version 2's in-process UI owned the wire and tied the application to one process; that boundary is not repeated.
- An agent outside the app is a client of the API, as the frontend is. It reads and changes a story through the story endpoints, so what the API returns is held to what an agent can read and act on, the same as a tool result. The app's own chat agents still read and write only through tools, which call the Story Bible layer and not the API. The scene graph's nodes have no tools, and the graph commits through that same layer. A chat agent's commits go through the commit the tools call. An outside agent's commits go through the commit endpoint as the frontend's do, each update and delete carrying the revision the agent read. Each of those commits also carries a `run_id` the agent chose, and is recorded with source `api`, so the history tells it from a hand edit. A revert or an import the agent makes carries that `run_id` too, so the history tells it from the writer's.
- Models are reached through OpenRouter with the user's own key. The key lives in the secrets store and nowhere else.
- A chat agent never holds a live story object. It reads and writes through tools, and a tool is one commit. A scene node has no tools and no story object. The graph loads what a step needs and commits the prose. The writer's edits use the same commit. The paths differ in who calls it, not in what it checks.
- The Story Bible doc owns the rules a commit checks. The persistence doc owns the commit algorithm and the stores. The agents doc owns the tools that call it.
- A store is an interface. Nothing above it opens the engine. Swapping SQLite for Postgres is a deployment, not a new ownership model.
- Workflow state is ephemeral. Nothing an agent holds in memory survives a run unless a commit wrote it to the story. The durable artifact of a run is its last successful commit. A scene run's outline and its rewrite annotations are that state. The prose commits are what the run keeps.
- A scene run writes the draft as the unit's prose, and a rewrite replaces one exact span of it. A quote that matches nothing or more than once is skipped. The apply step does not guess. [architecture/agents.md](architecture/agents.md) holds the rule.
- Story data and application data are separate. Configs, the API key, call logs, fixtures, and runs belong to the user, not to a story. A conversation belongs to the user and to one story. None of them are in a story export.
- Static prompt text is on the model request. The conversation thread holds only the dialogue, including the note about what the writer has open. The recorded prompt is the request the provider received.

## What is not decided

[open-questions.md](open-questions.md) is the list of what the proof of concept still has to decide. [future-work.md](future-work.md) holds the decisions that wait until after it. The rest of this section says where the decided parts end.

The frontend framework is decided: React and TypeScript, built by Vite, with Mantine components, as [architecture/application.md](architecture/application.md) says. Which views exist is decided, [ui.md](ui.md) lists them, and they are built. Records are edited in the detail panel. The service resolves story time and the frontend lays the result out. How each screen is drawn is what [ui.md](ui.md) and the view docs say, and a screen that is not built is designed there before it is built.

The application layer is decided as the Python API, and the application doc states it and the frontend build. The subsystem docs already say what that API must call and must not touch, and the application doc gives its own shape: a chat turn is a job with a durable turn row and a stop the running turn reads at each superstep boundary; the stream is typed events over SSE with an in-process replay buffer; and the heartbeat, retention, turn task, and evaluation runner all run in the service process, locally and hosted. Authentication is placed at the API edge, with the hosted mechanism left as an adapter behind that step, to be chosen when hosting is built. The story endpoints are built from that doc.

How long a conversation thread may grow is open, for both chats. Which integration reaches OpenRouter, and whether a model call retries, are decided in the model-configuration and agents docs.

Restart durability for a workflow and the later candidate exploration and character queries wait in the future work doc. Nothing in the proof of concept needs them. There is no review gate before a commit: the writer's review is the history view and its revert, as [architecture/agents.md](architecture/agents.md) says.

## Where the version 3 concept's workstreams landed

The Linear project listed nine workstreams. Each one has a home.

| Workstream | Home |
| --- | --- |
| Overall V3 design and migration model | This page. |
| Local-first and deployment-ready storage, multi-tenancy | [architecture/persistence.md](architecture/persistence.md). The frontend split is the Python API, owned by [architecture/application.md](architecture/application.md). The authentication mechanism waits with hosting, in [future-work.md](future-work.md). |
| Durable long-running workflow orchestration | Waits, in [future-work.md](future-work.md). The early durable artifact is the last successful commit. |
| Eval-first evaluation | [architecture/evaluations.md](architecture/evaluations.md). |
| Event graph and signal model | [story-bible.md](story-bible.md). Events with spans, relationships as Assertions, no signals. |
| Plot planning around narrative intent | [architecture/agents.md](architecture/agents.md). Direct writes on the arc chat. The narrative planner and the scene graph are there too. |
| Plot exploration and character queries | [architecture/agents.md](architecture/agents.md), as later additions. They wait in [future-work.md](future-work.md). |
| Context assembly | [architecture/prompt-assembly.md](architecture/prompt-assembly.md). Read tools. |
| Cost, latency, and observability | [architecture/llm-debug-logging.md](architecture/llm-debug-logging.md) for the record, [architecture/evaluations.md](architecture/evaluations.md) for cost per run. No budget. |

Story Space & Timeline stays a separate project. A place is an Entity; routes, whereabouts, and the scrubber are not in this architecture.