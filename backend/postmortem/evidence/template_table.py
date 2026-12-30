from __future__ import annotations

from .intake_table import format_time
from .store import TemplatePage

_HEADERS = ("id", "lines", "first time", "last time", "component", "pattern")
_PATTERN_CHARS = 160


def template_table(page: TemplatePage) -> str:
    """Return one row for each Log Template of the page, and the number of templates."""
    rows = [_HEADERS]
    for each in page.templates:
        # A log line can hold characters that control a terminal.
        pattern = "".join(c if c.isprintable() else "\ufffd" for c in each.pattern)
        times = format_time(each.first_time), format_time(each.last_time)
        rows.append(
            (each.id, f"{each.count:,}", *times, each.component, pattern[:_PATTERN_CHARS])
        )
    widths = [max(map(len, column)) for column in zip(*rows)]
    table = [
        "  ".join(
            f"{cell:>{width}}" if index == 1 else f"{cell:<{width}}"
            for index, (cell, width) in enumerate(zip(row, widths))
        ).rstrip()
        for row in rows
    ]
    return "\n".join([*table, f"The first {len(rows) - 1} of {page.total:,} Log Templates."])
