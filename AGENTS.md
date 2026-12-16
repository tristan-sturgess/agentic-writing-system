# AGENTS.md

Guidance for AI coding agents working in this repository. This file is a first draft. Several decisions are still open, and it will change as they close.

## What this project is

A workspace for writing long-form fiction. The writer describes the story they want, agents turn that description into a Story Bible (entities, properties, assertions, events, arcs) and later into prose, and the writer inspects, edits, and steers the result. The Story Bible is the shared object. Agents write to it through tools; the writer edits it directly; both go through the same commit, and every change can be seen and reverted.

Measuring whether a prompt, model, or workflow change actually helped is part of the product, not a follow-up.

The Story Bible and the views are built. The Story Bible is the records and rules, the story store on SQLite, the commit, the story endpoints, and import. The views are the records view, a route per view, the detail panel, the edge on a time point that names an Event, story time from the service, the timeline, including the Entities and Arcs on it, the entities view, and the graph. Every kind of record can be created, edited, and deleted in the detail panel, and the story's framing can be edited on the records view. History, revert, and export are built, and editing is finished. The story list creates an empty story and removes one. The agent does neither. A client of the API can read part of a story, a refusal names the write it came from, and a commit, a revert, or an import can carry a `run_id` the history shows. The tools the arc-planning agent will call are specified. Model configs, the user's API key, and the Settings screen that edits them are built. So are the shared agent builder, which puts a config's prefix on the request and tries a transient failure again, and the call log, which records every model call and tool call an agent makes. The arc-planning agent is built and runs from a command: it reads and writes a story through its tools, each write a commit the history shows, on a conversation that is kept between prompts. The chat view sends a prompt from the screen as a turn the service owns, shows the reply and the tool calls as they stream, and can stop the turn, and the other views show the agent's writes as they land. The history shows the commits of one turn together, the agent's or a client's, and a turn can be reverted whole. The writer can edit while a turn runs and neither write is lost: a write the other's commit moved is reapplied when its own records are unchanged, and is otherwise returned as a conflict. A turn whose process died is reported as interrupted and does not block the next prompt, and a stream that drops is replayed from where it stopped. The call list shows every model call and tool call, a turn's together, with what the model was sent shown as plain text. `docs/build-sequence.md` says what is next. The design lives in `docs/`.

## What the project is for

The project's owner is building it to learn about and experiment with agentic workflows and evaluating agentic systems. Spend design effort accordingly:

- **Design carefully:** agent workflows, tools, prompt assembly, model-call logging, and evaluations (fixtures, checks, the judge, run comparison).
- **Keep simple:** the UI, the data store, auth, deployment, and other supporting infrastructure. They must be correct and meet what the docs require, but prefer the plainest approach that does, and do not add machinery the current step does not need.

When a supporting piece starts to need a lot of design, say so and propose the simpler version before building it.

## You, the docs, and the code

The project owner decides what to build. `docs/` is the written record of those decisions: the vision, the architecture, what is settled, and what is still open. The code implements the docs.

- **The owner's request wins.** A request that differs from the docs is not a conflict to resolve or a reason to push back. It means the docs are about to change. Point out what else in the docs the change touches, so the owner decides with the full picture, then plan the update.
- **Plan against the docs.** Before planning, read `docs/README.md`, then the docs that own the area you are touching. `docs/architecture.md` maps each part of the system to its doc. Design against what they say, not against assumptions or what the code happens to do.
- **Docs change first.** When a plan changes the vision, the architecture, a settled decision, or a documented rule, its first step is updating the docs, and the owner agrees to that before the code changes.
- **The docs win over everything except the owner.** If the code and a doc disagree, the code is presumed wrong. If the docs seem wrong to you, raise it. Do not change a doc to match code you wrote, or to make a task easier, without the owner agreeing.
- `docs/build-sequence.md` sets the order of work for the proof of concept. Build the current step, not a later one. It is the only place the work is numbered. Every other doc, and this file, says what is built and what is planned, and does not name a part of the build sequence by number.
- `docs/future-work.md` holds work for after the proof of concept, and the decisions that wait with it. Do not build from it unless the owner asks.
- `docs/open-questions.md` lists the decisions the proof of concept still has to make. When a task needs an open question answered, ask the owner rather than deciding it silently. A decision that has been made is not kept there: it is stated in the doc that owns its area, with a short reason where the reason matters, and the question is removed from the list. Do not reopen a decision a doc states unless the owner asks.

## Work in small, visible steps

This is a large project. Progress should come in small steps the owner can see, not in long stretches of invisible work.

- When planning or designing a change, help break it into steps that each leave something visible and working: a test that passes, a command whose output shows the new behavior, or a screen that does something new. Aim for steps that fit in about a day.
- Prefer the smallest step that moves the build sequence forward. Defer anything the step does not need, and note it in the plan or in `docs/open-questions.md` instead of building it.
- Small does not mean sloppy. Each step is done properly: it follows the docs, it is tested, and it does not leave hacks, stubs that pretend to work, or shortcuts that a later step has to undo. If doing it right is bigger than one step, say so and split the work. Do not shrink it by cutting corners.
- Keep the number of decisions per step small. When a step needs a decision, present the few options that matter, recommend one, and leave the rest for later.
- When a request is large, propose the split before starting.

## Tech stack

Use these. Changing one is an architecture change: update the docs first.

- **Python 3.14**, managed with **Poetry**.
- **FastAPI** for the API, served by Uvicorn. Server-sent events use FastAPI's `EventSourceResponse`.
- **LangGraph** for agent orchestration, with agents built through LangChain's `create_agent` and one shared builder (see `docs/architecture.md`).
- **Pydantic** for record, tool, and request schemas.
- **OpenRouter** for model access, using the user's own API key, reached through **`langchain-openrouter`** (`ChatOpenRouter`). `docs/architecture/model-configuration.md` says why.
- **SQLAlchemy 2.1** (async) for the stores, with **Alembic** for migrations. **SQLite** locally through `aiosqlite`, **Postgres** when hosted through `psycopg`. LangGraph's SQLite and Postgres checkpointers hold conversation threads.
- **pytest** for tests, **Ruff** for linting and formatting, **mypy** for type checking.
- **Railway** as the eventual hosted target. The local app comes first.
- **Playwright** for Python, with Chromium, as a development-only tool in a Poetry dev group. It drives the screenshot command for the graph, so a layout can be judged and compared from images. It is not part of the app and does not test screens: a screenshot goes with the report of a check in the browser.
- The UI is a **separate frontend** that talks only to the Python API. It lives in `frontend/`: **React** and **TypeScript**, built by **Vite**, with **Mantine** for components, managed with **npm** on Node 22.12 or later. **Vitest** for its tests, **ESLint** for linting. Its API types are generated from the service's OpenAPI document. `docs/architecture/application.md` says how it is built and served. `docs/ui.md` says which screens exist and the questions each view must answer, and each view has its own doc under `docs/ui/`. Before changing `frontend/`, read `.cursor/rules/frontend-mantine.mdc` and use the Mantine MCP server in `.cursor/mcp.json`. Forms, comboboxes, and custom components have skills under `frontend/.agents/skills/`.

## Testing

Test enough to show the step works as intended. At this stage that is not exhaustive coverage. Prefer a few tests that would catch a real break over many that restate the code.

- A step is done when `pytest`, `ruff check`, `ruff format --check`, and `mypy` all pass.
- A step that touches `frontend/` is done when `npm --prefix frontend run check` also passes: the generated API types are current, and the lint, the tests, the type check, and the build pass. Frontend tests cover logic that does not render, such as laying spans out in story time. A screen is not tested by rendering it in a test; it is checked by using it in a browser against a service on a scratch data directory, and the report says what was done and what was seen.
- A Story Bible rule gets a test for the case it refuses, and that test asserts what the refusal carries (the field or record, the legal ids, the referring records), because an agent corrects itself from that payload.
- Store tests use a real SQLite file in a temporary directory, with the schema from the real migration. Do not mock the store or the engine.
- Endpoint tests call the app in-process and test the mapping from outcome to response. They do not test the rules a second time.
- Once a step touches the API, also use it the way a client would. Start the service on a scratch data directory and a spare port, never on the real `data/`, send requests with `scripts/story_api.py` or `curl`, and try a few inputs the tests do not name. Report what you sent and what came back. An evaluation whose results should appear on the history page is run in a temporary directory and imported, as `.cursor/skills/run-evaluations/SKILL.md` says, rather than by pointing the runner at `data/` directly.
- A bug found that way becomes a failing test before it is fixed.
- If a response is correct by the docs but hard to act on, tell the owner. Do not change the contract to suit the caller; the docs change first.

## Commands

```bash
poetry install              # create .venv and install dependencies
poetry run pytest           # tests
poetry run ruff check .     # lint
poetry run ruff format .    # format
poetry run mypy             # type check
poetry run python -m agentic_writing_system serve    # the API on http://127.0.0.1:8000, docs at /api/docs
poetry run python scripts/story_api.py --help        # command-line client for the story endpoints
poetry run python -m agentic_writing_system call "<prompt>"   # one model call with no tools, and its record from the call log
poetry run python -m agentic_writing_system chat <story_id> "<prompt>"   # one arc-planning turn on that story; --new starts a new conversation
poetry run python -m agentic_writing_system eval load                     # load samples/evals and the suite sets into the application database
poetry run python -m agentic_writing_system eval run <fixture_id>         # one run; repeat --config for another writer config. Optional: --outline-config, --critique-config, --rewrite-config, --judge-config, --probe-config, --comment, --base-commit, --app-dir. An omitted config uses the node's default
poetry run python -m agentic_writing_system eval import --from <scratch> --into <app data dir>  # copy finished runs into the app data directory
poetry run playwright install chromium               # once, the browser the screenshot command drives
poetry run python scripts/graph_screenshot.py --help # a PNG of a story's graph from a running service

npm --prefix frontend install        # install the frontend's dependencies (Node 22.12 or later)
npm --prefix frontend run build      # build the frontend into frontend/dist, which `serve` then serves at /
npm --prefix frontend run dev        # the frontend with live reload on http://localhost:5173, forwarding /api to the service
npm --prefix frontend run check      # API types current, lint, tests, type check, and build
npm --prefix frontend run api-types  # regenerate frontend/src/api/schema.d.ts after an endpoint or a schema changes
```

On Windows, run the frontend commands from a path with an uppercase drive letter (`E:\dev\...` or `/e/dev/...` in Git Bash), or from inside `frontend/`. From a lowercase `e:\...` path Vitest loads twice and every test file fails with "Vitest failed to find the current suite".

`serve` runs without a frontend build; the API works and `/` says how to build. The dev server forwards `/api` to `http://127.0.0.1:8000`, or to the address in `WRITING_API_URL` when the service is on another port.

The service keeps its data in `data/`, or in the directory named by `WRITING_DATA_DIR`. `samples/sample_story.json` is a small story to import: `poetry run python scripts/story_api.py import samples/sample_story.json`.
