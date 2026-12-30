from __future__ import annotations

import io
from datetime import datetime, timezone
from random import Random

import pytest

from postmortem.evidence import EvidenceStore, TemplateOrder, UnknownTemplateError


@pytest.fixture
def store(tmp_path):
    with EvidenceStore(tmp_path / "store") as store:
        yield store


def ingest(store: EvidenceStore, *messages: str, source="api.log"):
    """Store one line for each message, one second apart."""
    lines = [
        f"2026-05-09T14:{second // 60:02}:{second % 60:02}Z {message}\n"
        for second, message in enumerate(messages)
    ]
    return store.ingest(source, io.BytesIO("".join(lines).encode()))


def patterns(store: EvidenceStore, **options) -> dict[str, int]:
    page = store.templates(limit=1_000, **options)
    return {template.pattern: template.count for template in page.templates}


def utc(second: int) -> datetime:
    return datetime(2026, 5, 9, 14, 0, second, tzinfo=timezone.utc)


def test_lines_that_differ_in_variable_parts_share_a_template(store):
    ingest(
        store,
        "INFO order 17 took 3.5 ms",
        "ERROR pool exhausted",
        "INFO order 204 took 12 ms",
    )

    order, pool = store.templates().templates

    assert (order.pattern, order.count) == ("INFO order <*> took <*> ms", 2)
    assert (order.source, order.component, order.level) == ("api.log", "api", "INFO")
    assert (order.first_time, order.last_time) == (utc(0), utc(2))
    assert order.sample_lines == (1, 3)
    assert (pool.pattern, pool.count, pool.sample_lines) == ("ERROR pool exhausted", 1, (2,))


@pytest.mark.parametrize(
    "value",
    [
        "42",
        "-3.75",
        "12ms",
        "1,204",
        "10.0.3.7:6379",
        "2026-05-09T13:59:58.120+02:00",
        "f47ac10b-58cc-4372-a567-0e02b2c3d479",
        "d05facca-aeab-4bed-bcde-abcdefabcdef",
        "0x7f66e7007700",
        "deadbeef",
        "L9ECAV7KIM",
        "conn92",
        "b82238b",
        "WNvu5m5aabiUcap8N8mgb-CiJRjkFi",
        "jo.reed+x@example.net",
        "eyJhbGciOi.eyJzdWIiOi.SflKxw_adQ-ss",
        "1, 2, 3",
    ],
)
def test_a_value_is_masked(store, value):
    ingest(store, f"got {value} from peer")

    assert patterns(store) == {"got <*> from peer": 1}


@pytest.mark.parametrize(
    "message",
    [
        "java.net.Http2Exception: reset",
        "GET /orders done",
        "facade decade",
        "queue <- worker <",
        "<<<",
        "level=info status=503 path=/a",
        '{"statusCode": 404}',
        "User cart deleted with status: 202",
    ],
)
def test_a_name_and_an_http_status_are_not_masked(store, message):
    ingest(store, message)

    assert patterns(store) == {message: 1}


def test_a_request_line_keeps_its_status(store):
    ingest(store, "GET /cart 200 3.2 ms - 15", "GET /cart 500 9 ms - -", "GET /cart 200 7 ms - 9")
    ingest(store, '10.0.0.1 - - "GET /a HTTP/1.1" 404 153', source="web.log")

    assert patterns(store) == {
        "GET /cart 200 <*> ms - <*>": 2,
        "GET /cart 500 <*> ms - -": 1,
        '<*> - - "GET /a HTTP/<*>" 404 <*>': 1,
    }


NAMES = "ada bob cy dee eve fay gus hal ian jo".split()


def test_a_word_with_many_values_is_variable_and_a_word_with_few_is_not(store):
    ingest(
        store,
        *(f"login of user {name} accepted" for name in NAMES),
        *(f"paid in {currency} by card" for currency in ("EUR", "USD", "EUR")),
    )

    assert patterns(store) == {
        "login of user <*> accepted": 10,
        "paid in EUR by card": 2,
        "paid in USD by card": 1,
    }


def test_different_messages_of_the_same_length_stay_apart(store):
    messages = [f"{name} {name}s the {name}er" for name in NAMES]
    ingest(store, *messages)

    assert patterns(store) == dict.fromkeys(messages, 1)


def test_many_words_with_few_values_do_not_multiply_the_templates(store):
    flags = [f"{number:010b}".translate({48: "off ", 49: "on "}).split() for number in range(1024)]
    ingest(store, *("flags for the next run now set to " + " ".join(row) for row in flags))

    assert 1 < len(patterns(store)) <= 64


def test_a_long_line_is_cut_after_a_number_of_words_and_not_of_characters(store):
    tail = " ".join("nopqr"[each % 5] for each in range(3_000))
    ingest(store, *(f"user {name * 9} sent {tail} {name}" for name in NAMES))

    (pattern,) = patterns(store)
    assert pattern.startswith("user <*> sent n o p q r")
    assert len(pattern) < 300


def test_the_frames_of_stack_traces_share_a_template_and_the_causes_do_not(store):
    body = (
        "2026-05-09T14:00:00Z ERROR charge failed\n"
        "java.io.IOException: closed\n"
        "\tat shop.Pay.charge(Pay.java:4)\n"
        "\tat shop.Pay.run(Pay.java:9)\n"
        "Caused by: java.net.ConnectException: refused\n"
        "\t... 14 more\n"
    )
    store.ingest("api.log", io.BytesIO(body.encode()))

    assert patterns(store) == {
        "(stack frame)": 3,
        "ERROR charge failed": 1,
        "java.io.IOException: closed": 1,
        "Caused by: java.net.ConnectException: refused": 1,
    }


@pytest.mark.parametrize(
    ("ok", "failed"),
    [
        ("upstream returned 200", "upstream returned 503"),
        ("GET http://cart/x 200 4 ms", "GET http://cart/x 500 4 ms"),
        ("[GIN] | 200 | 5ms | GET /x", "[GIN] | 500 | 5ms | GET /x"),
        ("Response(status=1, msg=done)", "Response(status=0, msg=done)"),
        ("job exited with code 0", "job exited with code 1"),
        ("sync rc=0 done", "sync rc=-1 done"),
        ("http_code=200 x", "http_code=500 x"),
        ('{"httpCode":200}', '{"httpCode":500}'),
        ("GET /cart responded 200 in 5 ms", "GET /cart responded 500 in 5 ms"),
        ("Completed 200 in 5ms", "Completed 500 in 5ms"),
        ("#033[32mOK saved", "#033[31mFAILED saved"),
        ("\x1b[32mOK\x1b[0m saved", "\x1b[31mFAILED\x1b[0m saved"),
    ],
)
def test_a_success_and_a_failure_have_different_templates(store, ok, failed):
    ingest(store, ok, failed, ok)

    assert sorted(patterns(store).values()) == [1, 2]


@pytest.mark.parametrize(
    "line",
    [
        "[GIN] | 200 | {0}ms | 10.0.{0}.{1} | GET /cart",
        "worker | {0} | {1} | {0} | idle",
        "query returned {0} rows",
        "GET /cart {0} ms",
    ],
)
def test_a_number_that_is_not_a_status_is_variable(store, line):
    ingest(store, *(line.format(n, n * 7 % 600) for n in range(600)))

    assert len(patterns(store)) == 1


def test_a_failure_word_stays_in_its_place(store):
    usual = [
        f"region={region} tier={tier} zone={zone} cache=failed db=ok"
        for region in "gh"
        for tier in "gh"
        for zone in "gh"
    ]
    events = [f"event={each}" for each in ("made", "sent", "seen", "read", "kept", "held", "sold")]
    rare = [f"event={name}_done" for name in NAMES]
    ingest(
        store,
        *usual * 20,
        "region=g tier=h zone=g cache=ok db=failed",
        *events * 20,
        *rare,
        "event=payment_failed",
        "event=PaymentDeclined",
    )

    found = patterns(store)
    assert sum(count for pattern, count in found.items() if "cache=ok db=failed" in pattern) == 1
    assert found["event=payment_failed"] == found["event=PaymentDeclined"] == 1


def test_an_access_log_with_many_paths_and_agents_stays_short(store):
    rng = Random(90)
    words = [f"{a}{b}" for a in "ghijklm" for b in "nopqrstu"]
    lines = [
        f'"GET /{rng.choice(words)} HTTP/1.1" {rng.choice([200, 200, 200, 500])} 12'
        f' "http://{rng.choice(words[:9])}/" "{rng.choice(words[:8])} agent"'
        for _ in range(3_000)
    ]
    ingest(store, *lines)

    found = patterns(store)
    assert len(found) <= 200
    assert all('" 200 ' in pattern or '" 500 ' in pattern for pattern in found)


def test_the_letter_of_klog_that_shows_the_level_stays(store):
    store.ingest(
        "api.log",
        io.BytesIO(
            b"I0509 14:00:00.1 1 a.go:2] synced\nE0509 14:00:01.1 1 a.go:2] synced\n"
        ),
    )

    assert set(patterns(store)) == {"I <*> a.go:<*>] synced", "E <*> a.go:<*>] synced"}


def test_an_http_status_and_a_level_stay_among_many_other_values(store):
    statuses = [200, 201, 204, 301, 302, 400, 404, 500, 502, 503]
    fields = [
        f"method={method} cache={cache} tls={tls} level={level} status={status}"
        for method in ("GET", "POST")
        for cache in ("hit", "miss")
        for tls in ("on", "off")
        for level, status in [("info", 200), ("error", 500)]
    ]
    ingest(store, *(f'"GET /cart HTTP/1.1" {status} 12' for status in statuses), source="web.log")
    ingest(store, *fields, source="app.log")

    assert set(patterns(store, component="web")) == {
        f'"GET /cart HTTP/<*>" {status} <*>' for status in statuses
    }
    for pattern in patterns(store, component="app"):
        assert "level=info status=200" in pattern or "level=error status=500" in pattern


MESSAGES = [
    "cache warmed up", "worker pool resized", "session store ready", "feature flags loaded",
    "metrics push done", "image cache cleared", "leader lock renewed", "queue drain finished",
    "price list imported", "payment gateway timeout", "database connection refused",
]  # fmt: skip


@pytest.mark.parametrize("repeats", [1, 20])
@pytest.mark.parametrize(
    "line",
    [
        '{{"level":"info","logger":"app","env":"prod","host":"web","msg":"{0}","id":{1}}}',
        "INFO [shop] {0}",
        "ts={1} level=info service=shop region=eu msg='{0}'",
    ],
)
def test_messages_with_different_words_stay_apart(store, line, repeats):
    ingest(store, *(line.format(text, n) for n in range(repeats) for text in MESSAGES))

    found = patterns(store)
    assert len(found) == len(MESSAGES)
    assert all(any(text in pattern for pattern in found) for text in MESSAGES)


def test_event_names_that_come_back_are_a_part_of_the_message(store):
    events = [f"{a}_{b}" for a in ("order", "cart", "user") for b in ("made", "sent", "lost", "new")]
    ingest(store, *(f"event={event} id={n}" for n in range(20) for event in events))

    assert patterns(store) == {f"event={event} id=<*>": 20 for event in events}


def test_a_word_with_very_many_values_is_variable_although_they_come_back(store):
    users = [f"{a}{b}{c}" for a in "ghijk" for b in "mnopq" for c in "rstuv"]
    ingest(store, *(f"login of user {user} accepted" for user in users * 5))

    assert patterns(store) == {"login of user <*> accepted": 625}


def test_a_nul_character_does_not_stop_ingest(store):
    ingest(store, "name=\0", "name=bob", "\0 a", "a \0")

    assert sum(patterns(store).values()) == 4


def test_a_cause_in_a_stack_trace_and_plain_text_are_not_frames(store):
    body = (
        "2026-05-09T14:00:00Z ERROR call failed\n"
        " ---> System.Net.SocketException: Connection refused\n"
        "   at Shop.Cart.Get(String id) in /src/Cart.cs:line 4\n"
        "   --- End of inner exception stack trace ---\n"
        "at least one payment was lost\n"
        "at 14:05 the disk (primary) is full\n"
    )
    store.ingest("api.log", io.BytesIO(body.encode()))

    assert patterns(store) == {
        "(stack frame)": 2,
        "ERROR call failed": 1,
        "---> System.Net.SocketException: Connection refused": 1,
        "at least one payment was lost": 1,
        "at <*> the disk (primary) is full": 1,
    }


def test_the_counts_add_up_to_the_lines_of_the_store(store):
    summary = ingest(store, "a 1", "", "\u2713 b", "x" * 5_000, "a 2")
    other = ingest(store, "a 1", source="db.log")

    assert sum(each.count for each in store.templates().templates) == 6
    assert (summary.template_count, other.template_count) == (4, 1)


def test_a_template_has_one_component_and_one_level(store):
    ingest(store, "INFO [cart] ready", "WARN [cart] ready", "INFO [mail] ready", "ready")

    found = {(each.component, each.level) for each in store.templates().templates}
    assert found == {("cart", "INFO"), ("cart", "WARN"), ("mail", "INFO"), ("api", None)}


def test_the_order_is_by_count_by_rarity_or_by_the_latest_first_time(store):
    ingest(store, "a", "b", "b", "c", "a", "a")

    assert list(patterns(store, order=TemplateOrder.COUNT)) == ["a", "b", "c"]
    assert list(patterns(store, order=TemplateOrder.RARITY)) == ["c", "b", "a"]
    assert list(patterns(store, order=TemplateOrder.FIRST_TIME)) == ["c", "b", "a"]


def test_a_template_with_no_time_is_last_in_the_order_of_first_time(store):
    store.ingest("api.log", io.BytesIO(b"no time\n2026-05-09T14:00:00Z timed\n"))

    assert list(patterns(store, order=TemplateOrder.FIRST_TIME)) == ["timed", "no time"]


def test_a_time_window_counts_only_its_lines(store):
    ingest(store, "a", "b", "a", "a", "c")

    page = store.templates(start=utc(1), end=utc(4))

    assert [(each.pattern, each.count) for each in page.templates] == [("a", 2), ("b", 1)]
    assert page.templates[0].first_time == utc(2)
    assert page.total == 2


def test_the_component_filter_takes_a_component_or_the_name_of_a_log(store):
    ingest(store, "INFO [cart] x", "plain")
    ingest(store, "y", source="db.log")

    assert patterns(store, component="cart") == {"INFO [cart] x": 1}
    assert patterns(store, component="api") == {"INFO [cart] x": 1, "plain": 1}
    assert patterns(store, component="db") == {"y": 1}


def test_pages_cover_each_template_one_time(store):
    ingest(store, *(f"{name} {name}ed" for name in NAMES))

    seen, cursor = [], None
    while not seen or cursor:
        page = store.templates(limit=3, cursor=cursor)
        assert page.total == 10
        seen += [each.pattern for each in page.templates]
        cursor = page.next_cursor

    assert len(seen) == len(set(seen)) == 10
    for bad in ("x", "-1", "10"):
        with pytest.raises(ValueError, match="cursor"):
            store.templates(cursor=bad)


def test_a_search_with_a_template_id_finds_exactly_its_lines(store):
    ingest(store, "order 1 ok", "other", "order 2 ok")
    ingest(store, "order 3 ok", source="db.log")
    template = store.templates(component="api").templates[0]

    assert [(each.source, each.number) for each in store.search("", template=template.id).lines] == [
        ("api.log", 1),
        ("api.log", 3),
    ]
    assert store.search("order 2", template=template.id).total == 1
    assert store.search("", template=template.id, source="db.log").total == 0
    with pytest.raises(UnknownTemplateError, match="T000"):
        store.search("", template="T000")


def test_an_id_does_not_change_when_other_evidence_arrives_or_the_store_opens_again(tmp_path):
    with EvidenceStore(tmp_path / "one") as store:
        ingest(store, "order 1 ok", "b")
        before = [each.id for each in store.templates().templates]
        ingest(store, "order 1 ok", source="db.log")
        assert [each.id for each in store.templates(component="api").templates] == before
    with EvidenceStore(tmp_path / "one") as store:
        assert [each.id for each in store.templates(component="api").templates] == before
    with EvidenceStore(tmp_path / "two") as store:
        ingest(store, "order 1 ok", "b")
        assert [each.id for each in store.templates().templates] == before


def test_an_empty_store_has_no_templates(store):
    assert store.templates().total == 0
    ingest(store)
    assert store.templates().total == 0
    with pytest.raises(UnknownTemplateError):
        store.search("", template="T000")


def test_the_page_says_when_the_time_zone_is_not_known(store):
    store.ingest("api.log", io.BytesIO(b"2026-05-09 14:00:00 a\n2026-05-09T14:00:01Z b\n"))

    found = {each.pattern: each.time_uncertain for each in store.templates().templates}
    assert found == {"a": True, "b": False}
