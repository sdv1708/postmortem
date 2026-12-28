from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import NamedTuple

from .line_format import JAVA_LOGGING, RABBITMQ, TEXT, ParsedLine, parse_line

# A collector gives each row of one message its own time. In RE3 the rows are less than 10 ms apart.
_SAME_WRITE = timedelta(milliseconds=10)
# These formats write the message on the line after the header. The value is its format.
_MESSAGE_FORMAT = {JAVA_LOGGING: "level", RABBITMQ: TEXT}

_FRAME = re.compile(
    r"\s+at \S|\s*Caused by: |\s*Suppressed: |\s*\.\.\. \d+ |\s+--->? |[)\]}]+[;,]?\s*$"
)
_EXCEPTION = re.compile(r"(?:[\w$]+\.)+[\w$]*(?:Exception|Error|Throwable)(?::|\s*$)")
_TRACEBACK = "Traceback (most recent call last):"
_TRACEBACK_END = re.compile(r"[\w.]+(?::|\s*$)")


class RecordLine(NamedTuple):
    """The stored attributes of a line. A continuation line has those of its record."""

    record: int
    time: datetime | None
    time_uncertain: bool
    format: str
    level: str | None
    component: str | None


class RecordReader:
    """Groups the lines of one source into records. It keeps its state from batch to batch."""

    def __init__(self) -> None:
        self._number = 0
        self._current: RecordLine | None = None
        self._last_time: datetime | None = None
        self._in_traceback = False

    def read(self, texts: Iterable[str]) -> list[RecordLine]:
        return [self._read(parse_line(text)) for text in texts]

    def _read(self, line: ParsedLine) -> RecordLine:
        self._number += 1
        current = self._current
        if current is None or not self._continues(current, line):
            time, uncertain = line.time or (None, False)
            current = RecordLine(
                self._number, time, uncertain, line.format, line.level, line.component
            )
        elif current.level is None and current.format == JAVA_LOGGING:
            current = current._replace(level=line.level)
        if line.body.startswith(_TRACEBACK):
            self._in_traceback = True
        elif self._in_traceback and not line.body.startswith((" ", "\t")):
            self._in_traceback = False
        self._current = current
        self._last_time = line.time.utc if line.time else self._last_time
        return current

    def _continues(self, current: RecordLine, line: ParsedLine) -> bool:
        if line.time is None and current.time is not None:
            return True
        after_header = self._number == current.record + 1
        if after_header and line.format == _MESSAGE_FORMAT.get(current.format):
            return self._same_write(line)
        if line.format != TEXT:
            return False
        if self._in_traceback and (
            line.body.startswith((" ", "\t")) or _TRACEBACK_END.match(line.body)
        ):
            return True
        if _FRAME.match(line.body):
            return True
        if line.body.startswith(_TRACEBACK) or _EXCEPTION.match(line.body):
            # A line with no level is not from a logger, so the exception is not a part of it.
            return current.level is not None and self._same_write(line)
        return False

    def _same_write(self, line: ParsedLine) -> bool:
        if line.time is None or self._last_time is None:
            return True
        return abs(line.time.utc - self._last_time) <= _SAME_WRITE
