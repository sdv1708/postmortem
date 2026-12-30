"""Log Templates. Intake masks the parts of a line that look variable, such as numbers and ids.

Then it compares the masked lines word by word, and masks each word that has many values.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from typing import NamedTuple

import duckdb

from .line_format import LEVEL_WORDS

MASK = "<*>"
_FRAME = "(stack frame)"
# The text after these words does not change the template of a line. The limit in characters only
# bounds the work.
_FIRST_WORDS = r"^(?:\W*?(?:<\*>|\w+)){0,100}(?:[^\w<]|<[^\w*]|<$)*"
_MAX_CHARS = 10_000
# A word with this number of values or fewer is a part of the message.
_FEW_VALUES = 8
# A word with more values than this is variable, although each value comes back.
_MANY_VALUES = 100
# Without a limit, 10 words with 2 values each would give 1,024 templates.
_MAX_SPLITS = 3
# Texts that still differ after so many splits stay apart. The limit bounds the time.
_MAX_FORCED_SPLITS = 10
# With fewer lines for each combination of words, the last words become variable.
_MIN_LINES = 10

# RE2 patterns, which DuckDB runs on all lines in parallel.
_COLOR = r"(?:\x1b|#033|\\u001b|\\x1b)\[[0-9;]*[A-Za-z]"
_TIME = (
    r"^(?:[\[(]?\d{4}[-/]\d\d[-/]\d\d[T ]\d\d:\d\d[\d:.,]*"
    r"(?: ?(?:Z|UTC|GMT|[+-]\d\d:?\d\d))?[\])]?(?:\s+|$))+"
)
# klog writes the level as a letter before the date.
_KLOG = r"^([IWEF])\d{4}(\s+\d\d:)"
_FRAME_LINE = (
    r"^\s*(?:at (?:[^\d\s]\S*[.(/:<]|\D*\()|\.\.\. \d+ (?:more|common)|--- End of |[)\]}]+[;,]?\s*$)"
)
# A status separates a failure from a success, so marks protect it from the mask. A number that is
# a duration or a row count must not match, or each of its values gives a template.
_STATUS = (
    r"((?i:status(?:[ _-]?code)?|code|errno|\brc)\W{1,6})(\d{1,3})\b"
    r"|((?:\bHTTP(?:/[\d.]+\"?)?|\b(?:GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS) (?:https?:/)?/\S*"
    r"|(?i:returned|replied|responded|responded with|completed|exception:|error:)|->) )"
    r"([1-5]\d\d)($|[^\w\s.]|\s+(?:[^\sa-z]|in |for |from |after |with ))"
    # Gin writes the status and then the duration.
    r"|(\| *)([1-5]\d\d)( *\| *[\d.]+\S*s )"
)
_PROTECTED = r"\1\3\6‹\2\4\7›\5\8"
_VARIABLE = (
    r"(^|[^\w‹])(?:--- \[[^\]]*\]|(?:"  # the thread name of Spring
    + "|".join(
        (
            r"eyJ[\w-]*(?:\.[\w-]*)+",  # a JSON web token
            r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
            r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",
            r"[0-9a-f]{8,}",
            r"[a-f]+\d[0-9a-f]*",
            r"[+-]?\d[\w-]*(?:[.:,]\d[\w-]*)*",
            r"[A-Z_]*\d[A-Z0-9_]*",
            r"[A-Za-z_]+\d+(?:[.:]\d[\w-]*)*",
            r"[A-Za-z_]+\d+[A-Za-z_]+\d[\w-]*",
        )
    )
    + r")\b)"
)
# A list of values can have any length.
_MASK_LIST = r"""<\*>(?:[\s'"\\,;:+/|-]*<\*>)+"""

_WORD = re.compile(r"<\*>|‹\d+›|[^\W_]+(?:[_.$-][^\W_]+)*")
# A word with one of these parts never becomes a mask: a status, a level, or a failure.
_KEPT = re.compile(
    rf"‹\d+›|\b(?:{LEVEL_WORDS}|timed|lost)\b|error|fail|exception|timeout|refused|denied|declined"
    r"|reject|unavailable|unreachable|unhealthy|crash|killed|abort|panic|expired|evict|exhaust"
    r"|deadlock|overflow",
    re.IGNORECASE,
)
# These characters join words to a phrase. Others, such as = or a quote, start a new phrase.
_JOIN = re.compile(r"[\s/.,_+-]*")
_AFTER_KEY = re.compile(r"[=:]\W*$")


class _Row(NamedTuple):
    text: str
    words: tuple[str, ...]
    lines: int


def add_templates(db: duckdb.DuckDBPyConnection, source: str) -> None:
    """Make the tables `masked` (one row for each line) and `templates` from the table `lines`."""
    db.execute(
        "CREATE TEMP TABLE masked AS SELECT number, component, level,"
        " CASE WHEN number > record AND regexp_matches(body, $frame_line) THEN $frame"
        " ELSE trim(regexp_extract(regexp_replace(regexp_replace(regexp_replace(body,"
        f" $status, '{_PROTECTED}', 'g'), $variable, '\\1<*>', 'g'), $list, '<*>', 'g'),"
        " $first_words)) END AS text"
        " FROM (SELECT *, regexp_replace(regexp_replace(regexp_replace(left(text, $chars),"
        " $color, '', 'g'), $time, ''), $klog, '\\1\\2') AS body FROM lines)",
        {
            "frame_line": _FRAME_LINE,
            "frame": _FRAME,
            "status": _STATUS,
            "variable": _VARIABLE,
            "list": _MASK_LIST,
            "first_words": _FIRST_WORDS,
            "chars": _MAX_CHARS,
            "color": _COLOR,
            "time": _TIME,
            "klog": _KLOG,
        },
    )
    rows = db.execute(
        "SELECT component, level, text, count(*) FROM masked GROUP BY ALL ORDER BY ALL"
    ).fetchall()
    groups = defaultdict(list)
    for component, level, text, lines in rows:
        words = tuple(_WORD.findall(text))
        kept = ()
        if _KEPT.search(text):
            kept = tuple((place, word) for place, word in enumerate(words) if _KEPT.search(word))
        # The punctuation around the words, and the words that never become a mask.
        shape = tuple(_WORD.split(text)), kept
        groups[component, level, shape].append(_Row(text, words, lines))
    members = []
    for (component, level, (punctuation, _)), group in groups.items():
        for part, words in _split(group, punctuation):
            pattern = re.sub(r"‹(\d+)›", r"\1", _join(punctuation, words))
            template = _template_id(source, component, level, pattern)
            members += [(component, level, row.text, template, pattern) for row in part]
    columns = zip(*members) if members else ((),) * 5
    names = ("component", "level", "text", "template", "pattern")
    db.execute(
        "CREATE TEMP TABLE templates AS SELECT "
        + ", ".join(f"unnest(${name}::VARCHAR[]) AS {name}" for name in names),
        dict(zip(names, map(list, columns))),
    )


def _split(
    rows: list[_Row], punctuation: Sequence[str]
) -> list[tuple[list[_Row], tuple[str, ...]]]:
    """Split rows with the same punctuation into templates, and return the words of each."""
    phrases = _phrases(punctuation)
    found = []
    waiting = [(rows, 0, 0)]
    while waiting:
        group, splits, forced = waiting.pop()
        if len(group) == 1 or forced > _MAX_FORCED_SPLITS:
            found += [([row], row.words) for row in group]
            continue
        columns = list(zip(*(row.words for row in group)))
        values = [set(column) for column in columns]
        varying = [place for place, each in enumerate(values) if len(each) > 1]
        candidates = varying
        is_one_message = _is_one_message(values, phrases)
        if is_one_message:
            candidates = [p for p in varying if not _is_variable(columns[p], values[p], group)]
            fewer = _limit_combinations(candidates, group)
            if fewer != candidates:
                dropped = set(varying) - set(fewer)
                waiting.append(([_mask(row, dropped) for row in group], splits, forced))
                continue
            if not candidates or splits == _MAX_SPLITS:
                words = (MASK if len(each) > 1 else next(iter(each)) for each in values)
                found.append((group, tuple(words)))
                continue
        place = min(candidates, key=lambda place: len(values[place]))
        parts = defaultdict(list)
        for row in group:
            parts[row.words[place]].append(row)
        counts = splits + is_one_message, forced + (not is_one_message)
        waiting += [(part, *counts) for part in parts.values()]
    return found


def _phrases(punctuation: Sequence[str]) -> list[tuple[range, bool]]:
    """Return the places of the words of each phrase, and whether it is one word after a key."""
    last = len(punctuation) - 1
    starts = [p for p in range(last) if p == 0 or not _JOIN.fullmatch(punctuation[p])]
    return [
        (range(start, end), end == start + 1 and bool(_AFTER_KEY.search(punctuation[start])))
        for start, end in zip(starts, [*starts[1:], last])
    ]


def _is_one_message(values: Sequence[set[str]], phrases: Sequence[tuple[range, bool]]) -> bool:
    """Half of the words of each phrase are equal. The value of a field has no other words."""
    for places, is_field in phrases:
        varying = sum(len(values[place]) > 1 for place in places)
        if not varying or is_field:
            continue
        equal = (next(iter(values[place])) for place in places if len(values[place]) == 1)
        if sum(MASK != word and not _KEPT.search(word) for word in equal) < varying:
            return False
    return True


def _is_variable(column: Sequence[str], values: set[str], group: Sequence[_Row]) -> bool:
    """A name of a user is variable. A name of an event has few values, or each one comes back."""
    if not _FEW_VALUES < len(values) <= _MANY_VALUES:
        return len(values) > _MANY_VALUES
    lines = Counter()
    for word, row in zip(column, group):
        lines[word] += row.lines
    return sum(count <= 2 for count in lines.values()) > len(values) / 2


def _limit_combinations(places: Sequence[int], group: Sequence[_Row]) -> Sequence[int]:
    """Remove the last places until the combinations of their words have enough lines."""
    lines = sum(row.lines for row in group)
    limit = min(_MANY_VALUES, max(_FEW_VALUES, lines / _MIN_LINES))
    while len(places) > 1 and len({tuple(row.words[p] for p in places) for row in group}) > limit:
        places = places[:-1]
    return places


def _mask(row: _Row, places: set[int]) -> _Row:
    words = tuple(MASK if place in places else word for place, word in enumerate(row.words))
    return row._replace(words=words)


def _join(punctuation: Sequence[str], words: Sequence[str]) -> str:
    return "".join(part for pair in zip(punctuation, (*words, "")) for part in pair)


def _template_id(source: str, component: str | None, level: str | None, pattern: str) -> str:
    """Return a hash id, which is the same in each store for the same evidence."""
    key = "\0".join((source, component or "", level or "", pattern))
    return f"T{hashlib.sha256(key.encode()).hexdigest()[:12]}"
