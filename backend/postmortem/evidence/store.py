"""Evidence lines of one Incident, in immutable Parquet files that DuckDB queries (ADR 0047)."""

from __future__ import annotations

import codecs
import hashlib
import os
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from glob import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

import duckdb

from .line_format import JAVA_LOGGING
from .line_records import RecordReader
from .line_time import to_utc

_INGEST_BATCH_BYTES = 4 * 1024 * 1024
# Small row groups keep a line fetch fast: DuckDB decodes a whole group to read one line.
_ROW_GROUP_LINES = 20_000
_MAX_NUMBER = 2**63 - 1
_MAX_LIMIT = 10_000
# By default, DuckDB reads a folder name such as source=x as a column that replaces ours.
_FILES = "read_parquet($files, hive_partitioning = false)"
# The columns of an EvidenceLine. A search sorts by the first two.
_LINE = "source, number, time, text, record, time_uncertain, level, component"


@dataclass(frozen=True)
class EvidenceLine:
    """One line. Its time, level, and component are those of its record, such as a stack trace."""

    source: str
    number: int
    time: datetime | None
    text: str
    # The number of the first line of the record.
    record: int
    # The offset of the time is not known, so the time is read as UTC.
    time_uncertain: bool
    level: str | None
    component: str | None


@dataclass(frozen=True)
class SourceSummary:
    """The intake report of one source."""

    source: str
    line_count: int
    record_count: int
    # The lines that have a time or belong to the record of another line.
    placed_count: int
    uncertain_count: int
    first_time: datetime | None
    last_time: datetime | None
    # The number of records of each format, with the most frequent format first.
    formats: dict[str, int]
    components: tuple[str, ...]
    stored_bytes: int
    content_hash: str

    @property
    def parse_rate(self) -> float:
        return self.placed_count / self.line_count if self.line_count else 1.0

    @property
    def warnings(self) -> list[str]:
        if not self.line_count:
            return ["The source has no lines."]
        found = []
        if count := self.uncertain_count:
            found.append(
                f"The time zone of {_lines(count)} is not known. Their times are read as UTC."
            )
        if count := self.line_count - self.placed_count:
            verb = "has" if count == 1 else "have"
            found.append(f"{_lines(count)} {verb} no time and no record to attach to.")
        return found


@dataclass(frozen=True)
class SearchPage:
    """One page of matches. The total counts the matches on all pages."""

    lines: list[EvidenceLine]
    total: int
    next_cursor: str | None


class SourceConflictError(ValueError):
    """The store already holds other content for this source name."""


class UnknownSourceError(LookupError):
    """The store has no source with this name."""


class EvidenceStore:
    """The only code that opens a Parquet file. One folder holds the sources of one Incident."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._db = duckdb.connect()

    def __enter__(self) -> EvidenceStore:
        return self

    def __exit__(self, *_: object) -> None:
        self._db.close()

    def ingest(self, source: str, stream: BinaryIO) -> SourceSummary:
        """Store each line of the stream. A stored source never changes, so other content raises."""
        digest = hashlib.sha256()
        with self._db.cursor() as db:
            db.execute(
                "CREATE TEMP TABLE lines (number BIGINT, record BIGINT, time TIMESTAMP,"
                " time_uncertain BOOLEAN, format VARCHAR, level VARCHAR, component VARCHAR,"
                " text VARCHAR)"
            )
            reader = RecordReader()
            first = 1
            while batch := stream.readlines(_INGEST_BATCH_BYTES):
                digest.update(b"".join(batch))
                if first == 1:
                    batch[0] = batch[0].removeprefix(codecs.BOM_UTF8)
                texts = [_decode(raw) for raw in batch]
                records, times, uncertain, formats, levels, components = zip(*reader.read(texts))
                db.execute(
                    "INSERT INTO lines SELECT unnest(range($first, $end)),"
                    " unnest($records::BIGINT[]), unnest($times::TIMESTAMP[]),"
                    " unnest($uncertain::BOOLEAN[]), unnest($formats::VARCHAR[]),"
                    " unnest($levels::VARCHAR[]), unnest($components::VARCHAR[]),"
                    " unnest($texts::VARCHAR[])",
                    {
                        "first": first,
                        "end": first + len(batch),
                        "records": list(records),
                        "times": list(times),
                        "uncertain": list(uncertain),
                        "formats": list(formats),
                        "levels": list(levels),
                        "components": list(components),
                        "texts": texts,
                    },
                )
                first += len(batch)
            # This format writes the level on its second line, which can be in another batch.
            db.execute(
                "UPDATE lines SET level = message.level FROM lines message"
                " WHERE lines.format = $format AND lines.number = lines.record"
                " AND message.number = lines.number + 1 AND message.record = lines.record",
                {"format": JAVA_LOGGING},
            )
            if not self._path(source).exists():
                self._write(db, source, digest.hexdigest())
        summary = self._summary(source)
        if summary.content_hash != digest.hexdigest():
            raise SourceConflictError(f"Source {source!r} is already stored with other content.")
        return summary

    def line_counts(self) -> dict[str, int]:
        """Return the line count of each source, in name order. A source with no lines is absent."""
        files = self._all_files()
        if files is None:
            return {}
        with self._db.cursor() as db:
            rows = db.execute(
                f"SELECT source, count(*) FROM {_FILES} GROUP BY source ORDER BY source",
                {"files": files},
            ).fetchall()
        return dict(rows)

    def fetch(self, source: str, first: int, last: int) -> list[EvidenceLine]:
        """Return lines first to last, both included."""
        if not 1 <= first <= last <= _MAX_NUMBER:
            raise ValueError(f"Line range {first} to {last} is not valid. Use 1 <= first <= last.")
        with self._db.cursor() as db:
            rows = db.execute(
                f"SELECT {_LINE} FROM {_FILES}"
                " WHERE number BETWEEN $first AND $last ORDER BY number",
                {"files": self._files(source), "first": first, "last": last},
            ).fetchall()
        return [_line(row) for row in rows]

    def search(
        self,
        pattern: str,
        *,
        source: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> SearchPage:
        """Find lines that match an RE2 pattern, in source and line order.

        The time range includes start and excludes end. A line has the time of its record. A record
        with no time is outside each range.
        """
        if not 1 <= limit <= _MAX_LIMIT:
            raise ValueError(f"The limit {limit} is not valid. Use 1 to {_MAX_LIMIT}.")
        after, after_number = ("", 0) if cursor is None else _parse_cursor(cursor)
        self._check_pattern(pattern)
        files = self._all_files() if source is None else self._files(source)
        if files is None:
            return SearchPage([], 0, None)

        values = {
            "files": files,
            "pattern": pattern,
            "after": after,
            "after_number": after_number,
            "page": limit + 1,
        }
        where = "regexp_matches(text, $pattern)"
        if start:
            where += " AND time >= $start"
            values["start"] = to_utc(start)
        if end:
            where += " AND time < $end"
            values["end"] = to_utc(end)

        with self._db.cursor() as db:
            # min(row, n) keeps the first n rows, so one scan gives the total and the page.
            total, rows = db.execute(
                f"SELECT count(*), min(row({_LINE}), $page)"
                " FILTER (source > $after OR (source = $after AND number > $after_number))"
                f" FROM {_FILES} WHERE {where}",
                values,
            ).fetchone()

        rows = rows or []
        lines = [_line(row) for row in rows[:limit]]
        more = len(rows) > limit
        return SearchPage(lines, total, f"{lines[-1].number}:{lines[-1].source}" if more else None)

    def _check_pattern(self, pattern: str) -> None:
        with self._db.cursor() as db:
            try:
                db.execute("SELECT regexp_matches('', $pattern)", {"pattern": pattern}).fetchone()
            except duckdb.InvalidInputException as error:
                raise ValueError(f"The pattern {pattern!r} is not valid: {error}") from error

    def _path(self, source: str) -> Path:
        # A hash is a safe file name for any source name, on any file system.
        return self.root / f"{hashlib.sha256(source.encode()).hexdigest()}.parquet"

    def _all_files(self) -> str | None:
        if any(self.root.glob("*.parquet")):
            return f"{escape(str(self.root))}/*.parquet"
        return None

    def _files(self, source: str) -> str:
        path = self._path(source)
        if not path.exists():
            raise UnknownSourceError(f"The store has no source {source!r}.")
        return escape(str(path))

    def _write(self, db: duckdb.DuckDBPyConnection, source: str, content_hash: str) -> None:
        path = self._path(source)
        with TemporaryDirectory(dir=self.root) as folder:
            draft = Path(folder) / path.name
            target = str(draft).replace("'", "''")
            db.execute(
                "COPY (SELECT $source AS source, * FROM lines ORDER BY number)"
                f" TO '{target}' (FORMAT parquet, COMPRESSION zstd,"
                f" ROW_GROUP_SIZE {_ROW_GROUP_LINES}, KV_METADATA {{content_hash: '{content_hash}'}})",
                {"source": source},
            )
            with open(draft, "rb+") as file:
                os.fsync(file.fileno())
            # A link makes the full file visible in one step, and it cannot replace a file.
            with suppress(FileExistsError):
                os.link(draft, path)

    def _summary(self, source: str) -> SourceSummary:
        files = self._files(source)
        with self._db.cursor() as db:
            counts, first, last, components = db.execute(
                "SELECT [count(*), count(*) FILTER (number = record),"
                " count(*) FILTER (time IS NOT NULL OR number > record),"
                " count(*) FILTER (time_uncertain)], min(time), max(time),"
                f" list(DISTINCT component) FILTER (component IS NOT NULL) FROM {_FILES}",
                {"files": files},
            ).fetchone()
            formats = db.execute(
                f"SELECT format, count(*) AS records FROM {_FILES} WHERE number = record"
                " GROUP BY format ORDER BY records DESC, format",
                {"files": files},
            ).fetchall()
            (content_hash,) = db.execute(
                "SELECT decode(value) FROM parquet_kv_metadata($files)"
                " WHERE decode(key) = 'content_hash'",
                {"files": files},
            ).fetchone()
        return SourceSummary(
            source,
            *counts,
            _from_db(first),
            _from_db(last),
            dict(formats),
            tuple(sorted(components or ())),
            self._path(source).stat().st_size,
            content_hash,
        )


def _parse_cursor(cursor: str) -> tuple[str, int]:
    number, separator, source = cursor.partition(":")
    if not separator or not number.isdecimal() or int(number) > _MAX_NUMBER:
        raise ValueError(f"The cursor {cursor!r} is not valid. Use the cursor of the last page.")
    return source, int(number)


def _decode(raw: bytes) -> str:
    # Parquet text must be UTF-8. An invalid byte stays readable as \xNN.
    return raw.removesuffix(b"\r\n").removesuffix(b"\n").decode("utf-8", "backslashreplace")


def _from_db(time: datetime | None) -> datetime | None:
    return time and time.replace(tzinfo=timezone.utc)


def _line(row: tuple) -> EvidenceLine:
    source, number, time, *rest = row
    return EvidenceLine(source, number, _from_db(time), *rest)


def _lines(count: int) -> str:
    return f"{count:,} line{'' if count == 1 else 's'}"
