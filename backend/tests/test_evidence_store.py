from __future__ import annotations

import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import duckdb
import pytest

from postmortem.evidence import EvidenceStore, SourceConflictError, UnknownSourceError

LOG = b"""\
2026-05-09T14:00:00.250Z INFO  checkout started
2026-05-09T14:00:01.500Z ERROR payment failed: timeout after 3000 ms
java.net.SocketTimeoutException: Read timed out
\tat com.shop.Payment.charge(Payment.java:42)

2026-05-09T16:00:02+02:00 INFO  retry ok \xe2\x9c\x93
"""


def utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=timezone.utc)


@pytest.fixture
def store(tmp_path):
    with EvidenceStore(tmp_path / "store") as store:
        yield store


def ingest(store: EvidenceStore, source: str, body: bytes):
    return store.ingest(source, io.BytesIO(body))


def texts(lines) -> list[str]:
    return [line.text for line in lines]


def test_ingest_reports_lines_time_range_size_and_content_hash(store):
    summary = ingest(store, "api.log", LOG)

    assert summary.source == "api.log"
    assert summary.line_count == 6
    assert summary.first_time == utc(2026, 5, 9, 14, 0, 0, 250_000)
    assert summary.last_time == utc(2026, 5, 9, 14, 0, 2)
    assert summary.stored_bytes == sum(f.stat().st_size for f in store.root.iterdir())
    assert summary.content_hash == hashlib.sha256(LOG).hexdigest()


def test_fetch_returns_the_original_text_of_a_line_range(store):
    ingest(store, "api.log", LOG)

    lines = store.fetch("api.log", 2, 6)

    assert [line.number for line in lines] == [2, 3, 4, 5, 6]
    assert texts(lines) == LOG.decode().split("\n")[1:6]
    assert lines[0].source == "api.log"
    assert lines[0].time == utc(2026, 5, 9, 14, 0, 1, 500_000)
    # A stack trace has the time of the line that it belongs to.
    assert (lines[1].time, lines[1].record) == (lines[0].time, 2)


def stored_files(store: EvidenceStore) -> dict[str, tuple[bytes, int]]:
    return {f.name: (f.read_bytes(), f.stat().st_mtime_ns) for f in store.root.iterdir()}


def test_second_ingest_of_the_same_content_keeps_the_file_and_the_hash(store):
    first = ingest(store, "api.log", LOG)
    before = stored_files(store)

    assert ingest(store, "api.log", LOG) == first
    assert stored_files(store) == before


def test_same_content_under_another_name_has_the_same_hash(store):
    first = ingest(store, "api.log", LOG)
    second = ingest(store, "API.log", LOG)

    assert second.content_hash == first.content_hash
    assert store.fetch("API.log", 1, 1)[0].source == "API.log"


def test_other_content_cannot_replace_a_stored_source(store):
    ingest(store, "api.log", LOG)
    before = stored_files(store)

    with pytest.raises(SourceConflictError, match="api.log"):
        ingest(store, "api.log", b"other\n")

    assert stored_files(store) == before


def test_a_file_with_older_columns_is_not_a_source(store):
    ingest(store, "api.log", LOG)
    (stored,) = store.root.iterdir()
    older = stored.name.replace(".v2.", ".")
    duckdb.execute(f"COPY (SELECT 'api.log' AS source, 1 AS number) TO '{store.root / older}'")
    stored.unlink()

    assert store.line_counts() == {}
    assert ingest(store, "api.log", LOG).line_count == 6


def test_a_failed_ingest_leaves_no_file(store):
    class BrokenStream(io.BytesIO):
        def readlines(self, hint=-1):
            raise OSError("disk error")

    with pytest.raises(OSError, match="disk error"):
        store.ingest("api.log", BrokenStream(LOG))

    assert stored_files(store) == {}


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b"", []),
        (b"a\nb", ["a", "b"]),
        (b"a\n\n", ["a", ""]),
        (b"a\r\nb\r\n", ["a", "b"]),
        (b"10%\r20%\rdone\n", ["10%\r20%\rdone"]),
        (b"\xef\xbb\xbffirst\n", ["first"]),
        (b"nul \x00 byte\n", ["nul \x00 byte"]),
        (b"bad \xff byte\n", ["bad \\xff byte"]),
        ("sep\u2028 \x0c \x85 end\n".encode(), ["sep\u2028 \x0c \x85 end"]),
        (b"'quote', \"double\"; \\n\n", ["'quote', \"double\"; \\n"]),
    ],
)
def test_line_text_is_exact(store, body, expected):
    assert ingest(store, "odd.log", body).line_count == len(expected)
    assert texts(store.fetch("odd.log", 1, 100)) == expected


def test_lines_keep_their_numbers_across_ingest_batches(store):
    # The byte order mark is text on each line except the first.
    body = ["first", *(f"\ufeffline {number} {'x' * 200}" for number in range(2, 45_001))]
    ingest(store, "big.log", "\n".join(body).encode())

    assert texts(store.fetch("big.log", 1, 45_000)) == body


def test_simultaneous_ingests_of_one_source_store_one_content(store):
    # Each stream waits at its end, so that all threads write at the same time.
    barrier = Barrier(8)

    class WaitingStream(io.BytesIO):
        def readlines(self, hint=-1):
            batch = super().readlines(hint)
            if not batch:
                barrier.wait(timeout=30)
            return batch

    def attempt(body: bytes) -> str | None:
        try:
            return store.ingest("api.log", WaitingStream(body)).content_hash
        except SourceConflictError:
            return None

    bodies = [LOG, LOG + b"more\n"] * 4
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(attempt, bodies))

    winner = ingest(store, "api.log", LOG if results[0] else bodies[1]).content_hash
    assert results in ([winner, None] * 4, [None, winner] * 4)
    assert len(stored_files(store)) == 1


@pytest.mark.parametrize("folder", ["source=foo", "number=7", "time=2020-01-01"])
def test_a_folder_name_does_not_change_the_columns(tmp_path, folder):
    with EvidenceStore(tmp_path / folder) as store:
        ingest(store, "api.log", LOG)
        assert hits(store.search("ERROR")) == [("api.log", 2)]
        assert store.fetch("api.log", 2, 2)[0].time == utc(2026, 5, 9, 14, 0, 1, 500_000)


@pytest.mark.parametrize("name", ["it's a [log]/../*.log", "日志.log", "x" * 400])
def test_any_source_name_is_safe(tmp_path, name):
    with EvidenceStore(tmp_path / "it's [1] store") as store:
        ingest(store, name, LOG)
        assert store.fetch(name, 1, 1)[0].source == name


@pytest.mark.parametrize(
    ("stamp", "expected", "uncertain"),
    [
        ("2026-05-09T14:28:31Z", utc(2026, 5, 9, 14, 28, 31), False),
        ("2026-05-09T14:28:31.123456789Z", utc(2026, 5, 9, 14, 28, 31, 123_456), False),
        ("2026-05-09 14:28:31 UTC", utc(2026, 5, 9, 14, 28, 31), False),
        ("2026-05-09T14:28:31-0530", utc(2026, 5, 9, 19, 58, 31), False),
        ("2026-05-09 14:28:31 +02:00", utc(2026, 5, 9, 12, 28, 31), False),
        ("2026-05-09 14:28:31.5+02", utc(2026, 5, 9, 12, 28, 31, 500_000), False),
        ("2026-05-09T14:28+02:00:", utc(2026, 5, 9, 12, 28), False),
        ("2026-05-09T14:28:31+02:00[Europe/Paris]", utc(2026, 5, 9, 12, 28, 31), False),
        # With no zone, or with a zone name that has more than one meaning, the time is uncertain.
        ("2026-05-09 14:28:31,250", utc(2026, 5, 9, 14, 28, 31, 250_000), True),
        ("2026-05-09 14:28", utc(2026, 5, 9, 14, 28), True),
        ("2026-05-09T14:28:31EST", utc(2026, 5, 9, 14, 28, 31), True),
        ("2026-05-09T14:28:31,250 EST", utc(2026, 5, 9, 14, 28, 31, 250_000), True),
        # This can be a range of times, not an offset.
        ("2026-05-09 14:28-15:30", utc(2026, 5, 9, 14, 28), True),
        ("2026-05-09T14:28:31 UTC+2", utc(2026, 5, 9, 14, 28, 31), True),
        # A zone or a date that is not valid gives no time, not a wrong time.
        ("2026-05-09T14:28:31+25:00", None, False),
        ("2026-05-09T14:28+2:00", None, False),
        ("2026-05-09 14:28:31 -1234", None, False),
        ("2026-05-09T14:28+05:99", None, False),
        ("2026-05-09T14:28 +05:99", None, False),
        ("2026-02-31T14:28:31Z", None, False),
        ("0001-01-01T00:00+05:00", None, False),
        ("[2026-05-09T14:28:31Z]", None, False),
        ("at 2026-05-09T14:28:31Z", None, False),
    ],
)
def test_line_time_comes_from_a_leading_iso_timestamp(store, stamp, expected, uncertain):
    summary = ingest(store, "api.log", f"{stamp} message\n".encode())
    (line,) = store.fetch("api.log", 1, 1)

    assert summary.first_time == summary.last_time == line.time == expected
    assert line.time_uncertain is uncertain
    assert summary.uncertain_count == uncertain


def test_fetch_past_the_end_returns_the_lines_that_exist(store):
    ingest(store, "api.log", LOG)

    assert [line.number for line in store.fetch("api.log", 6, 50)] == [6]
    assert store.fetch("api.log", 7, 50) == []


@pytest.mark.parametrize(("first", "last"), [(0, 5), (5, 4), (1, 2**63)])
def test_fetch_rejects_a_range_that_is_not_valid(store, first, last):
    ingest(store, "api.log", LOG)

    with pytest.raises(ValueError, match="range"):
        store.fetch("api.log", first, last)


def test_fetch_names_a_source_that_does_not_exist(store):
    with pytest.raises(UnknownSourceError, match="missing.log"):
        store.fetch("missing.log", 1, 5)


@pytest.fixture
def two_sources(store):
    ingest(store, "api.log", LOG)
    ingest(
        store,
        "db.log",
        b"2026-05-09T14:00:01Z ERROR deadlock\n2026-05-09T14:00:03Z ERROR timeout on commit\n",
    )
    return store


def test_line_counts_names_each_source_that_has_lines(two_sources):
    ingest(two_sources, "empty.log", b"")

    assert two_sources.line_counts() == {"api.log": 6, "db.log": 2}


def test_line_counts_of_an_empty_store(store):
    assert store.line_counts() == {}


def hits(page) -> list[tuple[str, int]]:
    return [(line.source, line.number) for line in page.lines]


def test_search_returns_each_match_with_its_source_and_line_number(two_sources):
    page = two_sources.search(r"timeout (after \d+|on)")

    assert hits(page) == [("api.log", 2), ("db.log", 2)]
    assert (
        page.lines[0].text == "2026-05-09T14:00:01.500Z ERROR payment failed: timeout after 3000 ms"
    )
    assert page.lines[0].time == utc(2026, 5, 9, 14, 0, 1, 500_000)
    assert page.total == 2
    assert page.next_cursor is None


def test_search_can_be_limited_to_one_source(two_sources):
    page = two_sources.search("ERROR", source="db.log")

    assert hits(page) == [("db.log", 1), ("db.log", 2)]
    assert page.total == 2


def test_search_time_range_includes_the_start_and_excludes_the_end(two_sources):
    start, end = utc(2026, 5, 9, 14, 0, 1), utc(2026, 5, 9, 14, 0, 3)

    assert hits(two_sources.search("ERROR", start=start, end=end)) == [
        ("api.log", 2),
        ("db.log", 1),
    ]
    assert hits(two_sources.search("ERROR", start=end)) == [("db.log", 2)]
    assert hits(two_sources.search("ERROR", end=start)) == []
    # A stack trace line is inside the range that holds its record.
    assert hits(two_sources.search("SocketTimeoutException", start=start)) == [("api.log", 3)]
    assert two_sources.search("SocketTimeoutException", end=start).total == 0


def test_a_record_with_no_time_is_outside_each_time_range(store):
    ingest(store, "notes.md", b"v184 is out\n")

    assert store.search("v184").total == 1
    assert store.search("v184", start=utc(2000, 1, 1)).total == 0


def test_search_reads_the_zone_of_the_time_range(two_sources):
    plus_two = timezone(timedelta(hours=2))

    page = two_sources.search("ERROR", start=datetime(2026, 5, 9, 16, 0, 3, tzinfo=plus_two))

    assert hits(page) == [("db.log", 2)]


def test_search_pages_cover_each_match_one_time(store):
    for source in ("a:1.log", "b.log"):
        ingest(store, source, b"hit\nmiss\n" * 5)
    expected = [(source, number) for source in ("a:1.log", "b.log") for number in range(1, 10, 2)]

    seen, sizes, cursor = [], [], None
    while True:
        page = store.search("hit", limit=4, cursor=cursor)
        assert page.total == 10
        seen += hits(page)
        sizes.append(len(page.lines))
        cursor = page.next_cursor
        if cursor is None:
            break

    assert seen == expected
    assert sizes == [4, 4, 2]


def test_search_has_no_next_page_when_the_last_page_is_full(store):
    ingest(store, "a.log", b"hit\n" * 4)

    assert store.search("hit", limit=4).next_cursor is None


def test_search_of_an_empty_store_finds_nothing(store):
    page = store.search("anything")

    assert (page.lines, page.total, page.next_cursor) == ([], 0, None)
    with pytest.raises(ValueError, match="pattern"):
        store.search("(")


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"pattern": "timeout ("}, "pattern"),
        ({"pattern": "x", "limit": 0}, "limit"),
        ({"pattern": "x", "limit": 1_000_000}, "limit"),
        ({"pattern": "x", "cursor": "not-a-cursor"}, "cursor"),
        ({"pattern": "x", "cursor": f"{10**40}:api.log"}, "cursor"),
        ({"pattern": "x", "cursor": ""}, "cursor"),
    ],
)
def test_search_says_which_input_is_not_valid(two_sources, arguments, message):
    with pytest.raises(ValueError, match=message):
        two_sources.search(**arguments)


@pytest.mark.parametrize("name", ["missing.log", ""])
def test_search_names_a_source_that_does_not_exist(two_sources, name):
    with pytest.raises(UnknownSourceError, match=f"'{name}'"):
        two_sources.search("x", source=name)
