from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import NamedTuple

# These names each have more than one offset (EST is also Australian), so the time is uncertain.
_ZONE_NAME = r"(?:[ECMP][SD]T|[CEW]ES?T|[BIJK]ST|AE[SD]T)"
# The atomic group (?>...) stops a retry with fewer digits when the zone is not valid.
_LEADING_TIME = re.compile(
    r"(?>(\d{4}-\d\d-\d\d[Tt ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?))"
    rf"(?:([Zz]| ?(?:UTC|GMT))| ?([+-]\d\d:?\d\d)|([+-]\d\d)| {_ZONE_NAME}|[A-Za-z]{{2,5}})?"
    r"(?=:?(?:[\s,;|\[\]]|$)):? ?",
    re.ASCII,
)
# A real offset is from -12:00 to +14:00, in steps of 15 minutes.
_OFFSET = re.compile(r"[+-](?:0\d|1[0-4])(?::?(?:00|15|30|45))?")


class LineTime(NamedTuple):
    """A time in the stored form. It is uncertain if the line does not state its offset."""

    utc: datetime
    uncertain: bool


def to_utc(time: datetime) -> datetime:
    """Return the stored form: UTC, with no zone attached. A time with no zone is read as UTC."""
    return time.astimezone(timezone.utc).replace(tzinfo=None) if time.tzinfo else time


def split_time(text: str) -> tuple[LineTime | None, str]:
    """Return the time that starts the text, and the text after it."""
    match = _LEADING_TIME.match(text)
    if match is None:
        return None, text
    clock, utc, offset, short_offset = match.groups()
    time = line_time(clock, offset or short_offset or (utc and "+00:00"))
    return time, text[match.end() :] if time else text


def line_time(clock: str, offset: str | None) -> LineTime | None:
    """Read an ISO date and time. A value that is not valid gives None."""
    if offset and offset[0] == "-" and clock.count(":") == 1:
        # This can be a range of times, such as 14:00-15:30.
        offset = None
    if offset and not _OFFSET.fullmatch(offset):
        return None
    try:
        return LineTime(to_utc(datetime.fromisoformat(clock + (offset or ""))), not offset)
    except (ValueError, OverflowError):
        return None
