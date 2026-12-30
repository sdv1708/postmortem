"""Commands of the evidence store: python -m postmortem.evidence --help."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from . import bench
from .generator import write_log
from .intake_table import format_counts
from .store import EvidenceStore


def main(arguments: Sequence[str] | None = None) -> int:
    options = _parser().parse_args(arguments)
    try:
        return options.command(options)
    except (LookupError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def _ingest(options: argparse.Namespace) -> int:
    with EvidenceStore(options.store) as store, open(options.log, "rb") as stream:
        summary = store.ingest(options.source or options.log.name, stream)
    times = "none"
    if summary.first_time and summary.last_time:
        times = f"{summary.first_time.isoformat()} to {summary.last_time.isoformat()}"
    print(f"source        {summary.source}")
    print(f"lines         {summary.line_count}")
    print(f"records       {summary.record_count}")
    print(f"templates     {summary.template_count}")
    print(f"parse rate    {summary.parse_rate:.2%}")
    print(f"formats       {format_counts(summary.formats)}")
    print(f"components    {', '.join(summary.components) or '-'}")
    print(f"time range    {times}")
    print(f"stored size   {summary.stored_bytes:,} bytes")
    print(f"content hash  {summary.content_hash}")
    for warning in summary.warnings:
        print(f"warning       {warning}")
    return 0


def _search(options: argparse.Namespace) -> int:
    with EvidenceStore(options.store) as store:
        page = store.search(
            options.pattern,
            source=options.source,
            start=options.start,
            end=options.end,
            limit=options.limit,
            cursor=options.cursor,
        )
    for line in page.lines:
        print(f"{line.source}:{line.number}: {line.text}")
    next_page = f'Next page: --cursor "{page.next_cursor}"' if page.next_cursor else "No next page."
    print(f"{len(page.lines)} of {page.total} matches. {next_page}")
    return 0


def _fetch(options: argparse.Namespace) -> int:
    with EvidenceStore(options.store) as store:
        for line in store.fetch(options.source, options.first, options.last):
            print(line.text)
    return 0


def _generate(options: argparse.Namespace) -> int:
    write_log(options.log, options.lines)
    return 0


def _bench(options: argparse.Namespace) -> int:
    timings = bench.run_bench(options.lines)
    print(f"{options.lines:,} lines")
    print(f"{'operation':<16}{'time':>12}{'limit':>12}  result")
    missed = 0
    for name, elapsed in timings.items():
        limit = bench.LIMITS_MS[name]
        missed += elapsed > limit
        print(
            f"{name:<16}{elapsed:>9,.1f} ms{limit:>9,} ms  {'FAIL' if elapsed > limit else 'pass'}"
        )
    return int(missed > 0)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m postmortem.evidence")
    commands = parser.add_subparsers(required=True)
    store = argparse.ArgumentParser(add_help=False)
    store.add_argument(
        "--store", type=Path, default=Path(".evidence"), help="folder of one Incident (.evidence)"
    )

    ingest = commands.add_parser(
        "ingest", parents=[store], help="store a log file and print its intake report"
    )
    ingest.add_argument("log", type=Path)
    ingest.add_argument("--source", help="source name (default: the file name)")
    ingest.set_defaults(command=_ingest)

    search = commands.add_parser("search", parents=[store], help="find lines by text pattern")
    search.add_argument("pattern", help="RE2 regular expression; (?i) ignores case")
    search.add_argument("--source", help="search one source only")
    search.add_argument(
        "--from", dest="start", type=datetime.fromisoformat, help="first time, included"
    )
    search.add_argument("--to", dest="end", type=datetime.fromisoformat, help="last time, excluded")
    search.add_argument("--limit", type=int, default=50, help="lines on one page (50)")
    search.add_argument("--cursor", help="cursor that the previous page printed")
    search.set_defaults(command=_search)

    fetch = commands.add_parser("fetch", parents=[store], help="print lines FIRST to LAST")
    fetch.add_argument("source")
    fetch.add_argument("first", type=int)
    fetch.add_argument("last", type=int)
    fetch.set_defaults(command=_fetch)

    generate = commands.add_parser("generate", help="write a realistic service log")
    generate.add_argument("lines", type=int)
    generate.add_argument("log", type=Path)
    generate.set_defaults(command=_generate)

    benchmark = commands.add_parser("bench", help="time ingest, search, and fetch")
    benchmark.add_argument("--lines", type=int, default=1_000_000)
    benchmark.set_defaults(command=_bench)
    return parser


if __name__ == "__main__":
    # A log can hold characters that the Windows console code page does not have.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
