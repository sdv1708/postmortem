from __future__ import annotations

import io
import json

import pytest

from postmortem.evidence import EvidenceStore
from postmortem.investigation import InvestigationTools, ModelCallError, Trajectory, investigate
from postmortem.investigation import openai_model
from postmortem.investigation.openai_model import OpenAIModel

from ._fake_provider import reply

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
def run(tmp_path, provider):
    """Run an Investigation on the prepared replies of the fake provider."""
    with EvidenceStore(tmp_path / "store") as store:
        store.ingest("api.log", io.BytesIO(LOG))
        tools = InvestigationTools(store, components=["api", "db"])

        def run(*replies, model: str = "gpt-6-luna") -> Trajectory:
            provider.replies = list(replies)
            return investigate(OpenAIModel(provider.base_url, "test-key", model), tools)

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
    }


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


def test_a_provider_error_is_not_retried_without_a_record(run, provider):
    error = {"error": {"message": "Slow down.", "type": "rate_limit_error"}}

    with pytest.raises(ModelCallError, match="Slow down."):
        run((429, error), reply(PROPOSE))

    assert len(provider.requests) == 1


def test_a_provider_that_sends_no_data_times_out(run, provider, monkeypatch):
    monkeypatch.setattr(openai_model, "_TIMEOUT_S", 0.1)
    provider.delay_s = 0.5

    with pytest.raises(ModelCallError, match="timed out"):
        run(reply(PROPOSE))


def without(key: str) -> dict:
    return {**reply(PROPOSE), key: None}


@pytest.mark.parametrize(
    "answer",
    [
        (200, "<html>Not an API</html>"),
        reply(("lines_search", '{"pattern": "ERR'), finish_reason="length"),
        reply(("lines_search", "[]")),
        without("choices"),
        without("usage"),
        reply(PROPOSE, prompt=10, cached=5000),
    ],
    ids=["web page", "cut arguments", "list", "no choices", "no usage", "impossible count"],
)
def test_a_reply_that_is_not_usable_raises_a_model_call_error(run, answer):
    with pytest.raises(ModelCallError, match="not usable"):
        run(answer)
