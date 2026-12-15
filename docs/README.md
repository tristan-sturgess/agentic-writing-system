# Creative Writing System

This repository is the version 3 build of a creative writing system for fiction. The Story Bible records and rules, the story store, the commit, the story endpoints, and import are built. So are the views: the records view, the timeline with the Entities and Arcs on it, the entities view, and the graph, each at its own address, with one detail panel they share. Every kind of record can be created, edited, and deleted on screen, and the story's framing can be edited. A history lists a story's commits, a commit can be reverted, and a story can be exported. The story list creates an empty story and removes one. The agent does neither. A client of the API can read part of a story, a refusal names the write it came from, and a commit, a revert, or an import can carry a `run_id` the history shows. The tools the arc-planning agent will call are specified. Model configs, the user's API key, and the Settings screen that edits them are built. So are the shared agent builder, which puts a config's prefix on the request and tries a transient failure again, and the call log, which records every model call and tool call an agent makes. The arc-planning agent is built and runs from a command: it reads and writes a story through its tools, each write a commit the history shows, on a conversation that is kept between prompts. The chat view sends a prompt from the screen as a turn the service owns, shows the reply and the tool calls as they stream, and can stop the turn, and the other views show the agent's writes as they land. The history shows the commits of one turn together, the agent's or a client's, and a turn can be reverted whole. The writer can edit while a turn runs and neither write is lost: a write the other's commit moved is reapplied when its own records are unchanged, and is otherwise returned as a conflict. A turn whose process died is reported as interrupted and does not block the next prompt, and a stream that drops is replayed from where it stopped. The call list shows every model call and tool call, a turn's together, with what the model was sent shown as plain text. [build-sequence.md](build-sequence.md) says what is next. The documents below are the design the build follows.

The Story Bible is the shared object. The user can inspect and edit it directly. Agents do most of the work, with revision loops. Measuring whether a prompt or workflow change actually helped is a requirement, not a follow-up.

## Where to start

Read [vision.md](vision.md) for what the system is, then [architecture.md](architecture.md) for the parts and the doc that owns each one. To start building, read [build-sequence.md](build-sequence.md) for the step that is next and the docs it is bound by.

## Documents

Paths are relative to `docs/`.

| Path | Question it answers |
| --- | --- |
| [vision.md](vision.md) | What the system is for, how a writing session goes, and what this version is leaving until later. |
| [story-bible.md](story-bible.md) | What the Story Bible stores, how the objects connect, and how user edits differ from agent edits. |
| [architecture.md](architecture.md) | How the pieces fit: boundaries, and which subsystem doc owns each concern. |
| [architecture/model-configuration.md](architecture/model-configuration.md) | How the user selects OpenRouter models and how a system-prompt prefix is applied on every call that uses a config. |
| [architecture/prompt-assembly.md](architecture/prompt-assembly.md) | How a model's prompt is composed, and which kinds of context belong in the system prompt versus a specific message. |
| [architecture/llm-debug-logging.md](architecture/llm-debug-logging.md) | How every model call is recorded, so the record is the prompt and response the model actually saw. |
| [architecture/persistence.md](architecture/persistence.md) | How a story is stored locally, how that maps to Railway and multiple users, and how concurrent updates land. |
| [architecture/agents.md](architecture/agents.md) | How agents read and write the Story Bible, and what the arc-planning, narrative-planning, and scene-writing workflows are responsible for. |
| [architecture/evaluations.md](architecture/evaluations.md) | What is scored, what an evaluation run stores, and how cost and latency sit on that same run. |
| [architecture/application.md](architecture/application.md) | What the Python API does: how a request becomes a user, how a turn is started, streamed, and stopped, which endpoints are built and which are planned, and where the background routines run. The frontend is a client of it. |
| [ui.md](ui.md) | Which screens exist, how they are reached, what they share, and the questions each view must answer. |
| [ui/timeline.md](ui/timeline.md) | How the timeline draws Events in story time, and the questions it must answer. |
| [ui/entities.md](ui/entities.md) | How the entities view draws one Entity's Properties and Assertions, and the questions it must answer. |
| [ui/graph.md](ui/graph.md) | How the graph draws every record and the references between them, and the questions it must answer. |
| [build-sequence.md](build-sequence.md) | The order the proof of concept is built in, what is built so far, and which docs each part depends on. |
| [future-work.md](future-work.md) | What waits until after the proof of concept, and the decisions that wait with it. |
| [open-questions.md](open-questions.md) | Decisions the proof of concept still has to make, each one naming the doc that will close it. A decision that has been made is stated in the doc that owns its area. |

### Model selection

How a model is surveyed for the four roles. The roles and the seeds are in the model-configuration doc. A snapshot does not change a seed.

| Path | Question it answers |
| --- | --- |
| [model-selection/README.md](model-selection/README.md) | Which measures a survey records, what each one means, and how the next snapshot is recorded. |
| [model-selection/roles.md](model-selection/roles.md) | Why the four roles differ, and how a new node is classified. |
| [model-selection/2026-07/report.md](model-selection/2026-07/report.md) | The July 2026 baseline: the candidate list, the prices and scores, and the bundles chosen then. Structure's seed is still that survey's choice. |
| [model-selection/2026-12-03/report.md](model-selection/2026-12-03/report.md) | The 3 December 2026 survey. Writing, orchestration, and judgment default to newer models recorded there; the choices and the reason are in the model-configuration doc. A snapshot does not otherwise change a seed. |

### Related work outside this set

The [Story Space & Timeline](https://linear.app/tristansturgess/project/story-space-and-timeline-d288b09de38f) project covers locations, routes, whereabouts, and a time scrubber. It stays separate until a later decision pulls it in. Until then a place is an ordinary Entity in the Story Bible.

## How these documents were written

The set was written from the version 2 docs and the version 3 concept in Linear, one step per session, each step reviewed before the next. The source snapshots, the import inventory, and the working drafts were removed in Step 13. They remain in git history.

| Step | Work | Status |
| --- | --- | --- |
| 1 | Finalize the document list | Done |
| 2 | Vision | Done |
| 3 | Story Bible | Done |
| 4 | Model configuration | Done |
| 5 | Prompt assembly | Done |
| 6 | LLM debug logging | Done |
| 7 | Persistence, tenancy, and concurrency | Done |
| 8 | Agents and arc planning | Done |
| 9 | Evaluations and observability | Done |
| 10 | Build sequence | Done |
| 11 | Architecture overview | Done |
| 12 | Application layer | Done |
| 13 | Final coverage review | Done |
