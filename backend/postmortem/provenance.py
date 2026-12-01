from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Final

from .llm import LLMClient, LLMResponse

# Role identifiers stored in run diagnostics.
ROLE_INCIDENT_FACTS: Final[str] = "incident_facts"
ROLE_BUILDER: Final[str] = "builder"
ROLE_FALSIFIER: Final[str] = "falsifier"
ROLE_SUPPORT_VERIFIER: Final[str] = "support_verifier"
ROLE_RANKER: Final[str] = "ranker"

# Provider output caps guard against runaway generation. Leave room for valid
# structured output because truncation can force a repair or fail a run.
ROLE_OUTPUT_TOKEN_CAPS: Final[dict[str, int]] = {
    # Impact-claim lists on evidence-heavy incidents can be long; no repair path, so
    # keep well clear of any realistic output.
    ROLE_INCIDENT_FACTS: 2048,
    # The builder emits the largest, most variable output (multiple ranked
    # hypotheses with split supporting/contradicting evidence).
    ROLE_BUILDER: 4096,
    ROLE_FALSIFIER: 2048,
    ROLE_SUPPORT_VERIFIER: 1024,
    "judge": 2048,
    "incident_judge": 2048,
}


def output_token_cap_for(role: str) -> int | None:
    """The provider-side ``max_tokens`` cap for a role, or None when uncapped."""
    cap = ROLE_OUTPUT_TOKEN_CAPS.get(role)
    return cap if cap and cap > 0 else None


# The falsifier sees all run artifacts, even when the builder used a retrieval subset.
FALSIFICATION_RETRIEVAL_STRATEGY: Final[str] = "falsification-all-artifacts-1"

# Support verification consumes cited chunks from the previous role. Record them so an
# empty input is distinguishable from a negative judgment.
SUPPORT_INPUT_STRATEGY: Final[str] = "support-verified-citations-1"

# On retry, replace only provenance owned by the stage being rerun.
STAGE2_ROLES: Final[frozenset[str]] = frozenset({ROLE_INCIDENT_FACTS})
STAGE3_ROLES: Final[frozenset[str]] = frozenset(
    {ROLE_BUILDER, ROLE_FALSIFIER, ROLE_SUPPORT_VERIFIER, ROLE_RANKER}
)


def content_hash(*parts: str) -> str:
    """A stable digest of prompt/response text for reproducibility."""
    digest = hashlib.sha256()
    for index, part in enumerate(parts):
        if index:
            digest.update(b"\x00")
        digest.update(part.encode("utf-8"))
    return digest.hexdigest()


@dataclass(frozen=True)
class CapturedModelCall:
    """One model completion's reproducibility metadata, captured in flight."""

    model_identity: str
    input_hash: str
    output_hash: str
    usage: dict | None


class RecordingLLMClient:
    """Buffer completion metadata until its role's records can be persisted. Store
    content hashes in place of raw prompts and responses.
    """

    def __init__(self, inner: LLMClient) -> None:
        self._inner = inner
        self._buffer: list[CapturedModelCall] = []

    @property
    def label(self) -> str:
        return self._inner.label

    def complete(
        self, *, system: str, user: str, max_output_tokens: int | None = None
    ) -> LLMResponse:
        response = self._inner.complete(
            system=system, user=user, max_output_tokens=max_output_tokens
        )
        self._buffer.append(
            CapturedModelCall(
                model_identity=self._inner.label,
                input_hash=content_hash(system, user),
                output_hash=content_hash(response.text),
                usage=response.usage,
            )
        )
        return response

    def drain(self) -> list[CapturedModelCall]:
        """Return and clear captures at the role boundary. Deterministic roles yield an empty list."""
        captures = self._buffer
        self._buffer = []
        return captures
