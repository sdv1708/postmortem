"""The model client for each endpoint that accepts the Chat Completions format (ADR 0048)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator, Sequence
from typing import Any
from urllib.parse import urlsplit

from openai import OpenAI, OpenAIError, omit

from .model_client import ModelCallError, StaticPrefix
from .model_table import load_model_entry
from .records import ModelCall, ModelTurn, Step, ToolCall

# The loop cannot stop a call that is in progress. This is the longest wait for data.
_TIMEOUT_S = 60
_MAX_OUTPUT_TOKENS = 8_000
# Some endpoints reject a request with no user message.
_START = "Start the Investigation."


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
            completion = self._client.chat.completions.create(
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
            )
        except (OpenAIError, ValueError) as error:
            raise ModelCallError(f"The model call failed: {error}") from error
        latency_s = round(time.monotonic() - started, 3)
        try:
            return self._turn(completion, latency_s)
        except (AttributeError, LookupError, RecursionError, TypeError, ValueError) as error:
            raise ModelCallError(f"The model reply is not usable: {error}") from error

    def _turn(self, completion: Any, latency_s: float) -> ModelTurn:
        choice, usage = completion.choices[0], completion.usage
        details = usage.prompt_tokens_details
        tokens = {
            "input_tokens": usage.prompt_tokens,
            "cached_tokens": (details and details.cached_tokens) or 0,
            "cache_write_tokens": (details and details.cache_write_tokens) or 0,
            "output_tokens": usage.completion_tokens,
        }
        call = ModelCall(
            model=completion.model or self._model,
            attempt=1,
            latency_s=latency_s,
            **tokens,
            stop_reason=choice.finish_reason or "unknown",
            cost_usd=self._entry.usd_per_million_tokens.cost_usd(**tokens),
        )
        return ModelTurn(
            text=choice.message.content or choice.message.refusal or "",
            tool_calls=tuple(
                ToolCall(name=each.function.name, input=json.loads(each.function.arguments))
                for each in choice.message.tool_calls or ()
            ),
            model_calls=(call,),
        )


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
                        "arguments": json.dumps(call.input, ensure_ascii=False),
                    },
                }
                for call_id, call in zip(ids, step.turn.tool_calls)
            ],
        }
        for call_id, result in zip(ids, step.results):
            text = f"Error: {result.text}" if result.is_error else result.text
            yield {"role": "tool", "tool_call_id": call_id, "content": text}
