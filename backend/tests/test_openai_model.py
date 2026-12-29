from __future__ import annotations

import io
import json
import time
from email.utils import formatdate

import pytest

from postmortem.evidence import EvidenceStore
from postmortem.investigation import (
    ErrorCode,
    Failed,
    Hypothesis,
    InvestigationTools,
    Limits,
    Trajectory,
    investigate,
)
from postmortem.investigation import openai_model
from postmortem.investigation.openai_model import OpenAIModel

from ._fake_provider import Http, error, reply

LOG = b"""\
2026-05-09T14:00:00Z INFO  checkout started
2026-05-09T14:00:01Z ERROR payment failed
"""
SEARCH = (
    "lines_search",
    {"pattern": "ERROR", "source": None, "start": None, "end": None, "cursor": None},
)
FETCH = ("lines_fetch", {"source": "api.log", "first": 1, "last": 1, "cursor": None})
MISSING = ("lines_fetch", {"source": "api.log", "first": 9, "last": 9, "cursor": None})
PROPOSE = (
    "hypothesis_propose",
    {
        "component": "api",
        "fault_category": "code_defect",
        "onset_time": "2026-05-09T14:00:01Z",
        "statement": "The call fails.",
        "cited_lines": [{"source": "api.log", "line": 2}],
    },
)


@pytest.fixture
def waits() -> list[float]:
    """The seconds of each wait before a retry. No test really waits."""
    return []


@pytest.fixture
def run(tmp_path, provider, waits):
    """Run an Investigation on the prepared replies of the fake provider."""
    with EvidenceStore(tmp_path / "store") as store:
        store.ingest("api.log", io.BytesIO(LOG))
        tools = InvestigationTools(store, components=["api", "db"])

        def run(
            *replies, model="gpt-6-luna", api_key="test-key", limits=Limits()
        ) -> Trajectory:
            provider.replies = list(replies)
            client = OpenAIModel(provider.base_url, api_key, model)
            return investigate(client, tools, limits, sleep=waits.append)

        yield run


def test_the_request_has_strict_tools_and_automatic_tool_choice(run, provider):
    run(reply(PROPOSE))

    (request,) = provider.requests
    assert request["path"] == "/v1/chat/completions"
    assert request["headers"]["authorization"] == "Bearer test-key"
    assert request["model"] == "gpt-6-luna"
    assert request["tool_choice"] == "auto"
    functions = [tool["function"] for tool in request["tools"]]
    assert [each["name"] for each in functions] == [
        "lines_search",
        "lines_fetch",
        "hypothesis_propose",
    ]
    for each in functions:
        assert each["strict"] is True
        schema = each["parameters"]
        assert schema["additionalProperties"] is False
        assert sorted(schema["required"]) == sorted(schema["properties"])


@pytest.mark.parametrize(("model", "effort"), [("gpt-6-luna", "none"), ("gpt-4o-mini", None)])
def test_the_reasoning_effort_is_sent_only_for_a_model_that_needs_it(run, provider, model, effort):
    run(reply(PROPOSE), model=model)

    assert provider.requests[0].get("reasoning_effort") == effort


def test_evidence_text_reaches_the_model_only_inside_tool_output(run, provider):
    run(reply(SEARCH), reply(FETCH), reply(PROPOSE))

    messages = provider.requests[-1]["messages"]
    with_evidence = [
        message["role"]
        for message in messages
        if "payment failed" in json.dumps(message) or "checkout started" in json.dumps(message)
    ]
    assert with_evidence == ["tool", "tool"]
    assert "payment failed" not in json.dumps(provider.requests[-1]["tools"])


def test_each_request_adds_to_the_last_one_so_that_the_cache_can_serve_it(run, provider):
    run(reply(SEARCH, FETCH, text="Look."), reply(MISSING), reply(PROPOSE))

    first, second, third = provider.requests
    assert [message["role"] for message in first["messages"]] == ["system", "user"]
    assert third["messages"][: len(second["messages"])] == second["messages"]
    assert second["messages"][:2] == first["messages"]
    assert first["tools"] == second["tools"] == third["tools"]

    assistant, search, fetch = second["messages"][2:]
    assert (assistant["role"], assistant["content"]) == ("assistant", "Look.")
    functions = [call["function"] for call in assistant["tool_calls"]]
    calls = [(each["name"], json.loads(each["arguments"])) for each in functions]
    assert calls == [SEARCH, FETCH]
    assert [call["id"] for call in assistant["tool_calls"]] == [
        search["tool_call_id"],
        fetch["tool_call_id"],
    ]
    assert "ERROR payment failed" in search["content"]
    assert "checkout started" in fetch["content"]
    ids = [m["tool_call_id"] for m in third["messages"] if m["role"] == "tool"]
    assert len(set(ids)) == 3


def test_the_model_can_see_that_a_tool_call_failed(run, provider):
    run(reply(MISSING), reply(PROPOSE))

    assert provider.requests[-1]["messages"][-1]["content"].startswith("Error: ")


def test_each_model_call_has_one_record(run, provider):
    provider.delay_s = 0.1
    trajectory = run(
        reply(SEARCH, prompt=1000, written=900, completion=50),
        reply(PROPOSE, prompt=2000, cached=900, written=1000, completion=100),
    )

    first, second = trajectory.model_calls
    assert 0.1 <= first.latency_s <= trajectory.duration_s
    assert second.model_dump(exclude={"latency_s"}, mode="json") == {
        "model": "small-model-2026-12-01",
        "attempt": 1,
        "input_tokens": 2000,
        "cached_tokens": 900,
        "cache_write_tokens": 1000,
        "output_tokens": 100,
        "stop_reason": "tool_calls",
        "cost_usd": "0.000194",
        "error_code": None,
        "error_message": "",
    }


@pytest.mark.parametrize(
    ("prompt", "cost"),
    # By hand. At the limit: 272,000 at 0.10 and 1,000 at 0.50 for each million. Above it, the
    # provider bills the full request at 2 times the input price and 1.5 times the output price.
    [(272_000, "0.0277"), (300_000, "0.06075")],
)
def test_a_long_prompt_has_the_higher_price(run, prompt, cost):
    (call,) = run(reply(PROPOSE, prompt=prompt, completion=1000)).model_calls

    assert str(call.cost_usd) == cost


def test_an_endpoint_that_reports_no_cache_details_has_zero_cached_tokens(run):
    answer = reply(PROPOSE, prompt=1000, completion=50)
    del answer["usage"]["prompt_tokens_details"]

    (call,) = run(answer).model_calls

    assert (call.input_tokens, call.cached_tokens, call.cache_write_tokens) == (1000, 0, 0)


def test_a_reply_with_no_stop_reason_is_still_a_turn(run):
    answer = reply(PROPOSE)
    answer["choices"][0]["finish_reason"] = None

    assert run(answer).model_calls[0].stop_reason == "unknown"


def test_a_refusal_is_the_text_of_the_turn(run):
    answer = reply()
    answer["choices"][0]["message"]["refusal"] = "I cannot help."

    assert run(answer).steps[0].turn.text == "I cannot help."


def errors(trajectory: Trajectory) -> list[tuple[int, str | None]]:
    """The attempt number and the error code of each model call."""
    return [(call.attempt, call.error_code) for call in trajectory.model_calls]


def test_a_rate_limit_is_retried_after_the_time_that_the_provider_sends(run, provider, waits):
    trajectory = run(
        reply(SEARCH), Http(429, error("Slow down."), {"Retry-After": "7"}), reply(PROPOSE)
    )

    assert waits == [7]
    assert isinstance(trajectory.result, Hypothesis)
    assert [len(step.turn.model_calls) for step in trajectory.steps] == [1, 2]
    assert errors(trajectory) == [(1, None), (1, ErrorCode.RATE_LIMITED), (2, None)]
    failed = trajectory.model_calls[1]
    assert (failed.error_message, failed.input_tokens, failed.cost_usd) == (
        "Error code: 429 - Slow down.", 0, 0
    )
    _, second, third = provider.requests
    # The model must not see the error: the retry is the same request.
    assert third["messages"] == second["messages"]


@pytest.mark.parametrize(
    ("headers", "wait_s"),
    [
        ({"Retry-After-Ms": "1500", "Retry-After": "9"}, 1.5),
        ({"Retry-After": "0.25"}, 0.25),
        # With no usable time, the first wait is between 1 s and 2 s.
        ({}, pytest.approx(1.5, abs=0.5)),
        ({"Retry-After": "0"}, pytest.approx(1.5, abs=0.5)),
        ({"Retry-After": "nan"}, pytest.approx(1.5, abs=0.5)),
        ({"Retry-After": "soon"}, pytest.approx(1.5, abs=0.5)),
        ({"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}, pytest.approx(1.5, abs=0.5)),
        # Windows cannot convert a local time before 1970.
        ({"Retry-After": "Thu, 01 Jan 1960 00:00:00"}, pytest.approx(1.5, abs=0.5)),
    ],
    ids=["ms", "seconds", "absent", "zero", "nan", "text", "past", "before 1970"],
)
def test_the_wait_follows_the_retry_time_of_the_provider(run, waits, headers, wait_s):
    run(Http(429, error("Slow down."), headers), reply(PROPOSE))

    assert waits == [wait_s]


def test_the_retry_time_can_be_a_date(run, waits):
    date = formatdate(time.time() + 100, usegmt=True)

    run(Http(429, error("Slow down."), {"Retry-After": date}), reply(PROPOSE))

    assert waits == [pytest.approx(100, abs=20)]


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (Http(200, reply(PROPOSE), delay_s=0.6), ErrorCode.TIMEOUT),
        (Http(200, reply(PROPOSE), blanks=20), ErrorCode.TIMEOUT),
        (Http(408, error("Too slow.")), ErrorCode.TIMEOUT),
        (Http(0, ""), ErrorCode.CONNECTION_FAILED),
        (Http(200, reply(PROPOSE), missing=10), ErrorCode.CONNECTION_FAILED),
        (Http(500, error("Internal error.")), ErrorCode.PROVIDER_ERROR),
        (Http(503, "<html>Unavailable</html>"), ErrorCode.PROVIDER_ERROR),
    ],
    ids=["no data", "slow data", "408", "no response", "cut response", "500", "503"],
)
def test_a_temporary_failure_is_retried_with_backoff(run, waits, monkeypatch, failure, code):
    monkeypatch.setattr(openai_model, "_TIMEOUT_S", 0.3)

    trajectory = run(failure, failure, failure, reply(PROPOSE))

    assert isinstance(trajectory.result, Hypothesis)
    assert errors(trajectory) == [(1, code), (2, code), (3, code), (4, None)]
    assert all(call.error_message for call in trajectory.model_calls[:3])
    first, second, third = waits
    assert 1 <= first <= 2 <= second <= 4 <= third <= 8


def without(key: str) -> dict:
    return {**reply(PROPOSE), key: None}


@pytest.mark.parametrize(
    "answer",
    [
        Http(200, "<html>Not an API</html>"),
        Http(200, "[]"),
        without("choices"),
        without("usage"),
        reply(PROPOSE, prompt=10, cached=5000),
        reply(("lines_search", {}), text="\ud83d"),
    ],
    ids=["web page", "list", "no choices", "no usage", "impossible count", "half character"],
)
def test_a_reply_that_is_not_usable_is_retried(run, answer):
    trajectory = run(answer, reply(PROPOSE))

    assert isinstance(trajectory.result, Hypothesis)
    assert errors(trajectory) == [(1, ErrorCode.REPLY_UNUSABLE), (2, None)]


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ({"error": {"message": "Insufficient credits", "code": 402}}, "Insufficient credits"),
        (without("usage"), "no usage"),
    ],
)
def test_a_reply_that_is_not_usable_records_a_clear_reason(run, answer, message):
    assert message in run(answer, reply(PROPOSE)).model_calls[0].error_message


def test_the_api_key_never_reaches_the_trajectory(run, provider):
    trajectory = run(Http(401, error("Wrong key: test-key")))

    assert trajectory.result.code is ErrorCode.REQUEST_REJECTED
    assert "test-key" not in trajectory.model_dump_json()


def test_space_around_the_api_key_is_removed(run, provider):
    run(reply(PROPOSE), api_key=" test-key\r\n")

    assert provider.requests[0]["headers"]["authorization"] == "Bearer test-key"


def test_an_api_key_that_a_header_cannot_hold_is_rejected_and_not_shown():
    with pytest.raises(ValueError, match="POSTMORTEM_LLM_API_KEY") as raised:
        OpenAIModel("http://127.0.0.1/v1", "sk-one\nsk-two", "gpt-6-luna")

    assert "sk-one" not in str(raised.value)


def test_an_output_that_stopped_at_the_token_limit_is_not_an_answer(run, provider):
    # The call looks complete, but the model could have more to say.
    trajectory = run(
        reply(PROPOSE, finish_reason="length", prompt=1000, completion=8000), reply(PROPOSE)
    )

    assert isinstance(trajectory.result, Hypothesis)
    assert errors(trajectory) == [(1, ErrorCode.OUTPUT_TRUNCATED), (2, None)]
    assert len(trajectory.steps) == 1
    truncated = trajectory.model_calls[0]
    # The provider bills a truncated output: 1,000 at 0.10 and 8,000 at 0.50 for each million.
    assert (truncated.stop_reason, str(truncated.cost_usd)) == ("length", "0.0041")
    first, second = provider.requests
    assert second["messages"] == first["messages"]


@pytest.mark.parametrize(
    "arguments",
    ['{"pattern": "ERR', "[]", "", '{"pattern": NaN}', '{"pattern": "\\ud83d"}', "[" * 5000],
    ids=["cut", "list", "empty", "nan", "half character", "deep"],
)
def test_a_malformed_tool_call_returns_a_tool_error_to_the_model(run, provider, arguments):
    trajectory = run(reply(SEARCH, ("lines_search", arguments)), reply(PROPOSE))

    assert isinstance(trajectory.result, Hypothesis)
    assert errors(trajectory) == [(1, None), (1, None)]
    good, bad = trajectory.steps[0].results
    assert (good.is_error, bad.is_error) == (False, True)
    *_, assistant, _, tool = provider.requests[1]["messages"]
    assert tool["content"].startswith("Error: The arguments are not a JSON object")
    assert "Valid input: " in tool["content"]
    # Some endpoints reject a request whose earlier tool calls are not JSON objects.
    assert json.loads(assistant["tool_calls"][1]["function"]["arguments"]) == {}


def test_the_number_of_malformed_tool_calls_has_a_limit(run, provider):
    trajectory = run(*[reply(("lines_search", "{"))] * 9)

    assert len(provider.requests) == 5
    assert isinstance(trajectory.result, Failed)
    assert trajectory.result.code is ErrorCode.MALFORMED_TOOL_CALLS


def test_a_spent_retry_budget_ends_the_investigation_as_failed(run, provider, waits):
    trajectory = run(reply(SEARCH), *[Http(500, error("Internal error."))] * 9)

    assert trajectory.result == Failed(
        code=ErrorCode.PROVIDER_ERROR,
        reason="The model call failed. Attempts: 5. Last error: Error code: 500 - Internal error.",
    )
    assert len(provider.requests) == 6
    assert len(waits) == 4
    first, last = trajectory.steps
    assert "ERROR payment failed" in first.results[0].text
    assert [call.attempt for call in last.turn.model_calls] == [1, 2, 3, 4, 5]
    assert last.results == ()


@pytest.mark.parametrize(
    ("status", "code_of_provider", "code"),
    [
        (400, "context_length_exceeded", ErrorCode.REQUEST_REJECTED),
        (401, "invalid_api_key", ErrorCode.REQUEST_REJECTED),
        (429, "insufficient_quota", ErrorCode.QUOTA_SPENT),
    ],
)
def test_an_error_that_a_retry_cannot_fix_is_not_retried(
    run, provider, waits, status, code_of_provider, code
):
    trajectory = run(Http(status, error("No.", code_of_provider), {"Retry-After": "1"}))

    assert trajectory.result.code is code
    assert (len(provider.requests), waits) == (1, [])


def test_no_wait_goes_past_the_time_limit(run, provider, waits):
    trajectory = run(
        Http(429, error("Slow down."), {"Retry-After": "60"}), limits=Limits(seconds=60)
    )

    assert trajectory.result.code is ErrorCode.RATE_LIMITED
    assert (len(provider.requests), waits) == (1, [])
