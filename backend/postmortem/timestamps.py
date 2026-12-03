from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class ParsedTimestamp:
    """A timestamp extracted from a line of evidence."""

    original_text: str
    normalized: datetime | None
    inferred: bool


# Leading ISO-like date+time token, optionally with seconds, fractional seconds,
# and any immediately attached zone/offset suffix (including malformed ones so
# they are never silently dropped onto a naive UTC fallback).
# Group 1: YYYY-MM-DD[ Tt]HH:MM
# Group 2: optional SS (seconds)
# Group 3: trailing attached non-delimiter suffix (zone, offset, or malformed tail)
_ISO_TOKEN_PATTERN = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[ Tt]\d{2}:\d{2})(?::(\d{2})(?:\.\d+)?)?([^\s,;|\]]*)"
)

# Optional space-separated numeric offset after a naive date+time (e.g.
# "2026-05-09 14:28 +02:00" or "2026-05-09 14:28:31 -0500"). Restricted to
# offset-like shapes so prose like "- deploy" or "-5 retries" is untouched.
_SPACED_OFFSET_PATTERN = re.compile(
    r"^([ \t]+)([+-](?:\d{4}|\d{1,2}:\d{1,2})[^\s,;|\]]*)(?=[\s,;|\]]|$)"
)

# Strict numeric timezone offset: ±HH:MM or ±HHMM.
_NUMERIC_OFFSET_PATTERN = re.compile(r"^([+-])(\d{2}):?(\d{2})$")

# Time-only, no date: real clock time but missing the day, so it is anchored only
# relative to other evidence. Inferred/uncertain. The full match (incl. any
# surrounding brackets) is the original text so it can be stripped verbatim from the
# cited line; group(1) is the bare clock time.
_TIME_ONLY_PATTERN = re.compile(r"^\[?\d{2}:\d{2}(?::\d{2})?\]?(?=\s|$)")

# Relative/vague human phrasing: explicitly uncertain.
_RELATIVE_PATTERN = re.compile(
    r"\b(?:~|about |around |roughly )?\d+\s*(?:s|sec|secs|seconds|m|min|mins|minutes|h|hr|hrs|hours)\s+(?:later|after|before|ago)\b",
    re.IGNORECASE,
)


def _parse_zone(zone: str) -> timezone | None:
    """Parse an explicit timezone designator (empty, Z/z, or ±HH:MM / ±HHMM).

    Returns None when the zone string is malformed or out of range.
    """
    if not zone or zone in ("Z", "z"):
        return timezone.utc
    match = _NUMERIC_OFFSET_PATTERN.fullmatch(zone)
    if not match:
        return None
    hours = int(match.group(2))
    minutes = int(match.group(3))
    if hours > 23 or minutes > 59:
        return None
    sign = 1 if match.group(1) == "+" else -1
    return timezone(timedelta(hours=sign * hours, minutes=sign * minutes))


def parse_timestamp(line: str) -> ParsedTimestamp | None:
    """Best-effort deterministic timestamp parse for a single evidence line.

    Returns None when the line carries no recognizable time anchor.
    """
    stripped = line.strip()
    if not stripped:
        return None

    iso = _ISO_TOKEN_PATTERN.match(stripped)
    if iso:
        raw_token = iso.group(0)
        date_hm = iso.group(1)
        seconds = iso.group(2)
        suffix = iso.group(3)

        if not suffix:
            rest = stripped[len(raw_token):]
            spaced = _SPACED_OFFSET_PATTERN.match(rest)
            if spaced:
                suffix = spaced.group(2)
                raw_token = raw_token + spaced.group(0)

        # Allow a single trailing ":" log delimiter after a valid timestamp/zone
        # (e.g. "2026-05-09T14:28+02:00: msg"), without stripping colons that
        # belong to a truncated offset like "+02:".
        if suffix.endswith(":") and _parse_zone(suffix[:-1]) is not None:
            suffix = suffix[:-1]
            raw_token = raw_token[:-1]

        base = date_hm.replace("T", " ").replace("t", " ")
        if seconds is not None:
            base = f"{base}:{seconds}"
            fmt = "%Y-%m-%d %H:%M:%S"
        else:
            fmt = "%Y-%m-%d %H:%M"

        try:
            dt = datetime.strptime(base, fmt)
        except ValueError:
            return None

        tz = _parse_zone(suffix)
        if tz is None:
            return ParsedTimestamp(
                original_text=raw_token,
                normalized=None,
                inferred=True,
            )

        return ParsedTimestamp(
            original_text=raw_token,
            normalized=dt.replace(tzinfo=tz).astimezone(timezone.utc),
            inferred=False,
        )

    time_only = _TIME_ONLY_PATTERN.match(stripped)
    if time_only:
        return ParsedTimestamp(
            original_text=time_only.group(0),
            normalized=None,
            inferred=True,
        )

    relative = _RELATIVE_PATTERN.search(stripped)
    if relative:
        return ParsedTimestamp(
            original_text=relative.group(0),
            normalized=None,
            inferred=True,
        )

    return None
