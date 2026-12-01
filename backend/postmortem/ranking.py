from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Final, Protocol

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger("postmortem.ranking")

ADVISORY_RANKER_VERSION: Final[str] = "deterministic-advisory-ranker-1"

ADVISORY_RANKING_SCHEMA_VERSION: Final[str] = "advisory-ranking-output-1"

# Includes both initial hypotheses and alternatives from bounded expansion.
MAX_RANKED_HYPOTHESES: Final[int] = 7

# Report a rationale for each dimension. The rank is ordinal.
RANKING_DIMENSIONS: Final[tuple[str, ...]] = (
    "support_strength",
    "counterevidence_severity",
    "explanatory_coverage",
    "evidence_gaps",
    "assumption_dependence",
)


@dataclass(frozen=True)
class RankingCandidate:
    """The persisted, structured handoff the ranker receives per hypothesis."""

    hypothesis_id: str
    title: str
    origin: str
    builder_rank: int
    support_status: str
    supported_citation_count: int
    challenge_severity: str | None
    counterclaim_count: int
    evidence_gap_count: int
    assumption: bool


# The order of rankings gives the advisory position, starting at one.


class StrictRankingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RankingRationale(StrictRankingModel):
    """Per-candidate, per-dimension explanation of where a hypothesis ranks."""

    support_strength: str = Field(min_length=1)
    counterevidence_severity: str = Field(min_length=1)
    explanatory_coverage: str = Field(min_length=1)
    evidence_gaps: str = Field(min_length=1)
    assumption_dependence: str = Field(min_length=1)
    summary: str = Field(min_length=1)


class RankedCandidate(StrictRankingModel):
    """One candidate's place in the advisory ranking, referenced by id."""

    hypothesis_id: str = Field(min_length=1)
    rationale: RankingRationale


class AdvisoryRankingOutput(StrictRankingModel):
    """The post-challenge Advisory Hypothesis Ranking for a run."""

    rankings: list[RankedCandidate] = Field(default_factory=list)


class AdvisoryRanker(Protocol):
    """Rank the reviewed candidates and explain each candidate's position."""

    @property
    def version(self) -> str: ...

    def rank(
        self,
        candidates: list[RankingCandidate],
        *,
        repair_feedback: tuple[str, ...] = (),
    ) -> AdvisoryRankingOutput: ...


# Unsupported claims receive negative weight.
_SUPPORT_WEIGHT: Final[dict[str, float]] = {
    "supported": 3.0,
    "partial": 1.0,
    "unsupported": -2.0,
    "unevaluated": 0.0,
}

# Critical challenges lower plausibility but do not automatically disqualify a
# candidate.
_SEVERITY_PENALTY: Final[dict[str, float]] = {
    "critical": -2.0,
    "material": -0.5,
    "minor": 0.0,
}

_CITATION_WEIGHT: Final[float] = 0.5
_CITATION_CAP: Final[int] = 4
_COUNTERCLAIM_PENALTY: Final[float] = 0.25
_GAP_PENALTY: Final[float] = 0.1
_ASSUMPTION_PENALTY: Final[float] = 1.0


class DeterministicAdvisoryRanker:
    """Rank hypotheses by support and counterevidence. Break ties using their original
    generation order.
    """

    version: Final[str] = ADVISORY_RANKER_VERSION

    def rank(
        self,
        candidates: list[RankingCandidate],
        *,
        repair_feedback: tuple[str, ...] = (),
    ) -> AdvisoryRankingOutput:
        # Repair feedback cannot change a deterministic ranking of the same inputs.
        del repair_feedback
        # Sort by descending plausibility, breaking ties by ascending builder rank
        # so equal candidates keep their generation order (stable, auditable).
        ordered = sorted(
            candidates,
            key=lambda c: (-self._score(c), c.builder_rank),
        )
        return AdvisoryRankingOutput(
            rankings=[
                RankedCandidate(
                    hypothesis_id=candidate.hypothesis_id,
                    rationale=self._rationale(candidate),
                )
                for candidate in ordered
            ]
        )

    def _score(self, candidate: RankingCandidate) -> float:
        score = _SUPPORT_WEIGHT.get(candidate.support_status, 0.0)
        # Only verified supporting citations count toward support strength; broken
        # or unsupported evidence is excluded before it reaches the ranker.
        score += _CITATION_WEIGHT * min(candidate.supported_citation_count, _CITATION_CAP)
        if candidate.challenge_severity is not None:
            score += _SEVERITY_PENALTY.get(candidate.challenge_severity, 0.0)
        score -= _COUNTERCLAIM_PENALTY * candidate.counterclaim_count
        score -= _GAP_PENALTY * candidate.evidence_gap_count
        if candidate.assumption:
            score -= _ASSUMPTION_PENALTY
        return score

    def _rationale(self, candidate: RankingCandidate) -> RankingRationale:
        return RankingRationale(
            support_strength=self._support_strength(candidate),
            counterevidence_severity=self._counterevidence(candidate),
            explanatory_coverage=self._coverage(candidate),
            evidence_gaps=self._gaps(candidate),
            assumption_dependence=self._assumption(candidate),
            summary=self._summary(candidate),
        )

    def _support_strength(self, candidate: RankingCandidate) -> str:
        cites = candidate.supported_citation_count
        noun = "verified citation" if cites == 1 else "verified citations"
        if candidate.support_status == "supported":
            return f"Supported by {cites} {noun} that back the claim."
        if candidate.support_status == "partial":
            return (
                f"Partially supported: {cites} {noun} are consistent with the claim "
                "but do not fully establish it."
            )
        if candidate.support_status == "unsupported":
            return "Unsupported: no verified citation establishes this claim."
        return f"Support not yet judged; {cites} {noun} cited."

    def _counterevidence(self, candidate: RankingCandidate) -> str:
        counters = candidate.counterclaim_count
        noun = "counterclaim" if counters == 1 else "counterclaims"
        severity = candidate.challenge_severity
        if severity == "critical":
            return (
                f"Critically challenged ({counters} {noun}): if the challenge holds, "
                "this cannot serve as the failure mechanism."
            )
        if severity == "material":
            return (
                f"Materially challenged ({counters} {noun}): plausibility is reduced "
                "or the causal role is limited."
            )
        if severity == "minor":
            return f"Only minor qualifications raised ({counters} {noun})."
        return "No persisted challenge weighed against this hypothesis."

    def _coverage(self, candidate: RankingCandidate) -> str:
        if candidate.support_status in ("supported", "partial") and (
            candidate.supported_citation_count > 0
        ):
            return (
                "Explains the incident with citations spanning the collected evidence."
            )
        return (
            "Limited explanatory coverage: little or no verified evidence ties it to "
            "the incident."
        )

    def _gaps(self, candidate: RankingCandidate) -> str:
        gaps = candidate.evidence_gap_count
        if gaps == 0:
            return "No open evidence gaps were recorded against this hypothesis."
        noun = "gap" if gaps == 1 else "gaps"
        return f"{gaps} open evidence {noun} remain before this can be confirmed."

    def _assumption(self, candidate: RankingCandidate) -> str:
        if candidate.assumption:
            return "Depends on an uncited assumption rather than cited evidence."
        return "Grounded in cited evidence rather than an unsupported assumption."

    def _summary(self, candidate: RankingCandidate) -> str:
        origin = "proposed alternative" if candidate.origin == "proposed" else "initial hypothesis"
        if candidate.support_status == "unsupported":
            return (
                f"Ranked low: an {origin} resting on unsupported claims, retained for "
                "review but not part of the evidence-backed narrative."
            )
        if candidate.challenge_severity == "critical":
            return (
                f"An {origin} with notable support but an unresolved critical challenge; "
                "plausibility is qualified accordingly."
            )
        return (
            f"An {origin} ranked on its verified support weighed against the "
            "challenge raised."
        )
