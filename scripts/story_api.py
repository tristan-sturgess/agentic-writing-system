#!/usr/bin/env python3
"""Command-line client for the story API."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_PREFIX = "/api"


def _read_json_file(path: str) -> Any:
    if path == "-":
        return json.load(sys.stdin)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _http(
    method: str,
    base_url: str,
    path: str,
    body: object | None = None,
) -> tuple[int, bytes]:
    url = base_url.rstrip("/") + path
    payload: bytes | None = None
    headers: dict[str, str] = {}
    if body is not None:
        payload = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = Request(url, data=payload, headers=headers, method=method)
    try:
        with urlopen(request) as response:
            return response.status, response.read()
    except HTTPError as exc:
        return exc.code, exc.read()
    except URLError:
        print(f"The server is not reachable at {base_url}", file=sys.stderr)
        raise SystemExit(2) from None


def _emit(status: int, raw: bytes) -> int:
    print(status)
    if raw:
        try:
            parsed = json.loads(raw)
            print(json.dumps(parsed, indent=2, ensure_ascii=False))
        except json.JSONDecodeError:
            print(raw.decode("utf-8", errors="replace"))
    return 0 if 200 <= status < 300 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Drive the story HTTP API.")
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="API origin (default: http://127.0.0.1:8000)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List stories")
    sub.add_parser("create", help="Create an empty story")

    get_p = sub.add_parser("get", help="Get one story")
    get_p.add_argument("story_id")

    times_p = sub.add_parser(
        "event-times",
        help="Print a story's Events resolved to story time",
    )
    times_p.add_argument("story_id")

    statements_p = sub.add_parser(
        "statement-times",
        help="Print each Property and Assertion span resolved to story time",
    )
    statements_p.add_argument("story_id")

    in_force_p = sub.add_parser(
        "in-force",
        help="Print the statements in force at a story time",
    )
    in_force_p.add_argument("story_id")
    in_force_p.add_argument("--timestamp", default=None, help="A story-time timestamp")
    in_force_p.add_argument(
        "--event-id", default=None, help="An Event to read as the time"
    )
    in_force_p.add_argument(
        "--edge",
        choices=("start", "end"),
        default=None,
        help="Which end of --event-id. Required with --event-id",
    )
    in_force_p.add_argument(
        "--about",
        action="append",
        default=None,
        help="An Entity or Event the statements must be about. Repeatable",
    )

    framing_p = sub.add_parser(
        "framing",
        help="Print the framing fields, the story revision, and a count per kind",
    )
    framing_p.add_argument("story_id")

    records_p = sub.add_parser(
        "records",
        help="Print the id, kind, and primary text of one kind of record",
    )
    records_p.add_argument("story_id")
    records_p.add_argument(
        "kind",
        choices=("entity", "property", "assertion", "event", "unit", "arc"),
    )

    record_p = sub.add_parser(
        "record",
        help="Print one record, with its revision and kind",
    )
    record_p.add_argument("story_id")
    record_p.add_argument("record_id")

    named_p = sub.add_parser(
        "named-by",
        help="Print the records that name one record",
    )
    named_p.add_argument("story_id")
    named_p.add_argument("record_id")

    stretches_p = sub.add_parser(
        "in-force-stretches",
        help="Print the stretches where one Entity's in-force set stays the same",
    )
    stretches_p.add_argument("story_id")
    stretches_p.add_argument("entity_id")

    history_p = sub.add_parser("history", help="Print a story's commits, newest first")
    history_p.add_argument("story_id")
    history_p.add_argument(
        "--source",
        action="append",
        default=None,
        help="Keep commits from this source; repeat for more than one",
    )
    history_p.add_argument(
        "--thread-id",
        default=None,
        help="Keep commits of this conversation; '' keeps commits with none",
    )
    history_p.add_argument(
        "--run-id",
        default=None,
        help="Keep commits with this run id; '' keeps commits with none",
    )
    history_p.add_argument(
        "--from",
        dest="from_time",
        default=None,
        help="Keep commits at or after this timestamp, which names its time zone",
    )
    history_p.add_argument(
        "--to",
        dest="to_time",
        default=None,
        help="Keep commits before this timestamp, which names its time zone",
    )

    export_p = sub.add_parser("export", help="Write the export document to a file")
    export_p.add_argument("story_id")
    export_p.add_argument("file", help="Path to write")

    revert_p = sub.add_parser(
        "revert", help="Undo one or more commits, newest first, or one whole turn"
    )
    revert_p.add_argument("story_id")
    revert_p.add_argument(
        "commit_ids", nargs="*", help="Commit ids to undo; none with --turn-run-id"
    )
    revert_p.add_argument(
        "--turn-run-id",
        default=None,
        help="Undo the group of commits with this run id instead of naming commits",
    )
    revert_p.add_argument(
        "--turn-thread-id",
        default=None,
        help="The conversation of that turn; leave out for a client's piece of work",
    )
    revert_p.add_argument(
        "--run-id",
        default=None,
        help="The id a client that is not these screens gives this revert",
    )

    delete_p = sub.add_parser("delete", help="Delete a story")
    delete_p.add_argument("story_id")

    commit_p = sub.add_parser("commit", help="Post a commit body")
    commit_p.add_argument("story_id")
    commit_p.add_argument(
        "file",
        help='JSON file with {"writes": [...]}; use - for stdin',
    )
    commit_p.add_argument(
        "--run-id",
        default=None,
        help="Record the commit with source api and this id",
    )

    import_p = sub.add_parser("import", help="Import a story document")
    import_p.add_argument("file", help="JSON story document; use - for stdin")
    import_p.add_argument(
        "--run-id",
        default=None,
        help="The id a client that is not these screens gives this import",
    )

    args = parser.parse_args(argv)
    base: str = args.base_url

    if args.command == "list":
        status, raw = _http("GET", base, f"{API_PREFIX}/stories")
    elif args.command == "create":
        status, raw = _http("POST", base, f"{API_PREFIX}/stories")
    elif args.command == "get":
        status, raw = _http("GET", base, f"{API_PREFIX}/stories/{args.story_id}")
    elif args.command == "framing":
        status, raw = _http(
            "GET", base, f"{API_PREFIX}/stories/{args.story_id}/framing"
        )
    elif args.command == "records":
        query = urlencode([("kind", args.kind)])
        status, raw = _http(
            "GET", base, f"{API_PREFIX}/stories/{args.story_id}/records?{query}"
        )
    elif args.command == "record":
        status, raw = _http(
            "GET",
            base,
            f"{API_PREFIX}/stories/{args.story_id}/records/{args.record_id}",
        )
    elif args.command == "named-by":
        status, raw = _http(
            "GET",
            base,
            f"{API_PREFIX}/stories/{args.story_id}/records/{args.record_id}/named-by",
        )
    elif args.command == "event-times":
        status, raw = _http(
            "GET", base, f"{API_PREFIX}/stories/{args.story_id}/event-times"
        )
    elif args.command == "statement-times":
        status, raw = _http(
            "GET", base, f"{API_PREFIX}/stories/{args.story_id}/statement-times"
        )
    elif args.command == "in-force":
        pairs: list[tuple[str, str]] = [
            (key, value)
            for key, value in (
                ("timestamp", args.timestamp),
                ("event_id", args.event_id),
                ("edge", args.edge),
            )
            if value is not None
        ]
        if args.about:
            pairs.extend(("about", value) for value in args.about)
        query = urlencode(pairs)
        path = f"{API_PREFIX}/stories/{args.story_id}/in-force"
        if query:
            path = f"{path}?{query}"
        status, raw = _http("GET", base, path)
    elif args.command == "in-force-stretches":
        query = urlencode([("entity_id", args.entity_id)])
        status, raw = _http(
            "GET",
            base,
            f"{API_PREFIX}/stories/{args.story_id}/in-force-stretches?{query}",
        )
    elif args.command == "history":
        filters: list[tuple[str, str]] = [
            ("source", value) for value in args.source or []
        ]
        filters.extend(
            (key, value)
            for key, value in (
                ("thread_id", args.thread_id),
                ("run_id", args.run_id),
                ("from", args.from_time),
                ("to", args.to_time),
            )
            if value is not None
        )
        path = f"{API_PREFIX}/stories/{args.story_id}/history"
        if filters:
            path = f"{path}?{urlencode(filters)}"
        status, raw = _http("GET", base, path)
    elif args.command == "export":
        status, raw = _http("GET", base, f"{API_PREFIX}/stories/{args.story_id}/export")
        if not 200 <= status < 300:
            return _emit(status, raw)
        document = json.loads(raw)
        Path(args.file).write_text(
            json.dumps(document, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(status)
        return 0
    elif args.command == "revert":
        # The body is what was asked for. The service says what is wrong with it.
        body: dict[str, object] = {}
        if args.commit_ids:
            body["commit_ids"] = args.commit_ids
        if args.turn_run_id is not None or args.turn_thread_id is not None:
            turn: dict[str, str] = {}
            if args.turn_thread_id is not None:
                turn["thread_id"] = args.turn_thread_id
            if args.turn_run_id is not None:
                turn["run_id"] = args.turn_run_id
            body["turn"] = turn
        if args.run_id is not None:
            body["run_id"] = args.run_id
        status, raw = _http(
            "POST",
            base,
            f"{API_PREFIX}/stories/{args.story_id}/revert",
            body,
        )
    elif args.command == "delete":
        status, raw = _http("DELETE", base, f"{API_PREFIX}/stories/{args.story_id}")
    elif args.command == "commit":
        body = _read_json_file(args.file)
        if args.run_id is not None:
            body["run_id"] = args.run_id
        status, raw = _http(
            "POST",
            base,
            f"{API_PREFIX}/stories/{args.story_id}/commits",
            body,
        )
    elif args.command == "import":
        document = _read_json_file(args.file)
        path = f"{API_PREFIX}/stories/import"
        if args.run_id is not None:
            path = f"{path}?{urlencode([('run_id', args.run_id)])}"
        status, raw = _http("POST", base, path, document)
    else:
        parser.error(f"unknown command {args.command!r}")
        return 1

    return _emit(status, raw)


if __name__ == "__main__":
    raise SystemExit(main())
