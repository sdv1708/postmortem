"""Evidence lines of one Incident, in immutable Parquet files that DuckDB queries (ADR 0047)."""

from __future__ import annotations

import codecs
import hashlib
import os
import re
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from glob import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

import duckdb

from .line_format import JAVA_LOGGING
from .line_records import RecordLine, RecordReader
from .line_templates import add_templates
from .line_time import to_utc

_INGEST_BATCH_BYTES = 4 * 1024 * 1024
# Small row groups keep a line fetch fast: DuckDB decodes a whole group to read one line.
_ROW_GROUP_LINES = 20_000
_MAX_NUMBER = 2**63 - 1
_MAX_LIMIT = 10_000
# A change of the columns needs a new number. The store then ignores the older files.
_SUFFIX = ".v3.parquet"
# By default, DuckDB reads a folder name such as source=x as a column that replaces ours.
_FILES = "read_parquet($files, hive_partitioning = false)"
# The columns of an EvidenceLine. A search sorts by the first two.
_LINE = "source, number, time, text, record, time_uncertain, level, component"
# A log with more component names than this has request ids or threads, not services.
_MAX_COMPONENTS = 50
# The name of a log file, without its extension, is a component too.
_LOG_NAME = r"regexp_replace(source, '(.)\.[^.]*$', '\1')"
_SAMPLE_LINES = 3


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
    template_count: int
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
            found.append(f"{_lines(count)} with no known time zone. The time is read as UTC.")
        if count := self.line_count - self.placed_count:
            verb = "has" if count == 1 else "have"
            found.append(f"{_lines(count)} {verb} no time and no record to belong to.")
        return found


@dataclass(frozen=True)
class SearchPage:
    """One page of matches. The total counts the matches on all pages."""

    lines: list[EvidenceLine]
    total: int
    next_cursor: str | None


@dataclass(frozen=True)
class LogTemplate:
    """The pattern of a group of lines. The count and the times are those of the queried lines."""

    id: str
    pattern: str
    source: str
    component: str
    level: str | None
    count: int
    first_time: datetime | None
    last_time: datetime | None
    time_uncertain: bool
    # The numbers of the first lines.
    sample_lines: tuple[int, ...]


class TemplateOrder(StrEnum):
    COUNT = "count"
    RARITY = "rarity"
    # The template that appeared last is the first one.
    FIRST_TIME = "first_time"


_SORT = {
    TemplateOrder.COUNT: "lines DESC, first",
    TemplateOrder.RARITY: "lines, first",
    TemplateOrder.FIRST_TIME: "first DESC",
}


@dataclass(frozen=True)
class TemplatePage:
    """One page of Log Templates. The total counts the templates on all pages."""

    templates: list[LogTemplate]
    total: int
    next_cursor: str | None


class SourceConflictError(ValueError):
    """The store already holds other content for this source name."""


class UnknownSourceError(LookupError):
    """The store has no source with this name."""


class UnknownTemplateError(ValueError):
    """The store has no Log Template with this id."""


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
                columns = zip(*reader.read(texts))
                db.execute(
                    "INSERT INTO lines SELECT unnest(range($first, $end)),"
                    " unnest($record::BIGINT[]), unnest($time::TIMESTAMP[]),"
                    " unnest($time_uncertain::BOOLEAN[]), unnest($format::VARCHAR[]),"
                    " unnest($level::VARCHAR[]), unnest($component::VARCHAR[]),"
                    " unnest($text::VARCHAR[])",
                    {
                        "first": first,
                        "end": first + len(batch),
                        "text": texts,
                        **dict(zip(RecordLine._fields, map(list, columns))),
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
            db.execute(
                "UPDATE lines SET component = NULL"
                f" WHERE (SELECT count(DISTINCT component) FROM lines) > {_MAX_COMPONENTS}"
            )
            if not self._path(source).exists():
                add_templates(db, source)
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
        template: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> SearchPage:
        """Find lines that match an RE2 pattern, in source and line order.

        The time range includes start and excludes end. A line has the time of its record. A record
        with no time is outside each range.
        """
        _check_limit(limit)
        after, after_number = ("", 0) if cursor is None else _parse_cursor(cursor)
        self._check_pattern(pattern)
        if template is not None:
            self._check_template(template)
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
        where = "regexp_matches(text, $pattern)" + _in_window(values, start, end)
        if template is not None:
            where += " AND template = $template"
            values["template"] = template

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

    def templates(
        self,
        *,
        order: TemplateOrder | str = TemplateOrder.COUNT,
        component: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> TemplatePage:
        """List the Log Templates of the lines in a time range, which includes start, not end.

        The component is one that a line names, or the name of a log file with no extension.
        """
        _check_limit(limit)
        # The files do not change, so a row number is a safe cursor.
        if cursor is not None and not re.fullmatch(r"[1-9][0-9]{0,9}", cursor):
            raise _bad_cursor(cursor)
        offset = int(cursor or 0)
        files = self._all_files()
        if files is None:
            return TemplatePage([], 0, None)

        values = {"files": files, "limit": limit, "offset": offset}
        where = "true" + _in_window(values, start, end)
        if component is not None:
            where += f" AND (component = $component OR {_LOG_NAME} = $component)"
            values["component"] = component
        with self._db.cursor() as db:
            rows = db.execute(
                "SELECT count(*) OVER (), template, any_value(pattern), any_value(source) AS log,"
                f" any_value(coalesce(component, {_LOG_NAME})), any_value(level),"
                " count(*) AS lines, min(time) AS first, max(time), bool_or(time_uncertain),"
                f" min(number, {_SAMPLE_LINES}) FROM {_FILES} WHERE {where} GROUP BY template"
                f" ORDER BY {_SORT[TemplateOrder(order)]} NULLS LAST, log, min(number)"
                " LIMIT $limit OFFSET $offset",
                values,
            ).fetchall()
        if offset and not rows:
            raise _bad_cursor(cursor)
        total = rows[0][0] if rows else 0
        following = offset + len(rows)
        return TemplatePage(
            [_template(row) for row in rows], total, str(following) if following < total else None
        )

    def _check_template(self, template: str) -> None:
        files = self._all_files()
        found = None
        if files:
            with self._db.cursor() as db:
                found = db.execute(
                    f"SELECT 1 FROM {_FILES} WHERE template = $template LIMIT 1",
                    {"files": files, "template": template},
                ).fetchone()
        if found is None:
            raise UnknownTemplateError(f"The evidence has no Log Template {template!r}.")

    def _check_pattern(self, pattern: str) -> None:
        with self._db.cursor() as db:
            try:
                db.execute("SELECT regexp_matches('', $pattern)", {"pattern": pattern}).fetchone()
            except duckdb.InvalidInputException as error:
                raise ValueError(f"The pattern {pattern!r} is not valid: {error}") from error

    def _path(self, source: str) -> Path:
        # A hash is a safe file name for any source name, on any file system.
        return self.root / f"{hashlib.sha256(source.encode()).hexdigest()}{_SUFFIX}"

    def _all_files(self) -> str | None:
        if any(self.root.glob(f"*{_SUFFIX}")):
            return f"{escape(str(self.root))}/*{_SUFFIX}"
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
                "COPY (SELECT $source AS source, lines.*, templates.template, templates.pattern"
                " FROM lines JOIN masked USING (number) JOIN templates"
                " ON templates.text = masked.text"
                " AND templates.component IS NOT DISTINCT FROM masked.component"
                " AND templates.level IS NOT DISTINCT FROM masked.level ORDER BY number)"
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
            counts, first, last, components, templates = db.execute(
                "SELECT [count(*), count(*) FILTER (number = record),"
                " count(*) FILTER (time IS NOT NULL OR number > record),"
                " count(*) FILTER (time_uncertain)], min(time), max(time),"
                " list(DISTINCT component) FILTER (component IS NOT NULL),"
                f" count(DISTINCT template) FROM {_FILES}",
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
            templates,
            self._path(source).stat().st_size,
            content_hash,
        )


def _in_window(values: dict[str, object], start: datetime | None, end: datetime | None) -> str:
    """Return the conditions of a time range, and add their values."""
    conditions = ""
    if start:
        conditions += " AND time >= $start"
        values["start"] = to_utc(start)
    if end:
        conditions += " AND time < $end"
        values["end"] = to_utc(end)
    return conditions


def _check_limit(limit: int) -> None:
    if not 1 <= limit <= _MAX_LIMIT:
        raise ValueError(f"The limit {limit} is not valid. Use 1 to {_MAX_LIMIT}.")


def _bad_cursor(cursor: str) -> ValueError:
    return ValueError(f"The cursor {cursor!r} is not valid. Use the cursor of the last page.")


def _parse_cursor(cursor: str) -> tuple[str, int]:
    number, separator, source = cursor.partition(":")
    if not separator or not number.isdecimal() or int(number) > _MAX_NUMBER:
        raise _bad_cursor(cursor)
    return source, int(number)


def _decode(raw: bytes) -> str:
    # Parquet text must be UTF-8. An invalid byte stays readable as \xNN.
    return raw.removesuffix(b"\r\n").removesuffix(b"\n").decode("utf-8", "backslashreplace")


def _from_db(time: datetime | None) -> datetime | None:
    return time and time.replace(tzinfo=timezone.utc)


def _line(row: tuple) -> EvidenceLine:
    source, number, time, *rest = row
    return EvidenceLine(source, number, _from_db(time), *rest)


def _template(row: tuple) -> LogTemplate:
    _, template, pattern, source, component, level, count, first, last, uncertain, samples = row
    times = _from_db(first), _from_db(last)
    return LogTemplate(
        template, pattern, source, component, level, count, *times, uncertain, tuple(samples)
    )


def _lines(count: int) -> str:
    return f"{count:,} line{'' if count == 1 else 's'}"
