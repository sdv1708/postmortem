from __future__ import annotations

import re
from datetime import datetime, timezone

# The atomic group (?>...) stops a retry with fewer digits when the zone is not valid.
_LEADING_TIME = re.compile(
    r"(?>(\d{4}-\d\d-\d\d[Tt ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?))"
    r"(?:[Zz]| ?([+-]\d\d:?\d\d)|([+-]\d\d))?"
    r"(?=:?(?:[\s,;|\[\]]|$))",
    re.ASCII,
)


def to_utc(time: datetime) -> datetime:
    """Return the stored form: UTC, with no zone attached. A time with no zone is read as UTC."""
    return time.astimezone(timezone.utc).replace(tzinfo=None) if time.tzinfo else time


def leading_time(text: str) -> datetime | None:
    """Return the time that starts the line, in the stored form."""
    match = _LEADING_TIME.match(text)
    if match is None:
        return None
    clock, offset, short_offset = match.groups()
    if offset and offset[-2:] > "59":
        return None
    try:
        return to_utc(datetime.fromisoformat(clock + (offset or short_offset or "")))
    except (ValueError, OverflowError):
        return None
