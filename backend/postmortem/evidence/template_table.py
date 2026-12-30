from __future__ import annotations

from .intake_table import align, format_time
from .store import LogTemplate, TemplatePage

TEMPLATE_HEADERS = (
    "id", "lines", "first time", "last time", "component", "level", "sample lines", "pattern",
)  # fmt: skip
_PATTERN_CHARS = 160


def template_table(page: TemplatePage) -> str:
    """Return one row for each Log Template of the page, and the number of templates."""
    rows = [TEMPLATE_HEADERS]
    for each in page.templates:
        # A log line can hold characters that control a terminal.
        pattern = "".join(c if c.isprintable() else "\ufffd" for c in each.pattern)
        rows.append((*template_cells(each), pattern[:_PATTERN_CHARS]))
    table = align(rows, {1})
    return f"{table}\nThe first {len(rows) - 1} of {page.total:,} Log Templates."


def template_cells(template: LogTemplate) -> tuple[str, ...]:
    """Return each cell of a row but not the pattern, because log text needs an escape."""
    return (
        template.id,
        f"{template.count:,}",
        format_time(template.first_time),
        format_time(template.last_time),
        template.component,
        template.level or "-",
        f"{template.source}:{','.join(map(str, template.sample_lines))}",
    )
