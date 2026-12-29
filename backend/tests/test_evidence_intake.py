"""Intake of the RE3 log formats: times, levels, components, and records."""

from __future__ import annotations

import io
from datetime import datetime, timezone

import pytest

from postmortem.evidence import EvidenceStore


def utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=timezone.utc)


@pytest.fixture
def intake(tmp_path):
    """Store a log and return its summary and its lines."""
    with EvidenceStore(tmp_path / "store") as store:

        def intake(log: str, source: str = "api.log"):
            summary = store.ingest(source, io.BytesIO(log.encode()))
            return summary, store.fetch(source, 1, 10_000)

        yield intake


SPRING = "2024-11-23 19:15:02.290  INFO"
SPRING_LOGGER = "7 --- [-nio-80-exec-10] w.w.s.o.controllers.OrdersController     : Sending"

# One line of each format in RE3, with the time, the certainty, the level, and the component.
FORMATS = {
    "spring": (
        f"{SPRING} [orders,f4653dc06b0bad92,332cf89a55e69a4f,false] {SPRING_LOGGER}",
        (utc(2024, 11, 23, 19, 15, 2, 290_000), True, "INFO", "orders"),
    ),
    "spring with no service name": (
        "2024-12-08 15:44:52.390 ERROR 1 --- [io-16114-exec-2] o.a.c.c.C.[.[.[/] : Servlet",
        (utc(2024, 12, 8, 15, 44, 52, 390_000), True, "ERROR", None),
    ),
    "mongodb-json": (
        '{"t":{"$date":"2024-11-23T21:13:58.254+02:00"},"s":"I",  "c":"STORAGE",  "id":22430}',
        (utc(2024, 11, 23, 19, 13, 58, 254_000), False, "INFO", None),
    ),
    "mongodb-text": (
        "2024-11-23T19:21:32.483+0000 W NETWORK  [conn1] end connection 127.0.0.6:40023",
        (utc(2024, 11, 23, 19, 21, 32, 483_000), False, "WARN", None),
    ),
    "logfmt": (
        "ts=2024-11-23T19:13:53.045401796Z caller=middlewares.go:88 method=PostAddress",
        (utc(2024, 11, 23, 19, 13, 53, 45_401), False, None, None),
    ),
    "logfmt with a level": (
        'time="2024-11-23T19:13:53Z" level=warning component=cart msg="slow reply"',
        (utc(2024, 11, 23, 19, 13, 53), False, "WARN", "cart"),
    ),
    "redis": (
        "1:M 18 Nov 2024 04:40:47.068 # Background saving error",
        (utc(2024, 11, 18, 4, 40, 47, 68_000), True, "WARN", None),
    ),
    "java-logging": (
        "Nov 18, 2024 12:52:01 AM io.grpc.internal.SerializingExecutor run",
        (utc(2024, 11, 18, 0, 52, 1), True, None, None),
    ),
    "java-logging at noon": (
        "Nov 22, 2024 12:00:00 PM io.grpc.internal.SerializingExecutor run",
        (utc(2024, 11, 22, 12), True, None, None),
    ),
    "opentelemetry": (
        "[otel.javaagent 2024-12-08 15:44:55:206 +0100] [main] INFO io.opentelemetry - version",
        (utc(2024, 12, 8, 14, 44, 55, 206_000), False, "INFO", None),
    ),
    "rabbitmq": (
        "=WARNING REPORT==== 2-Nov-2024::02:28:24 ===",
        (utc(2024, 11, 2, 2, 28, 24), True, "WARN", None),
    ),
    "access-log": (
        '127.0.0.1 - - [08/Dec/2024:23:29:30 +0800] "POST /api/v1/users/login HTTP/1.1" 200 353',
        (utc(2024, 12, 8, 15, 29, 30), False, None, None),
    ),
    "express": ("GET /catalogue 200 3.2 ms - -", (None, False, None, None)),
    "dotnet": ("fail: Grpc.AspNetCore.Server.ServerCallHandler[7]", (None, False, "ERROR", None)),
    "level": (
        "2026-05-09T14:00:01Z ERROR [order-db] pool exhausted",
        (utc(2026, 5, 9, 14, 0, 1), False, "ERROR", "order-db"),
    ),
    "level of a request id": (
        "2026-05-09T14:00:01Z ERROR [aa3d-8f3a] pool exhausted",
        (utc(2026, 5, 9, 14, 0, 1), False, "ERROR", None),
    ),
    "text": ("Received shipment task: 6742299c48485600016b0e87", (None, False, None, None)),
}


@pytest.mark.parametrize("name", FORMATS)
def test_each_format_gives_its_time_level_and_component(intake, name):
    text, expected = FORMATS[name]

    summary, (line,) = intake(text)

    assert (line.time, line.time_uncertain, line.level, line.component) == expected
    assert line.text == text
    assert summary.formats == {name.split(" ")[0]: 1}


COLLECTED = utc(2024, 11, 23, 23, 59, 1)


@pytest.mark.parametrize("name", FORMATS)
def test_a_certain_collector_time_wins_over_the_time_of_the_service(intake, name):
    text, (_, _, level, component) = FORMATS[name]
    text = text.removeprefix("2026-05-09T14:00:01Z ")

    summary, (line,) = intake(f"2024-11-23T23:59:01Z {text}")

    assert (line.time, line.time_uncertain) == (COLLECTED, False)
    assert (line.level, line.component) == (level, component)
    assert summary.formats == {name.split(" ")[0]: 1}


def test_a_certain_service_time_wins_over_an_uncertain_collector_time(intake):
    _, (line,) = intake("2024-11-23 23:59:01 ts=2024-11-23T19:13:53Z caller=logging.go:62")

    assert (line.time, line.time_uncertain) == (utc(2024, 11, 23, 19, 13, 53), False)


def test_the_bootstrap_context_of_spring_is_not_a_component(intake):
    _, (line,) = intake(f"{SPRING} [bootstrap,,,] {SPRING_LOGGER}")

    assert (line.level, line.component) == ("INFO", None)


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ('level=info msg="next run time=2020-01-01T00:00:00Z"', (None, "INFO", None)),
        ('msg="set level=debug" level=error', (None, "ERROR", None)),
        ('msg="call to service=payment" service=cart', (None, None, "cart")),
        ("time=12ms ts=2026-05-09T14:00:00Z level=err", (utc(2026, 5, 9, 14), "ERROR", None)),
    ],
)
def test_logfmt_does_not_read_a_field_inside_quotes(intake, fields, expected):
    _, (line,) = intake(fields)

    assert (line.time, line.level, line.component) == expected


def test_a_date_in_the_message_does_not_replace_the_time_of_the_line(intake):
    _, (line,) = intake("2026-05-09 14:28:31 2020-01-01T00:00:00Z is the licence expiry")

    assert (line.time, line.time_uncertain) == (utc(2026, 5, 9, 14, 28, 31), True)


@pytest.mark.parametrize(
    "text",
    [
        "2026-05-09T18:00:00+25:00 ERROR b",
        "2026-05-09T18:00:00Europe/Berlin ERROR b",
        "[2026-05-09T18:00:00Z] ERROR b",
        "2026/05/09 18:00:00 [error] b",
        '{"time":"2026-05-09T18:00:00Z","level":"ERROR"}',
    ],
)
def test_a_line_with_an_unread_time_does_not_take_the_time_of_another_record(intake, text):
    summary, lines = intake(f"2026-05-09T14:00:00Z INFO boot\n{text}\n")

    assert records(lines) == [[1], [2]]
    assert lines[1].time is None
    assert summary.parse_rate == 0.5


def records(lines) -> list[list[int]]:
    """The line numbers of each record."""
    groups: dict[int, list[int]] = {}
    for line in lines:
        groups.setdefault(line.record, []).append(line.number)
    return list(groups.values())


def collected(*rows: tuple[int, str]) -> str:
    """Rows with a collector time, given as microseconds after 2024-11-18T04:52:01Z."""
    return "\n".join(f"2024-11-18T04:52:01.{micros:06}Z {row}" for micros, row in rows)


def test_a_stack_trace_in_one_row_is_one_record(intake):
    summary, lines = intake(
        "2024-11-18T04:52:01Z ERROR [cart] add failed\n"
        "java.lang.NullPointerException: null\n"
        "\tat hipstershop.AdService.getAds(AdService.java:102)\n"
        "\n"
        "Caused by: java.io.IOException: closed\n"
        "\t... 14 more\n"
        "2024-11-18T04:52:02Z INFO  next"
    )

    assert records(lines) == [[1, 2, 3, 4, 5, 6], [7]]
    # Each line has the attributes of its record.
    assert {(line.time, line.level, line.component) for line in lines[:6]} == {
        (utc(2024, 11, 18, 4, 52, 1), "ERROR", "cart")
    }
    assert (summary.line_count, summary.record_count) == (7, 2)


JAVA_HEADER = "Nov 18, 2024 4:52:01 AM io.grpc.internal.SerializingExecutor run"


def test_a_stack_trace_with_one_row_for_each_frame_is_one_record(intake):
    _, lines = intake(
        collected(
            (100, "received ad request"),
            (200, JAVA_HEADER),
            (220, "SEVERE: Exception while executing runnable"),
            (230, "java.lang.NullPointerException: Cannot invoke toArray()"),
            (240, "\tat hipstershop.AdService.getAds(AdService.java:102)"),
            (250, "Caused by: java.io.IOException: closed"),
            (260, "\t... 14 common frames omitted"),
            (270, "received ad request"),
        )
    )

    assert records(lines) == [[1], [2, 3, 4, 5, 6, 7], [8]]
    # The java.util.logging format writes the level on its second line.
    assert {line.level for line in lines[1:7]} == {"ERROR"}
    assert {line.time for line in lines[1:7]} == {utc(2024, 11, 18, 4, 52, 1, 200)}


def test_a_java_header_with_no_collector_time_has_the_level_of_its_message(intake):
    _, lines = intake(f"{JAVA_HEADER}\nWARNING: slow\n{JAVA_HEADER}\nINFO: ok")

    assert records(lines) == [[1, 2], [3, 4]]
    assert [line.level for line in lines] == ["WARN", "WARN", "INFO", "INFO"]


def test_an_exception_does_not_attach_to_a_line_that_no_logger_wrote(intake):
    _, lines = intake(
        collected(
            (100, "received ad request"),
            (110, "java.lang.NullPointerException: null"),
            (120, "\tat hipstershop.AdService.getAds(AdService.java:102)"),
        )
    )

    assert records(lines) == [[1], [2, 3]]


def test_a_later_exception_does_not_attach_to_an_old_log_line(intake):
    _, lines = intake(
        collected((100, "INFO started"), (500_000, "java.lang.NullPointerException: null"))
    )

    assert records(lines) == [[1], [2]]


def test_a_python_traceback_is_one_record(intake):
    rows = [
        "ERROR reserve failed",
        "Traceback (most recent call last):",
        '  File "/email_server/email_server.py", line 199, in <module>',
        "    start(dummy_mode = True)",
        "    ^^^^^^^^^^^^^^^^^^^^^^^^",
        "TypeError: missing 1 required positional argument",
        "starting the email service",
    ]

    _, lines = intake(collected(*enumerate(rows, start=100)))
    assert records(lines) == [[1, 2, 3, 4, 5, 6], [7]]

    _, lines = intake("\n".join(rows[1:6]), source="no-time.log")
    assert records(lines) == [[1, 2, 3, 4, 5]]


def test_a_dotnet_stack_trace_with_one_row_for_each_line_is_one_record(intake):
    rows = [
        "fail: Grpc.AspNetCore.Server.ServerCallHandler[7]",
        "      Error when executing service method",
        "      System.OverflowException: Value was too large",
        "         at cartservice.Get(String id) in /app/Cart.cs:line 12",
        "--- End of stack trace from previous location ---",
        "GetCartAsync called",
    ]

    _, lines = intake(collected(*enumerate(rows, start=100)))

    assert records(lines) == [[1, 2, 3, 4, 5], [6]]


def test_a_later_row_does_not_join_an_old_stack_trace(intake):
    _, lines = intake(
        "2026-05-09T14:00:00Z Traceback (most recent call last):\n"
        "2026-05-09T18:00:00Z Listening: 8080\n"
        "2026-05-09T19:00:00Z }"
    )

    assert records(lines) == [[1], [2], [3]]


def test_the_message_of_a_two_line_header_belongs_to_its_record(intake):
    _, lines = intake(
        collected(
            (100, ""),
            (110, "=INFO REPORT==== 22-Nov-2024::02:28:24 ==="),
            (120, "accepting AMQP connection <0.575.0>"),
            (130, "connection <0.575.0> authenticated"),
        )
    )

    assert records(lines) == [[1], [2, 3], [4]]


def test_a_line_with_no_time_and_no_timed_record_before_it_stands_alone(intake):
    summary, lines = intake("# Deploy notes\nv184 is out\n2026-05-09T14:00:00Z INFO up\n  detail")

    assert records(lines) == [[1], [2], [3, 4]]
    assert [line.time for line in lines[:2]] == [None, None]
    assert summary.placed_count == 2
    assert summary.parse_rate == 0.5


def test_a_record_can_cross_an_ingest_batch(intake, monkeypatch):
    monkeypatch.setattr("postmortem.evidence.store._INGEST_BATCH_BYTES", 1)

    _, lines = intake(
        f"{JAVA_HEADER}\nSEVERE: failed\n\tat a.B.c(B.java:1)\n{JAVA_HEADER}\nINFO: ok"
    )

    assert records(lines) == [[1, 2, 3], [4, 5]]
    assert [line.level for line in lines] == ["ERROR"] * 3 + ["INFO"] * 2


def test_the_summary_names_formats_components_and_warnings(intake):
    summary, _ = intake(
        "no time yet\n"
        f"{SPRING} [orders,,,] {SPRING_LOGGER}\n"
        "\tat a.B.c(B.java:1)\n"
        f"{SPRING} [orders,,,] {SPRING_LOGGER}\n"
        "ts=2024-11-23T19:13:53Z component=cart level=info"
    )

    assert summary.formats == {"spring": 2, "logfmt": 1, "text": 1}
    assert summary.components == ("cart", "orders")
    assert summary.uncertain_count == 3
    assert summary.warnings == [
        "3 lines with no known time zone. The time is read as UTC.",
        "1 line has no time and no record to belong to.",
    ]


def test_an_empty_source_has_a_warning(intake):
    summary, _ = intake("")

    assert (summary.record_count, summary.formats, summary.components) == (0, {}, ())
    assert summary.warnings == ["The source has no lines."]
