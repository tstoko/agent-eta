"""``eta-otel import``: send the GenAI spans of an OTLP JSON file to an ETA server."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence

from universal_eta import Client, Stats

from eta_otel.mapping import MappingConfig, SpanRecord, map_spans
from eta_otel.otlp import OtlpError, read_otlp_json


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="eta-otel", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    importing = commands.add_parser(
        "import",
        help="map OTLP JSON trace files and send the events",
        description="Sending a file again changes nothing: event ids come from the spans.",
    )
    importing.add_argument("files", nargs="+", metavar="FILE", help="OTLP JSON, or one per line")
    importing.add_argument("--url", default=os.environ.get("ETA_URL"), help="or ETA_URL")
    importing.add_argument(
        "--api-key", default=os.environ.get("ETA_API_KEY"), help="or ETA_API_KEY"
    )
    importing.add_argument(
        "--allow-insecure-http",
        action="store_true",
        help="send the key over plain http to another computer (a private network you trust)",
    )
    importing.add_argument("--workflow", help="workflow id for spans that name none")
    importing.add_argument(
        "--keep",
        action="append",
        default=[],
        metavar="ATTRIBUTE",
        help="also copy this attribute of yours (numbers, flags and short values only)",
    )
    importing.add_argument("--retries", type=int, default=3)
    importing.add_argument("--timeout", type=float, default=30.0, help="seconds per request")
    importing.add_argument("--dry-run", action="store_true", help="map and count, send nothing")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Exit code 0: everything was delivered. 1: something was not. 2: nothing was tried."""
    args = build_parser().parse_args(argv)
    try:
        config = MappingConfig(extra_attributes=tuple(args.keep), workflow_id=args.workflow)
        spans: list[SpanRecord] = []
        invalid = 0
        for path in args.files:
            found = read_otlp_json(path)
            spans += found.spans
            invalid += found.invalid
        if not args.dry_run and not args.url:
            raise ValueError("--url (or ETA_URL) is needed to send; or use --dry-run")
        client = Client(
            None if args.dry_run else args.url,
            args.api_key,
            timeout=args.timeout,
            max_retries=args.retries,
            allow_insecure_http=args.allow_insecure_http,
        )
    except OtlpError as exc:
        print(f"eta-otel: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        message = exc.strerror if isinstance(exc, OSError) else str(exc)
        print(f"eta-otel: {message}", file=sys.stderr)
        return 2
    result = map_spans(spans, config)
    with client:
        stats: Stats = client.send_events(result.events)
    report = {
        "dry_run": args.dry_run,
        "spans": len(spans),
        "mapped_spans": result.mapped_spans,
        "other_spans": result.other_spans,
        "unfinished_spans": result.unfinished_spans,
        "invalid_spans": result.invalid_spans + invalid,
        "events": len(result.events),
        "accepted": stats.sent - stats.duplicates,
        "duplicates": stats.duplicates,
        "rejected": stats.dropped_rejected,
        "undelivered": stats.dropped_undelivered,
        "error": stats.last_error,
    }
    print(json.dumps(report, indent=2))
    return 0 if stats.dropped == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
