from __future__ import annotations

import io
from datetime import datetime, timezone

import pytest

from postmortem.evidence import EvidenceStore, UnknownTemplateError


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

    assert list(patterns(store, order="count")) == ["a", "b", "c"]
    assert list(patterns(store, order="rarity")) == ["c", "b", "a"]
    assert list(patterns(store, order="first_time")) == ["c", "b", "a"]


def test_a_template_with_no_time_is_last_in_the_order_of_first_time(store):
    store.ingest("api.log", io.BytesIO(b"no time\n2026-05-09T14:00:00Z timed\n"))

    assert list(patterns(store, order="first_time")) == ["timed", "no time"]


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
