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
# A JSON reply can follow a prompt of 800,000 tokens, and no data arrives before it is complete.
_JSON_TIMEOUT_S = 300
_MAX_OUTPUT_TOKENS = 8_000
# Some endpoints reject a request with no user message.
_START = "Start the Investigation."
_ERROR_CHARS = 500


class OpenAIModel:
    def __init__(self, base_url: str, api_key: str | None, model: str) -> None:
        # The key goes into a header, so an unsupported scheme must fail before a request.
        if urlsplit(base_url).scheme not in {"http", "https"}:
            raise ValueError(f"The base URL {base_url!r} does not start with http:// or https://.")
        self._api_key = (api_key or "").strip()
        if not self._api_key:
            raise ValueError("No API key is set. Set POSTMORTEM_LLM_API_KEY.")
        if not (self._api_key.isascii() and self._api_key.isprintable()):
            raise ValueError("POSTMORTEM_LLM_API_KEY has a character that a header cannot hold.")
        self._model = model
        self._entry = load_model_entry(model)
        # A retry inside the package would have no record.
        self._client = OpenAI(base_url=base_url, api_key=self._api_key, max_retries=0)

    def next_turn(self, prefix: StaticPrefix, steps: Sequence[Step]) -> ModelTurn:
        tools = [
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
        ]
        return self._attempt(
            messages=list(_messages(prefix, steps)),
            tools=tools,
            tool_choice="auto",
            max_completion_tokens=_MAX_OUTPUT_TOKENS,
        )

    def json_reply(self, system: str, user: str, max_output_tokens: int | None) -> ModelTurn:
        """Make one attempt at a JSON reply with no tools. The text can stop at the token limit."""
        return self._attempt(
            timeout_s=_JSON_TIMEOUT_S,
            accept_truncated=True,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
            max_completion_tokens=max_output_tokens or _MAX_OUTPUT_TOKENS,
        )

    def _attempt(
        self, *, timeout_s: float | None = None, accept_truncated: bool = False, **request: Any
    ) -> ModelTurn:
        started = time.monotonic()
        try:
            body = self._send(request, started, timeout_s or _TIMEOUT_S)
        except (OpenAIError, httpx2.HTTPError, ValueError) as error:
            call = ModelCall(model=self._model, latency_s=_since(started))
            if isinstance(error, APIStatusError):
                message, retry_after_s = error, _retry_after_s(error.response.headers)
            else:
                message, retry_after_s = error.__cause__ or error, None
            raise self._error(call, _error_code(error), message, retry_after_s) from error
        return self._read(body, _since(started), accept_truncated)

    def _send(self, request: dict[str, Any], started: float, timeout_s: float) -> bytes:
        with self._client.chat.completions.with_streaming_response.create(
            model=self._model,
            reasoning_effort=self._entry.reasoning_effort or omit,
            timeout=timeout_s,
            **request,
        ) as response:
            body = bytearray()
            # Some providers send blank characters until the reply is ready. The timeout of the
            # package starts again at each one.
            for data in response.iter_bytes():
                body += data
                if time.monotonic() - started > timeout_s:
                    raise httpx2.ReadTimeout(f"The reply took more than {timeout_s} s.")
        return bytes(body)

    def _read(self, body: bytes, latency_s: float, accept_truncated: bool) -> ModelTurn:
        """Return the turn of a reply. The record keeps the usage also if the reply has no turn."""
        call = ModelCall(model=self._model, latency_s=latency_s)
        try:
            completion = ChatCompletion.construct(**from_json(body))
            if completion.usage is None:
                # Some endpoints send an error with the status 200.
                problem = getattr(completion, "error", None)
                raise ValueError(problem or "The reply has no usage, so its cost is not known.")
            choice = completion.choices[0] if completion.choices else None
            call = ModelCall(
                model=completion.model or self._model,
                latency_s=latency_s,
                stop_reason=(choice.finish_reason or "unknown") if choice else None,
                **self._usage(completion.usage),
            )
            if call.stop_reason == "length" and not accept_truncated:
                message = f"The output stopped at a token limit: {call.output_tokens:,} tokens."
                raise self._error(call, ErrorCode.OUTPUT_TRUNCATED, message)
            return ModelTurn(
                text=choice.message.content or choice.message.refusal or "",
                tool_calls=tuple(
                    ToolCall(name=each.function.name, input=_arguments(each.function.arguments))
                    for each in choice.message.tool_calls or ()
                ),
                model_calls=(call,),
            )
        except (AttributeError, LookupError, TypeError, ValueError) as error:
            raise self._error(call, ErrorCode.REPLY_UNUSABLE, error) from error

    def _error(
        self,
        call: ModelCall,
        code: ErrorCode,
        message: BaseException | str,
        retry_after_s: float | None = None,
    ) -> ModelCallError:
        # A provider can repeat the key, and it can send half of a UTF-16 pair, which a file
        # cannot hold.
        text = (str(message) or repr(message)).replace(self._api_key, "[API key]")
        text = text.encode("utf-8", "replace").decode()
        if len(text) > _ERROR_CHARS:
            text = f"{text[:_ERROR_CHARS]}..."
        failed = call.model_copy(update={"error_code": code, "error_message": text})
        return ModelCallError(failed, retry_after_s)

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


def _arguments(text: str) -> dict[str, Any] | str:
    """Return the input of a tool call, or the text itself if it is not a JSON object."""
    try:
        value = from_json(text or "", allow_inf_nan=False)
    except ValueError:
        return text or ""
    return value if isinstance(value, dict) else text


def _error_code(error: Exception) -> ErrorCode:
    match error:
        case APITimeoutError() | httpx2.TimeoutException() | APIStatusError(status_code=408):
            return ErrorCode.TIMEOUT
        case APIConnectionError() | httpx2.HTTPError():
            return ErrorCode.CONNECTION_FAILED
        case APIStatusError(code="insufficient_quota"):
            return ErrorCode.QUOTA_SPENT
        case APIStatusError(code="context_length_exceeded"):
            return ErrorCode.INPUT_TOO_LONG
        case APIStatusError(status_code=429):
            return ErrorCode.RATE_LIMITED
        case APIStatusError(status_code=status) if status >= 500:
            return ErrorCode.PROVIDER_ERROR
    return ErrorCode.REQUEST_REJECTED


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
        except (ValueError, OSError, OverflowError):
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
