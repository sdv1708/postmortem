from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, Protocol, runtime_checkable

logger = logging.getLogger("postmortem.llm")


def _is_reasoning_model(model: str) -> bool:
    """Identify model IDs that need max_completion_tokens and the default temperature."""
    name = model.rsplit("/", 1)[-1].lower()
    return name.startswith("gpt-5") or name.startswith("o1") or name.startswith("o3")


class LLMError(RuntimeError):
    """A transport/protocol failure talking to the model provider."""


@dataclass(frozen=True)
class LLMResponse:
    """The text a model returned plus optional usage for observability."""

    text: str
    usage: dict | None = None


@runtime_checkable
class LLMClient(Protocol):
    """Return a model completion and any provider-reported usage."""

    @property
    def label(self) -> str: ...

    def complete(
        self, *, system: str, user: str, max_output_tokens: int | None = None
    ) -> LLMResponse: ...


class FakeLLMClient:
    """Deterministic replay client for tests."""

    def __init__(
        self,
        responses: list[str] | Callable[[str, str], str],
        *,
        label: str = "fake",
        usage: dict | None = None,
    ) -> None:
        self._responses = responses
        self._label = label
        self._usage = usage
        self._cursor = 0
        self.calls: list[tuple[str, str]] = []

    @property
    def label(self) -> str:
        return self._label

    def complete(
        self, *, system: str, user: str, max_output_tokens: int | None = None
    ) -> LLMResponse:
        # The fake records prompts for assertions; the output cap is a live-provider
        # concern only, so it is accepted for interface parity and ignored here.
        self.calls.append((system, user))
        logger.debug("fake_llm_completion label=%s call=%s", self._label, len(self.calls))
        if callable(self._responses):
            return LLMResponse(text=self._responses(system, user), usage=self._usage)
        if self._cursor >= len(self._responses):
            raise LLMError("FakeLLMClient exhausted its seeded responses")
        text = self._responses[self._cursor]
        self._cursor += 1
        return LLMResponse(text=text, usage=self._usage)


class OfflineLLMClient:
    """Return empty structured output when no provider is configured. Timestamp extraction still runs."""

    @property
    def label(self) -> str:
        return "offline"

    def complete(
        self, *, system: str, user: str, max_output_tokens: int | None = None
    ) -> LLMResponse:
        logger.info("offline_llm_completion")
        return LLMResponse(text=json.dumps({}))


class OpenAICompatibleLLMClient:
    """Provider-agnostic client for any OpenAI-compatible chat endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 60.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        parsed_url = urllib.parse.urlsplit(self._base_url)
        if parsed_url.scheme not in {"http", "https"}:
            raise ValueError(
                f"unsupported LLM base URL scheme {parsed_url.scheme!r} for {base_url!r}"
            )
        self._provider = parsed_url.netloc or self._base_url
        self._api_key = api_key
        self._model = model
        self._timeout = timeout

    @property
    def label(self) -> str:
        return f"openai-compatible:{self._provider}:{self._model}"

    def complete(
        self, *, system: str, user: str, max_output_tokens: int | None = None
    ) -> LLMResponse:
        logger.info(
            "llm_request_started provider=%s model=%s",
            self._provider,
            self._model,
        )
        reasoning_model = _is_reasoning_model(self._model)
        payload: dict = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            # Compatible providers constrain responses to JSON. All responses still
            # undergo local validation.
            "response_format": {"type": "json_object"},
        }
        # Reasoning models accept only their default temperature.
        if not reasoning_model:
            payload["temperature"] = 0.2
        # Reasoning models use max_completion_tokens. Older chat models accept
        # max_tokens.
        if max_output_tokens and max_output_tokens > 0:
            token_param = "max_completion_tokens" if reasoning_model else "max_tokens"
            payload[token_param] = max_output_tokens
        request = urllib.request.Request(
            f"{self._base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:  # non-2xx
            raise LLMError(f"provider returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise LLMError(f"provider request failed: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise LLMError(f"provider returned non-JSON envelope: {exc}") from exc

        try:
            text = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("provider envelope missing completion text") from exc
        logger.info(
            "llm_request_completed provider=%s model=%s usage_keys=%s",
            self._provider,
            self._model,
            ",".join(sorted(body.get("usage", {}).keys())) if body.get("usage") else "none",
        )
        return LLMResponse(text=text, usage=body.get("usage"))


def build_llm_client(settings) -> LLMClient:
    """Use the offline client when no provider key is configured."""
    if settings.llm_api_key:
        return OpenAICompatibleLLMClient(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            model=settings.llm_model,
        )
    logger.warning(
        "No POSTMORTEM_LLM_API_KEY configured; RCA generation will produce no "
        "hypotheses. Set base url, key, and model to enable a real provider."
    )
    return OfflineLLMClient()
