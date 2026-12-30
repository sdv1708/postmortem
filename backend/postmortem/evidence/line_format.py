"""The log formats that intake detects, with the time, the level, and the component of a line."""

from __future__ import annotations

import re
from datetime import timedelta
from typing import NamedTuple

from .line_time import LineTime, line_time, split_time

TEXT = "text"
DOTNET = "dotnet"
JAVA_LOGGING = "java-logging"
RABBITMQ = "rabbitmq"

# Level names of all formats: words, the MongoDB letters, and the Redis marks.
_LEVELS = {
    name: level
    for level, names in {
        "TRACE": "TRACE TRCE FINEST",
        "DEBUG": "DEBUG DBUG FINER FINE D .",
        "INFO": "INFO NOTICE CONFIG I - *",
        "WARN": "WARN WARNING W #",
        "ERROR": "ERROR ERR SEVERE FAIL E",
        "FATAL": "FATAL CRITICAL CRIT PANIC F",
    }.items()
    for name in names.split()
}
LEVEL_WORDS = "|".join(name for name in _LEVELS if len(name) > 1)
_NAME = r"[\w.-]{1,100}"
_MONTHS = {
    name: f"{number:02}"
    for number, name in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)
}

# Each pattern starts after the leading ISO time of the line.
_FORMATS = tuple(
    (name, re.compile(pattern, re.ASCII))
    for name, pattern in {
        "spring": rf"\s*(?P<level>[A-Z]+) (?:\[(?P<component>{_NAME})?,[^\]]*\] )?\d+ --- \[",
        "logfmt": r"[\w.]+=(?:\"(?:[^\"\\]|\\.)*\"|[^\s\"]*) +[\w.]+=",
        "mongodb-json": r'\{"t":\{"\$date":"(?P<iso>[^"]+)"\},\s*"s":"(?P<level>[A-Z])',
        "mongodb-text": r"(?P<level>[DIWEF])\d? [A-Z]+ +\[",
        "redis": r"\d+:[A-Z] (?P<day>\d\d?) (?P<month>[A-Z][a-z]{2}) (?P<year>\d{4})"
        r" (?P<clock>[\d:.]+) (?P<level>[.*#-]) ",
        JAVA_LOGGING: r"(?P<month>[A-Z][a-z]{2}) (?P<day>\d\d?), (?P<year>\d{4})"
        r" (?P<clock>(?:1[0-2]|[1-9]):\d\d:\d\d) (?P<half>[AP])M \S+ \S+$",
        "opentelemetry": r"\[otel\.javaagent (?P<year>\d{4})-(?P<month>\d\d)-(?P<day>\d\d)"
        r" (?P<clock>[\d:]{8}):(?P<fraction>\d{3}) (?P<offset>[+-]\d{4})\] \[[^\]]*\]"
        r" (?P<level>[A-Z]+) ",
        RABBITMQ: r"=(?P<level>[A-Z]+) REPORT==== (?P<day>\d\d?)-(?P<month>[A-Z][a-z]{2})"
        r"-(?P<year>\d{4})::(?P<clock>[\d:]+)",
        "access-log": r"\S+ \S+ \S+ \[(?P<day>\d\d)/(?P<month>[A-Z][a-z]{2})/(?P<year>\d{4})"
        r":(?P<clock>[\d:]{8}) (?P<offset>[+-]\d{4})\] \"",
        "express": r"[A-Z]+ /\S* \d{3} (?:[\d.]+|-) ms - ",
        DOTNET: r"(?P<level>trce|dbug|info|warn|fail|crit): \S+\[\d+\]$",
        # A bracketed name with a digit or a capital is a thread, a request id, or a method.
        "level": rf"\s*\[?(?P<level>{LEVEL_WORDS})\]?(?::|\s|$)"
        rf"(?:\s*\[(?!main\])(?P<component>[a-z][a-z._-]{{0,99}})\])?",
    }.items()
)
_LOGFMT_FIELD = re.compile(r'([\w.]+)=(?:"((?:[^"\\]|\\.)*)"|([^\s"]*))', re.ASCII)
_COMPONENT = re.compile(_NAME, re.ASCII)
# A clock with no zone is 14 hours or less from UTC.
_ZONE_LIMIT = timedelta(hours=14)


class ParsedLine(NamedTuple):
    time: LineTime | None
    # The text after the leading time.
    body: str
    format: str
    level: str | None
    component: str | None


def parse_line(text: str) -> ParsedLine:
    """Read one line. A collector can put its own time before the line of the service."""
    time, body = split_time(text)
    rest = body
    if time:
        own, rest = split_time(body)
        time = _best(time, own)
    for name, pattern in _FORMATS:
        if match := pattern.match(rest):
            break
    else:
        return ParsedLine(time, body, TEXT, None, None)

    parts = _logfmt_parts(rest) if name == "logfmt" else match.groupdict()
    if time is None or time.uncertain:
        time = _best(time, _format_time(parts))
    level, component = parts.get("level"), parts.get("component")
    # Spring Cloud logs under this name before it reads the name of the service.
    component = None if component == "bootstrap" else component
    return ParsedLine(time, body, name, level and _LEVELS.get(level.upper()), component)


def _best(first: LineTime | None, second: LineTime | None) -> LineTime | None:
    """Prefer a certain time. A certain time far from the first one is a part of the message."""
    if first is None or second is None:
        return first or second
    replaces = first.uncertain and not second.uncertain
    return second if replaces and abs(second.utc - first.utc) <= _ZONE_LIMIT else first


def _logfmt_parts(text: str) -> dict[str, str | None]:
    fields = {name: quoted or bare for name, quoted, bare in _LOGFMT_FIELD.findall(text)}
    component = fields.get("component") or fields.get("service") or ""
    times = (fields.get("ts"), fields.get("time"))
    return {
        "iso": next((time for time in times if time and split_time(time)[0]), None),
        "level": fields.get("level") or fields.get("lvl"),
        "component": component if _COMPONENT.fullmatch(component) else None,
    }


def _format_time(parts: dict[str, str | None]) -> LineTime | None:
    if parts.get("iso"):
        return split_time(parts["iso"])[0]
    if not parts.get("clock"):
        return None
    clock = parts["clock"]
    if half := parts.get("half"):
        hour, _, rest = clock.partition(":")
        clock = f"{int(hour) % 12 + 12 * (half == 'P'):02}:{rest}"
    month = _MONTHS.get(parts["month"], parts["month"])
    date = f"{parts['year']}-{month}-{int(parts['day']):02}"
    fraction = f".{parts['fraction']}" if parts.get("fraction") else ""
    return line_time(f"{date}T{clock}{fraction}", parts.get("offset"))
