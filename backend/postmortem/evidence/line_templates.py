"""Log Templates: the pattern that a group of log lines shares.

Intake masks the parts of a line that look variable, such as numbers and ids, and keeps one copy of
each masked line. Then it compares the copies with the same punctuation, word by word: a word with
many different values is variable too, and a word with few values is a part of the message.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from collections.abc import Sequence

import duckdb

MASK = "<*>"
# The text after these words does not change the template of a line. The limit in characters only
# bounds the work.
_FIRST_WORDS = r"^(?:\W*?(?:<\*>|\w+)){0,100}(?:[^\w<]|<[^\w*]|<$)*"
_MAX_CHARS = 10_000
# A word with more different values than this is variable.
_MAX_VALUES = 8
# Without a limit, 10 words with 2 values each would give 1,024 templates.
_MAX_SPLITS = 3
_FRAME = "(stack frame)"

# RE2 patterns, which DuckDB runs on all lines in parallel.
_TIME = (
    r"^(?:[\[(]?\d{4}[-/]\d\d[-/]\d\d[T ]\d\d:\d\d[\d:.,]*"
    r"(?: ?(?:Z|UTC|GMT|[+-]\d\d:?\d\d))?[\])]?(?:\s+|$))+"
)
_FRAME_LINE = r"^\s*(?:at \S|\.\.\. \d+ |--->? |--- End of |[)\]}]+[;,]?\s*$)"
# An HTTP status separates a failure from a success, so marks protect it from the mask.
_STATUS = (
    r'((?i:status|code)\W{1,6}|\bHTTP(?:/[\d.]+"?)? |\b(?:GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS) /\S* )'
    r"([1-5]\d\d)\b"
)
_VARIABLE = (
    r"(^|[^\w‹])(?:--- \[[^\]]*\]|(?:"  # the thread name of Spring
    + "|".join(
        (
            r"eyJ[\w-]*(?:\.[\w-]*)+",  # a JSON web token
            r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
            r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",
            r"[0-9a-f]{8,}",
            r"[+-]?\d[\w-]*(?:[.:,]\d[\w-]*)*",
            r"[A-Z_]*\d[A-Z0-9_]*",
            r"[A-Za-z_]+\d+(?:[.:]\d[\w-]*)*",
            r"[a-z]+\d+[a-z]+\d\w*",
        )
    )
    + r")\b)"
)
# A list of values can have any length.
_MASK_LIST = r"""<\*>(?:[\s'"\\,;:+/|-]*<\*>)+"""
_WORD = re.compile(r"<\*>|[^\W_]+(?:[_.$-][^\W_]+)*")


def add_templates(db: duckdb.DuckDBPyConnection, source: str) -> None:
    """Make the tables `masked` (one row for each line) and `templates` from the table `lines`."""
    db.execute(
        "CREATE TEMP TABLE masked AS SELECT number, component, level,"
        " CASE WHEN number > record AND regexp_matches(body, $frame_line) THEN $frame"
        " ELSE trim(regexp_extract(regexp_replace(regexp_replace(regexp_replace(regexp_replace("
        " body, $status, '\\1‹\\2›', 'g'), $variable, '\\1<*>', 'g'), $list, '<*>', 'g'),"
        " '‹(\\d+)›', '\\1', 'g'), $first_words)) END AS text"
        " FROM (SELECT *, regexp_replace(left(text, $chars), $time, '') AS body FROM lines)",
        {
            "frame_line": _FRAME_LINE,
            "frame": _FRAME,
            "status": _STATUS,
            "variable": _VARIABLE,
            "list": _MASK_LIST,
            "first_words": _FIRST_WORDS,
            "chars": _MAX_CHARS,
            "time": _TIME,
        },
    )
    rows = db.execute("SELECT DISTINCT component, level, text FROM masked ORDER BY ALL").fetchall()
    # Only lines with the same component, level, and punctuation can share a template.
    groups = defaultdict(list)
    for component, level, text in rows:
        groups[component, level, _WORD.sub("\0", text)].append(text)
    members = []
    for (component, level, _), texts in groups.items():
        for group, pattern in _cluster(texts):
            template = _template_id(source, component, level, pattern)
            members += [(component, level, text, template, pattern) for text in group]
    component, level, text, template, pattern = zip(*members) if members else ((),) * 5
    db.execute(
        "CREATE TEMP TABLE templates AS SELECT unnest($component::VARCHAR[]) AS component,"
        " unnest($level::VARCHAR[]) AS level, unnest($text::VARCHAR[]) AS text,"
        " unnest($template::VARCHAR[]) AS template, unnest($pattern::VARCHAR[]) AS pattern",
        {
            "component": list(component),
            "level": list(level),
            "text": list(text),
            "template": list(template),
            "pattern": list(pattern),
        },
    )


def _cluster(texts: Sequence[str]) -> list[tuple[list[str], str]]:
    """Split texts with the same punctuation into groups, and return each with its pattern."""
    found = []
    waiting = [([(tuple(_WORD.findall(text)), text) for text in texts], 0)]
    while waiting:
        group, splits = waiting.pop()
        if len(group) == 1:
            found.append(([group[0][1]], group[0][1]))
            continue
        values = [set(column) for column in zip(*(words for words, _ in group))]
        varying = [place for place, each in enumerate(values) if len(each) > 1]
        fixed = sum(len(each) == 1 and MASK not in each for each in values)
        fewest = min(varying, key=lambda place: len(values[place]))
        is_one_message = fixed >= len(varying)
        if is_one_message and (len(values[fewest]) > _MAX_VALUES or splits == _MAX_SPLITS):
            words = iter(
                MASK if len(each) > 1 else word for each, word in zip(values, group[0][0])
            )
            pattern = _WORD.sub(lambda _: next(words), group[0][1])
            found.append(([text for _, text in group], pattern))
            continue
        parts = defaultdict(list)
        for row in group:
            parts[row[0][fewest]].append(row)
        waiting += [(part, splits + is_one_message) for part in parts.values()]
    return found


def _template_id(source: str, component: str | None, level: str | None, pattern: str) -> str:
    """The same evidence gives the same id in each store."""
    key = "\0".join((source, component or "", level or "", pattern))
    return f"T{hashlib.sha256(key.encode()).hexdigest()[:10]}"
