from __future__ import annotations

from datetime import datetime, timezone

from postmortem.timestamps import parse_timestamp


def test_iso_utc_with_z_is_normalized():
    parsed = parse_timestamp("2026-05-09T14:28:31Z api returned 500")
    assert parsed is not None
    assert parsed.normalized == datetime(2026, 5, 9, 14, 28, 31, tzinfo=timezone.utc)
    assert parsed.inferred is False
    assert parsed.original_text.startswith("2026-05-09T14:28:31")


def test_space_separated_datetime_assumed_utc():
    parsed = parse_timestamp("2026-05-09 14:28:31 deploy started")
    assert parsed is not None
    assert parsed.normalized == datetime(2026, 5, 9, 14, 28, 31, tzinfo=timezone.utc)
    assert parsed.inferred is False


def test_timezone_offset_is_converted_to_utc():
    parsed = parse_timestamp("2026-05-09T16:28:31+02:00 deploy started")
    assert parsed is not None
    assert parsed.normalized == datetime(2026, 5, 9, 14, 28, 31, tzinfo=timezone.utc)
    assert parsed.inferred is False
    assert parsed.original_text == "2026-05-09T16:28:31+02:00"


def test_negative_offset_with_seconds_converts_to_utc():
    parsed = parse_timestamp("2026-05-09T14:28:31-07:00 deploy started")
    assert parsed is not None
    assert parsed.normalized == datetime(2026, 5, 9, 21, 28, 31, tzinfo=timezone.utc)
    assert parsed.inferred is False
    assert parsed.original_text == "2026-05-09T14:28:31-07:00"


def test_minute_precision_positive_offset_converts_to_utc_and_preserves_spelling():
    # Regression PM-007: minute-precision offsets must not lose their explicit offset.
    parsed = parse_timestamp("2026-05-09T14:28+02:00 deploy started")
    assert parsed is not None
    assert parsed.normalized == datetime(2026, 5, 9, 12, 28, tzinfo=timezone.utc)
    assert parsed.inferred is False
    assert parsed.original_text == "2026-05-09T14:28+02:00"


def test_minute_precision_negative_offset_converts_to_utc_and_preserves_spelling():
    parsed = parse_timestamp("2026-05-09T14:28-05:30 alert triggered")
    assert parsed is not None
    assert parsed.normalized == datetime(2026, 5, 9, 19, 58, tzinfo=timezone.utc)
    assert parsed.inferred is False
    assert parsed.original_text == "2026-05-09T14:28-05:30"


def test_minute_precision_with_z_and_compact_and_spaced_offsets():
    z_parsed = parse_timestamp("2026-05-09T14:28Z api 500s")
    assert z_parsed is not None
    assert z_parsed.normalized == datetime(2026, 5, 9, 14, 28, tzinfo=timezone.utc)
    assert z_parsed.inferred is False
    assert z_parsed.original_text == "2026-05-09T14:28Z"

    compact = parse_timestamp("2026-05-09T01:15+0200 midnight rollover")
    assert compact is not None
    assert compact.normalized == datetime(2026, 5, 8, 23, 15, tzinfo=timezone.utc)
    assert compact.inferred is False
    assert compact.original_text == "2026-05-09T01:15+0200"

    spaced = parse_timestamp("2026-05-09 23:15 -02:00 next day rollover")
    assert spaced is not None
    assert spaced.normalized == datetime(2026, 5, 10, 1, 15, tzinfo=timezone.utc)
    assert spaced.inferred is False
    assert spaced.original_text == "2026-05-09 23:15 -02:00"


def test_trailing_colon_delimiter_after_valid_offset():
    parsed = parse_timestamp("2026-05-09T14:28+02:00: deploy started")
    assert parsed is not None
    assert parsed.normalized == datetime(2026, 5, 9, 12, 28, tzinfo=timezone.utc)
    assert parsed.inferred is False
    assert parsed.original_text == "2026-05-09T14:28+02:00"


def test_invalid_offsets_and_malformed_zones_surface_ambiguity():
    # Regression PM-007: invalid offsets/zones must never fall through to confident UTC.
    cases = [
        "2026-05-09T14:28+25:00",
        "2026-05-09T14:28:31+25:00",
        "2026-05-09T14:28:31-24:00",
        "2026-05-09T14:28:31+02:99",
        "2026-05-09T14:28+02:60",
        "2026-05-09T14:28+02",
        "2026-05-09T14:28+2:00",
        "2026-05-09T14:28:31EST",
        "2026-05-09T14:28:31ZZ",
        "2026-05-09T14:28+bad",
        "2026-05-09 14:28 +25:00",
    ]
    for token in cases:
        parsed = parse_timestamp(f"{token} deploy started")
        assert parsed is not None, f"expected uncertain timestamp for {token}"
        assert parsed.normalized is None, f"must not normalize invalid zone {token}"
        assert parsed.inferred is True, f"must mark {token} uncertain/inferred"
        assert parsed.original_text == token


def test_invalid_calendar_time_returns_none_without_falling_back():
    assert parse_timestamp("2026-05-09T14:28:99+02:00 invalid seconds") is None
    assert parse_timestamp("2026-02-31T14:28+02:00 invalid date") is None


def test_minute_precision_without_seconds():
    parsed = parse_timestamp("2026-05-09 14:28 something happened")
    assert parsed is not None
    assert parsed.normalized == datetime(2026, 5, 9, 14, 28, tzinfo=timezone.utc)
    assert parsed.inferred is False
    assert parsed.original_text == "2026-05-09 14:28"


def test_fractional_seconds_with_offset_converts_to_utc():
    # Regression: fractional seconds must not stop the tz offset from applying.
    parsed = parse_timestamp("2026-05-09T14:28:31.250+02:00 deploy started")
    assert parsed is not None
    assert parsed.normalized == datetime(2026, 5, 9, 12, 28, 31, tzinfo=timezone.utc)
    assert parsed.inferred is False
    assert parsed.original_text == "2026-05-09T14:28:31.250+02:00"

    neg = parse_timestamp("2026-05-09T14:28:31.250-04:00 rollback finished")
    assert neg is not None
    assert neg.normalized == datetime(2026, 5, 9, 18, 28, 31, tzinfo=timezone.utc)
    assert neg.inferred is False
    assert neg.original_text == "2026-05-09T14:28:31.250-04:00"


def test_fractional_seconds_utc_is_truncated_to_seconds():
    parsed = parse_timestamp("2026-05-09T14:28:31.250Z api 500")
    assert parsed is not None
    assert parsed.normalized == datetime(2026, 5, 9, 14, 28, 31, tzinfo=timezone.utc)


def test_time_only_is_inferred_and_unnormalized():
    parsed = parse_timestamp("14:32 api 500s spike")
    assert parsed is not None
    assert parsed.normalized is None
    assert parsed.inferred is True
    assert parsed.original_text == "14:32"


def test_bracketed_time_only_keeps_brackets_in_original_text():
    # Regression: original_text must include the brackets so a downstream
    # consumer can strip the verbatim prefix from the cited line.
    parsed = parse_timestamp("[14:40] dashboards went red")
    assert parsed is not None
    assert parsed.original_text == "[14:40]"
    assert parsed.inferred is True


def test_relative_phrasing_is_inferred():
    parsed = parse_timestamp("~5 min later the errors cleared")
    assert parsed is not None
    assert parsed.normalized is None
    assert parsed.inferred is True


def test_line_without_timestamp_returns_none():
    assert parse_timestamp("the on-call engineer paged the team") is None
    assert parse_timestamp("") is None
