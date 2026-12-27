"""The model client for each endpoint that accepts the Chat Completions format (ADR 0048)."""

from __future__ import annotations

import json
import math
import time
from collections.abc import Iterator, Mapping, Sequence
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx2
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    OpenAI,
    OpenAIError,
    omit,
)
from openai.types.chat import ChatCompletion
from pydantic_core import from_json

from .model_client import ModelCallError, StaticPrefix
from .model_table import load_model_entry
from .records import ErrorCode, ModelCall, ModelTurn, Step, ToolCall

# The longest wait for data, and the time after which an attempt accepts no more data.
_TIMEOUT_S = 60
_MAX_OUTPUT_TOKENS = 8_000
# Some endpoints reject a request with no user message.
_START = "Start the Investigation."
_ERROR_CHARS = 500


class OpenAIModel:
    def __init__(self, base_url: str, api_key: str | None, model: str) -> None:
        # The key goes into a header, so an unsupported scheme must fail before a request.
        if urlsplit(base_url).scheme not in {"http", "https"}:
            raise ValueError(f"The base URL {base_url!r} does not start with http:// or https://.")
        if not api_key:
            raise ValueError("No API key is set. Set POSTMORTEM_LLM_API_KEY.")
        self._model = model
        self._entry = load_model_entry(model)
        # A retry inside the package would have no record.
        self._client = OpenAI(
            base_url=base_url, api_key=api_key, max_retries=0, timeout=_TIMEOUT_S
        )

    def next_turn(self, prefix: StaticPrefix, steps: Sequence[Step]) -> ModelTurn:
        started = time.monotonic()
        try:
            body = self._send(prefix, steps)
        except (OpenAIError, httpx2.HTTPError, ValueError) as error:
            code, can_retry = _classify(error)
            call = ModelCall(model=self._model, latency_s=_since(started))
            if isinstance(error, APIStatusError):
                message, retry_after_s = error, _retry_after_s(error.response.headers)
            else:
                message, retry_after_s = error.__cause__ or error, None
            raise ModelCallError(
                _failed(call, code, message), can_retry=can_retry, retry_after_s=retry_after_s
            ) from error
        return self._read(body, _since(started))

    def _send(self, prefix: StaticPrefix, steps: Sequence[Step]) -> bytes:
        started = time.monotonic()
        with self._client.chat.completions.with_streaming_response.create(
            model=self._model,
            messages=list(_messages(prefix, steps)),
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "strict": True,
                        "parameters": tool.input_schema,
                    },
                }
                for tool in prefix.tools
            ],
            tool_choice="auto",
            max_completion_tokens=_MAX_OUTPUT_TOKENS,
            reasoning_effort=self._entry.reasoning_effort or omit,
        ) as response:
            body = bytearray()
            # Some providers send blank characters until the reply is ready. The timeout of the
            # package starts again at each one.
            for data in response.iter_bytes():
                body += data
                if time.monotonic() - started > _TIMEOUT_S:
                    raise httpx2.ReadTimeout(f"The reply took more than {_TIMEOUT_S} s.")
        return bytes(body)

    def _read(self, body: bytes, latency_s: float) -> ModelTurn:
        """Return the turn of a reply. The record keeps the usage also if the reply has no turn."""
        call = ModelCall(model=self._model, latency_s=latency_s)
        try:
            completion = ChatCompletion.construct(**from_json(body))
            call = ModelCall(
                model=completion.model or self._model,
                latency_s=latency_s,
                **self._usage(completion.usage),
            )
            choice = completion.choices[0]
            call = call.model_copy(update={"stop_reason": choice.finish_reason or "unknown"})
            if choice.finish_reason != "length":
                return ModelTurn(
                    text=choice.message.content or choice.message.refusal or "",
                    tool_calls=tuple(
                        ToolCall(name=each.function.name, input=_arguments(each.function.arguments))
                        for each in choice.message.tool_calls or ()
                    ),
                    model_calls=(call,),
                )
        except (AttributeError, LookupError, TypeError, ValueError) as error:
            raise ModelCallError(_failed(call, ErrorCode.REPLY_UNUSABLE, error)) from error
        message = f"The output stopped at a token limit, after {call.output_tokens:,} tokens."
        raise ModelCallError(_failed(call, ErrorCode.OUTPUT_TRUNCATED, message))

    def _usage(self, usage: Any) -> dict[str, Any]:
        details = usage.prompt_tokens_details
        tokens = {
            "input_tokens": usage.prompt_tokens,
            "cached_tokens": (details and details.cached_tokens) or 0,
            "cache_write_tokens": (details and details.cache_write_tokens) or 0,
            "output_tokens": usage.completion_tokens,
        }
        return tokens | {"cost_usd": self._entry.usd_per_million_tokens.cost_usd(**tokens)}


def _since(started: float) -> float:
    return round(time.monotonic() - started, 3)


def _failed(call: ModelCall, code: ErrorCode, message: BaseException | str) -> ModelCall:
    # A provider can send half of a UTF-16 pair, which a file cannot hold.
    text = (str(message) or repr(message)).encode("utf-8", "replace").decode()
    if len(text) > _ERROR_CHARS:
        text = f"{text[:_ERROR_CHARS]}..."
    return call.model_copy(update={"error_code": code, "error_message": text})


def _arguments(text: str) -> dict[str, Any] | str:
    """Return the input of a tool call, or the text itself if it is not a JSON object."""
    try:
        value = from_json(text or "", allow_inf_nan=False)
    except ValueError:
        return text or ""
    return value if isinstance(value, dict) else text


def _classify(error: Exception) -> tuple[ErrorCode, bool]:
    """Return the error code, and True if a later attempt can succeed."""
    match error:
        case APITimeoutError() | httpx2.TimeoutException() | APIStatusError(status_code=408):
            return ErrorCode.TIMEOUT, True
        case APIConnectionError() | httpx2.HTTPError():
            return ErrorCode.CONNECTION_FAILED, True
        case APIStatusError(code="insufficient_quota"):
            return ErrorCode.QUOTA_SPENT, False
        case APIStatusError(status_code=429):
            return ErrorCode.RATE_LIMITED, True
        case APIStatusError(status_code=status) if status >= 500:
            return ErrorCode.PROVIDER_ERROR, True
    return ErrorCode.REQUEST_REJECTED, False


def _retry_after_s(headers: Mapping[str, str]) -> float | None:
    """Return the wait that the provider asks for, sent as milliseconds, seconds, or a date."""
    after = headers.get("retry-after", "")
    for read in (
        lambda: float(headers.get("retry-after-ms", "")) / 1000,
        lambda: float(after),
        lambda: parsedate_to_datetime(after).timestamp() - time.time(),
    ):
        try:
            wait_s = read()
        except (ValueError, OverflowError):
            continue
        if 0 < wait_s < math.inf:
            return wait_s
    return None


def _messages(prefix: StaticPrefix, steps: Sequence[Step]) -> Iterator[dict[str, Any]]:
    """Yield the request messages. They only grow with the Steps, so the cache can serve them."""
    yield {"role": "system", "content": prefix.system}
    yield {"role": "user", "content": _START}
    for number, step in enumerate(steps):
        # 9 digits: Mistral endpoints accept only ids of 9 letters or digits.
        ids = [f"{number:05}{index:04}" for index in range(len(step.turn.tool_calls))]
        yield {
            "role": "assistant",
            "content": step.turn.text or None,
            "tool_calls": [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        # Some endpoints reject a history with malformed arguments. The tool
                        # error quotes them.
                        "arguments": "{}"
                        if isinstance(call.input, str)
                        else json.dumps(call.input, ensure_ascii=False),
                    },
                }
                for call_id, call in zip(ids, step.turn.tool_calls)
            ],
        }
        for call_id, result in zip(ids, step.results):
            text = f"Error: {result.text}" if result.is_error else result.text
            yield {"role": "tool", "tool_call_id": call_id, "content": text}
