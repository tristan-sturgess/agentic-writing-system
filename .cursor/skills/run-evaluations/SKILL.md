---
name: run-evaluations
description: >-
  Runs the evaluation suite in a temporary data directory and imports the
  results into the repo data directory so they show on the evaluation history
  page. Use when a coding agent is asked to run the evaluation suite or to
  record a prompt, model, or workflow change against it so the results show
  on the app's evaluation history page.
---

# Run evaluations

Use a temporary directory outside the repo as `WRITING_DATA_DIR`. Do not run the suite against the repo `data/` directory while the server may have it open. Do not start a second server.

Do not print, log, or copy the API key into the chat or into the repo.

Run the commands below from the repository root in PowerShell. The temp dir should be outside the repo (for example under `$env:TEMP`). Setting `$env:WRITING_DATA_DIR` applies to later commands in that same session.

## Load

```powershell
$env:WRITING_DATA_DIR = Join-Path $env:TEMP "aws-eval-run"
poetry run python -m agentic_writing_system eval load
```

The CLI `run` command is one fixture. A load line `fixture_id version N  title` is a fixture. A line that starts with `set ` is a suite set, not a fixture id. Running each fixture id from `eval load`'s output is the way to cover the suite. Do not invent a CLI run-all. The HTTP API has run-all; use the CLI commands named here. A set is launched from the evaluations screen.

## Run

`poetry run python -m agentic_writing_system eval run <fixture_id>` with `--app-dir` pointed at the repo `data/` directory (reads the API key and the config document from there, does not write that directory). Do not pass `--config`, `--judge-config`, `--probe-config`, `--outline-config`, `--critique-config`, or `--rewrite-config` unless the user asked to compare a specific config. Omitted configs use each node's registry default as stored in that config document, not the Settings node selection.

Pass `--comment` as a one-line summary of the change and `--base-commit` from `git rev-parse HEAD`.

`WRITING_DATA_DIR` stays the temporary directory from Load.

```powershell
$base = git rev-parse HEAD
poetry run python -m agentic_writing_system eval run <fixture_id> --app-dir data --comment "<one-line summary of the change>" --base-commit $base
```

Repeat that command once per fixture id from the load output.

## Import

Then `poetry run python -m agentic_writing_system eval import --from <that temp dir> --into <repo data/ directory>`.

```powershell
poetry run python -m agentic_writing_system eval import --from $env:WRITING_DATA_DIR --into data
```

After import, the history is at `/evaluations` in the app that is already serving that data directory. The agent does not need to open the browser unless asked.
