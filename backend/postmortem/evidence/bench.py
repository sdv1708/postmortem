from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from .generator import generate_log
from .store import EvidenceStore

# The acceptance limits of ADR 0047, for 1,000,000 lines on the CI runner.
LIMITS_MS = {"ingest": 60_000, "pattern search": 500, "line fetch": 50}

_SOURCE = "service.log"
_PATTERNS = [
    "connection pool exhausted",
    "ERROR",
    r"timeout after \d{4} ms$",
    r"(?i)order-db.*duration_ms=9\d+",
    "no line has this text",
]
_REPEATS = 5
_FETCH_LINES = 100


def run_bench(line_count: int) -> dict[str, float]:
    """Return the time of each operation in ms. Search and fetch report their slowest call."""
    with TemporaryDirectory() as folder:
        log = Path(folder) / _SOURCE
        write_log(log, line_count)
        with EvidenceStore(Path(folder) / "store") as store, open(log, "rb") as stream:
            ingest_ms = _time_ms(lambda: store.ingest(_SOURCE, stream))
        # A new store has none of the state that the ingest left in memory.
        with EvidenceStore(Path(folder) / "store") as store:
            starts = [1, line_count // 2, max(1, line_count - _FETCH_LINES)]
            fetches = [
                _time_ms(lambda: store.fetch(_SOURCE, first, first + _FETCH_LINES - 1))
                for _ in range(_REPEATS)
                for first in starts
            ]
            searches = [
                _time_ms(lambda: store.search(pattern))
                for _ in range(_REPEATS)
                for pattern in _PATTERNS
            ]
    return {"ingest": ingest_ms, "pattern search": max(searches), "line fetch": max(fetches)}


def write_log(path: Path, line_count: int) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as log:
        log.writelines(f"{line}\n" for line in generate_log(line_count))


def _time_ms(operation: Callable[[], object]) -> float:
    started = perf_counter()
    operation()
    return (perf_counter() - started) * 1000
