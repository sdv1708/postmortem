from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Final, Literal, Mapping, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .llm import LLMClient
from .provenance import ROLE_SUPPORT_VERIFIER, output_token_cap_for

CITATION_VERIFIER_VERSION: Final[str] = "citation-integrity-1"
CLAIM_SUPPORT_VERIFIER_VERSION: Final[str] = "claim-support-1"
CLAIM_SUPPORT_PROMPT_VERSION: Final[str] = "claim-support-prompt-1"
CLAIM_SUPPORT_SCHEMA_VERSION: Final[str] = "claim-support-output-1"


class CitationIntegrityStatus(str, Enum):
    """Result of checking an artifact, an inclusive line range and the exact stored snippet."""

    VERIFIED = "verified"
    ARTIFACT_MISSING = "artifact_missing"
    LINE_RANGE_INVALID = "line_range_invalid"
    SNIPPET_MISMATCH = "snippet_mismatch"

    @property
    def ok(self) -> bool:
        return self is CitationIntegrityStatus.VERIFIED


@dataclass(frozen=True)
class CitationTarget:
    """Immutable source address and snippet. Line numbers are one-based and inclusive."""

    artifact_id: str
    line_start: int
    line_end: int
    snippet: str


class CitationVerifier(Protocol):
    """Check a citation against the canonical artifact bodies in scope."""

    @property
    def version(self) -> str: ...

    def verify(
        self, target: CitationTarget, artifact_bodies: Mapping[str, str]
    ) -> CitationIntegrityStatus: ...


class DeterministicCitationIntegrityVerifier:
    """Check artifact existence, line bounds and exact snippet text, in that order."""

    version: Final[str] = CITATION_VERIFIER_VERSION

    def verify(
        self, target: CitationTarget, artifact_bodies: Mapping[str, str]
    ) -> CitationIntegrityStatus:
        body = artifact_bodies.get(target.artifact_id)
        if body is None:
            return CitationIntegrityStatus.ARTIFACT_MISSING
        lines = body.split("\n")
        if (
            target.line_start < 1
            or target.line_end < target.line_start
            or target.line_end > len(lines)
        ):
            return CitationIntegrityStatus.LINE_RANGE_INVALID
        expected = "\n".join(lines[target.line_start - 1 : target.line_end])
        if expected != target.snippet:
            return CitationIntegrityStatus.SNIPPET_MISMATCH
        return CitationIntegrityStatus.VERIFIED


# Semantic verification judges how well the cited snippets support a claim. Partial
# and unsupported judgments are retained for review.


class ClaimSupportStatus(str, Enum):
    """How well the cited evidence supports a Major Claim."""

    SUPPORTED = "supported"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class ClaimToVerify:
    """A claim and the exact stored source snippets used to judge its support."""

    claim_text: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class ClaimSupportJudgment:
    status: ClaimSupportStatus
    rationale: str


class ClaimSupportVerifier(Protocol):
    """Judge how well the cited evidence supports a claim."""

    @property
    def version(self) -> str: ...

    def verify(self, claim: ClaimToVerify) -> ClaimSupportJudgment: ...


class ClaimSupportOutput(BaseModel):
    """Strict structured output contract for the claim-support pass."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["supported", "partial", "unsupported"]
    rationale: str = Field(min_length=1)


_CLAIM_SUPPORT_SYSTEM_PROMPT = """\
You are a skeptical incident reviewer judging whether cited evidence supports a
claim. You are not writing prose; you are auditing support.

Rules:
- Output ONLY a single JSON object. No prose, no markdown fences.
- Judge ONLY the evidence snippets provided. Do not use outside knowledge and do
  not invent facts beyond the snippets.
- "supported": the snippets clearly and directly establish the claim.
- "partial": the snippets are related and consistent but do not fully establish
  the claim (e.g. correlation without causation, or only part of the claim).
- "unsupported": the snippets do not establish the claim, or contradict it.
- Always include a one-sentence rationale grounded in the snippets.

The JSON object must match this shape:
{"status": "supported|partial|unsupported", "rationale": "one sentence"}
"""


def build_claim_support_prompt(claim: ClaimToVerify) -> tuple[str, str]:
    """Assemble the (system, user) prompt judging one claim against its evidence."""
    if claim.evidence:
        evidence = "\n".join(
            f"[{index}] {snippet}" for index, snippet in enumerate(claim.evidence, start=1)
        )
    else:
        evidence = "(no evidence was cited)"
    user = (
        f"CLAIM:\n{claim.claim_text}\n\n"
        f"CITED EVIDENCE:\n{evidence}\n\n"
        "Judge how well the cited evidence supports the claim and return the JSON "
        "object described in the system message."
    )
    return _CLAIM_SUPPORT_SYSTEM_PROMPT, user


class LLMClaimSupportVerifier:
    """Validate the model's support judgment before storing it. A malformed response
    fails the stage.
    """

    version: Final[str] = CLAIM_SUPPORT_VERIFIER_VERSION

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    def verify(self, claim: ClaimToVerify) -> ClaimSupportJudgment:
        system, user = build_claim_support_prompt(claim)
        response = self._llm.complete(
            system=system, user=user, max_output_tokens=output_token_cap_for(ROLE_SUPPORT_VERIFIER)
        )
        try:
            output = ClaimSupportOutput.model_validate_json(response.text)
        except ValidationError as exc:
            raise ValueError(f"claim support output failed schema validation: {exc}") from exc
        return ClaimSupportJudgment(
            status=ClaimSupportStatus(output.status),
            rationale=output.rationale,
        )
