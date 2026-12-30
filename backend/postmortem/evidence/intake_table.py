from __future__ import annotations

from collections import Counter
from collections.abc import Container, Mapping, Sequence
from datetime import datetime

from .store import SourceSummary

_HEADERS = (
    "lines", "records", "templates", "parse rate", "uncertain", "first time", "last time",
    "formats", "components",
)  # fmt: skip


def intake_table(kind: str, groups: Mapping[str, Sequence[SourceSummary]]) -> str:
    """Return one row for each group of sources, and a total row. The kind names the groups."""
    everything = [summary for group in groups.values() for summary in group]
    rows = [(kind, *_HEADERS)]
    rows += [(name, *_cells(group)) for name, group in (*groups.items(), ("total", everything))]
    return align(rows, range(1, 6))


def align(rows: Sequence[Sequence[str]], right: Container[int]) -> str:
    """Return the rows as text columns. `right` has the columns that align to the right."""
    widths = [max(map(len, column)) for column in zip(*rows)]
    return "\n".join(
        "  ".join(
            f"{cell:>{width}}" if index in right else f"{cell:<{width}}"
            for index, (cell, width) in enumerate(zip(row, widths))
        ).rstrip()
        for row in rows
    )


def format_counts(formats: Mapping[str, int]) -> str:
    return ", ".join(f"{name} {count:,}" for name, count in formats.items()) or "-"


def _cells(group: Sequence[SourceSummary]) -> tuple[str, ...]:
    lines = sum(each.line_count for each in group)
    placed = sum(each.placed_count for each in group)
    formats = Counter()
    for each in group:
        formats.update(each.formats)
    return (
        f"{lines:,}",
        f"{sum(each.record_count for each in group):,}",
        f"{sum(each.template_count for each in group):,}",
        f"{placed / lines if lines else 1:.2%}",
        f"{sum(each.uncertain_count for each in group):,}",
        format_time(min((each.first_time for each in group if each.first_time), default=None)),
        format_time(max((each.last_time for each in group if each.last_time), default=None)),
        format_counts(dict(formats.most_common())),
        ", ".join(sorted({name for each in group for name in each.components})) or "-",
    )


def format_time(time: datetime | None) -> str:
    return f"{time:%Y-%m-%dT%H:%M:%SZ}" if time else "-"
