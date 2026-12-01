from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .llm import LLMClient
from .provenance import ROLE_FALSIFIER, output_token_cap_for
from .rca import RcaEvidenceRef, RcaHypothesis
from .reasoning import append_repair_feedback

logger = logging.getLogger("postmortem.falsification")

# Replay fixtures may include up to two proposed alternatives. Live runs follow their
# configured reasoning budget.
MAX_PROPOSED_HYPOTHESES: Final[int] = 2

FALSIFICATION_PROMPT_VERSION: Final[str] = "falsification-2"
FALSIFIER_VERSION: Final[str] = "llm-falsifier-1"
FALSIFICATION_SCHEMA_VERSION: Final[str] = "falsification-output-1"


# A challenge cites artifact line ranges. The stage resolves the source text before
# storing the counterclaim.


class StrictFalsificationModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FalsificationCounterclaim(StrictFalsificationModel):
    """A factual statement that weakens the hypothesis (a Major Claim)."""

    statement: str = Field(min_length=1)
    evidence: list[RcaEvidenceRef] = Field(default_factory=list)


class HypothesisChallengeOutput(StrictFalsificationModel):
    """Structured counterclaims, gaps, tests and optional alternatives for one hypothesis."""

    challenged_claim: str = Field(min_length=1)
    # Critical challenges contest a failure mechanism. Material challenges limit the
    # role it can play, and minor challenges qualify it.
    severity: Literal["critical", "material", "minor"]
    counterclaims: list[FalsificationCounterclaim] = Field(default_factory=list)
    # Evidence gaps and tests describe follow-up work and carry no factual citations.
    evidence_gaps: list[str] = Field(default_factory=list)
    falsification_tests: list[str] = Field(default_factory=list)
    # Proposed alternatives enter the same citation, support and challenge checks as
    # builder hypotheses.
    proposed_hypotheses: list[RcaHypothesis] = Field(default_factory=list)


@dataclass(frozen=True)
class HypothesisToChallenge:
    """Persisted hypothesis fields and citations available to the falsifier."""

    title: str
    summary: str
    supporting_snippets: tuple[str, ...]
    contradicting_snippets: tuple[str, ...]


_SYSTEM_PROMPT_HEAD = """\
You are a skeptical incident reviewer whose only job is to FALSIFY a candidate
root-cause hypothesis. You are not writing prose and you are not confirming the
hypothesis; you are surfacing what would make a careful engineer doubt it.

Rules:
- Output ONLY a single JSON object. No prose, no markdown fences.
- Challenge exactly the ONE hypothesis provided.
- Search ALL of the evidence below, including lines the hypothesis did not cite,
  for counterevidence the original analysis may have overlooked.
- A "counterclaim" is a FACTUAL statement that weakens the hypothesis. Cite it by
  Artifact id and exact 1-based inclusive line ranges from the EVIDENCE block.
  Never invent artifact ids or line numbers. If you cannot cite a counterclaim,
  still state it — it will be recorded as an explicit assumption, not a fact.
- "evidence_gaps" name information that is MISSING and would help judge the
  hypothesis. "falsification_tests" are concrete investigations that could
  confirm or refute it. Neither asserts a new incident fact, so neither is cited.
- Before asserting any TEMPORAL counterclaim (that one event preceded, followed,
  or coincided with another), VERIFY the ordering against the actual timestamps
  on the cited evidence lines. Only claim "X happened before Y" if the cited
  timestamps genuinely show it. Do not manufacture a challenge by misreading event
  order — a temporal counterclaim whose own citations contradict it is worse than
  no counterclaim.
- Distinguish "a RIVAL cause" from "a different LAYER of the same cause." A
  co-occurring amplifying condition (a retry storm, a traffic surge) does not
  refute the failure mechanism it accompanies — they are parts of one chain, not
  competitors. Attack the hypothesis's CAUSAL ROLE (is it really the mechanism, or
  only a trigger/amplifier?), not the mere existence of another contributor.
- Pick ONE severity for the overall challenge:
  - "critical": if valid, this hypothesis cannot be the failure mechanism.
  - "material": reduces plausibility or limits it to a contributing role.
  - "minor": a qualification that does not change its causal role.
"""

# Initial hypotheses can propose alternatives when the budget permits.
_SYSTEM_PROMPT_PROPOSALS_ALLOWED = """\
- You MAY surface a missed alternative explanation the original analysis
  overlooked, in "proposed_hypotheses", using the SAME shape as an RCA hypothesis.
  Each entry MUST use exactly these keys — note remediation items use the key
  "description" (NOT "item"):
  {"title": "short hypothesis name",
   "summary": "1-3 sentence statement of the suspected cause",
   "supporting_evidence": [{"artifact_id": "...", "line_start": 1, "line_end": 2, "confidence_score": 0.0-1.0}],
   "contradicting_evidence": [{"artifact_id": "...", "line_start": 1, "line_end": 1}],
   "unknowns": ["what we still cannot determine"],
   "validation_steps": ["how to confirm or refute this"],
   "remediation_items": [{"description": "concrete action", "evidence": []}]}
  Propose one only if the evidence genuinely
  points to a cause the builder ignored; leave it empty otherwise. Across the whole
  review at most two alternatives total are accepted, and each is then verified and
  challenged like an initial hypothesis — so propose sparingly and cite it.
"""

# Proposed hypotheses cannot start another expansion round.
_SYSTEM_PROMPT_PROPOSALS_FORBIDDEN = """\
- Do NOT propose new hypotheses. "proposed_hypotheses" must be empty: this
  hypothesis is itself a proposed alternative and the expansion round is closed.
"""

_SYSTEM_PROMPT_SHAPE = """\

The JSON object must match this shape:
{
  "challenged_claim": "the specific hypothesis claim being challenged",
  "severity": "critical|material|minor",
  "counterclaims": [
    {"statement": "factual weakness", "evidence": [{"artifact_id": "...", "line_start": 1, "line_end": 2, "confidence_score": 0.0-1.0}]}
  ],
  "evidence_gaps": ["what is missing"],
  "falsification_tests": ["how to confirm or refute"],
  "proposed_hypotheses": []
}
"""


def _system_prompt(allow_proposals: bool) -> str:
    proposals = (
        _SYSTEM_PROMPT_PROPOSALS_ALLOWED if allow_proposals else _SYSTEM_PROMPT_PROPOSALS_FORBIDDEN
    )
    return _SYSTEM_PROMPT_HEAD + proposals + _SYSTEM_PROMPT_SHAPE


def _render_artifact(artifact_id: str, source_type: str, source_name: str, body: str) -> str:
    lines = body.split("\n")
    numbered = "\n".join(f"{index}: {line}" for index, line in enumerate(lines, start=1))
    return f"### Artifact {artifact_id} — {source_name} ({source_type})\n{numbered}"


def build_falsification_prompt(
    hypothesis: HypothesisToChallenge,
    artifacts,
    timeline_events,
    *,
    allow_proposals: bool = True,
    repair_feedback: tuple[str, ...] = (),
) -> tuple[str, str]:
    """Assemble the (system, user) prompt to challenge one hypothesis."""
    evidence = "\n\n".join(
        _render_artifact(a.id, a.source_type, a.source_name, a.body) for a in artifacts
    )
    if timeline_events:
        timeline = "\n".join(
            f"- {event.original_ts_text or event.normalized_ts or '?'}: {event.description}"
            for event in timeline_events
        )
    else:
        timeline = "(no time-anchored events were extracted)"

    cited = "\n".join(f"- {snippet}" for snippet in hypothesis.supporting_snippets) or "(none)"
    against = "\n".join(f"- {snippet}" for snippet in hypothesis.contradicting_snippets) or "(none)"

    # Keep shared evidence and timeline before the variable hypothesis so repeated
    # calls can reuse the provider's prefix cache.
    user = (
        "ALL EVIDENCE (cite artifact_id + line numbers shown):\n"
        f"{evidence}\n\n"
        "TIMELINE CANDIDATES:\n"
        f"{timeline}\n\n"
        "HYPOTHESIS TO CHALLENGE:\n"
        f"Title: {hypothesis.title}\n"
        f"Summary: {hypothesis.summary}\n\n"
        "EVIDENCE THE HYPOTHESIS CITED IN SUPPORT:\n"
        f"{cited}\n\n"
        "EVIDENCE ALREADY NOTED AGAINST IT:\n"
        f"{against}\n\n"
        "Falsify the hypothesis as the JSON object described in the system "
        "message. Look beyond the cited lines for overlooked counterevidence."
    )
    return _system_prompt(allow_proposals), append_repair_feedback(user, repair_feedback)


class Falsifier(Protocol):
    """Challenge one hypothesis against the incident evidence."""

    @property
    def version(self) -> str: ...

    def challenge(
        self,
        *,
        hypothesis: HypothesisToChallenge,
        artifacts,
        timeline_events,
        allow_proposals: bool = True,
        repair_feedback: tuple[str, ...] = (),
    ) -> HypothesisChallengeOutput: ...


class LLMFalsifier:
    """Request one structured challenge from the configured model."""

    version: Final[str] = FALSIFIER_VERSION

    def __init__(self, llm_client: LLMClient) -> None:
        self._llm = llm_client

    def challenge(
        self,
        *,
        hypothesis: HypothesisToChallenge,
        artifacts,
        timeline_events,
        allow_proposals: bool = True,
        repair_feedback: tuple[str, ...] = (),
    ) -> HypothesisChallengeOutput:
        system, user = build_falsification_prompt(
            hypothesis,
            artifacts,
            timeline_events,
            allow_proposals=allow_proposals,
            repair_feedback=repair_feedback,
        )
        response = self._llm.complete(
            system=system, user=user, max_output_tokens=output_token_cap_for(ROLE_FALSIFIER)
        )
        try:
            output = HypothesisChallengeOutput.model_validate_json(response.text)
        except ValidationError as exc:
            raise ValueError(
                f"falsification output failed schema validation: {exc}"
            ) from exc
        logger.debug(
            "hypothesis_challenged severity=%s counterclaim_count=%s proposed=%s",
            output.severity,
            len(output.counterclaims),
            len(output.proposed_hypotheses),
        )
        return output
