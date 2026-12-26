from __future__ import annotations

import re
from datetime import datetime, timezone

# The atomic group (?>...) stops a retry with fewer digits when the zone is not valid.
_LEADING_TIME = re.compile(
    r"(?>(\d{4}-\d\d-\d\d[Tt ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?))"
    r"(?:[Zz]| ?([+-]\d\d:?\d\d)|([+-]\d\d))?"
    r"(?=:?(?:[\s,;|\]]|$))",
    re.ASCII,
)


def leading_time(text: str) -> datetime | None:
    """Return the UTC time that starts the line. A time with no zone is read as UTC."""
    match = _LEADING_TIME.match(text)
    if match is None:
        return None
    clock, offset, short_offset = match.groups()
    try:
        parsed = datetime.fromisoformat(clock + (offset or short_offset or "+00:00"))
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None
