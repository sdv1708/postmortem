from __future__ import annotations

from typing import Callable

from postmortem.drafting import PostmortemComposerContext, PostmortemDraft
from postmortem.evaluation import IncidentJudgeInput, JudgeInput, JudgeResult
from postmortem.falsification import (
    FalsificationCounterclaim,
    HypothesisChallengeOutput,
    HypothesisToChallenge,
)
from postmortem.incident_facts import FactsImpactClaim, IncidentFactsOutput
from postmortem.ranking import (
    AdvisoryRankingOutput,
    DeterministicAdvisoryRanker,
    RankedCandidate,
    RankingCandidate,
    RankingRationale,
)
from postmortem.verification import (
    ClaimSupportJudgment,
    ClaimSupportStatus,
    ClaimToVerify,
)


class FakePostmortemJudge:
    """Record the judge input and return fixed rubric scores."""

    version = "fake-judge-0"

    def __init__(
        self,
        *,
        scores: dict[str, int] | None = None,
        rationale: str = "Fake judge rationale.",
    ) -> None:
        self._scores = scores or {
            "timeline_accuracy": 5,
            "root_cause_quality": 4,
            "evidence_grounding": 5,
            "uncertainty_honesty": 5,
            "explanatory_coverage": 4,
            "falsification_quality": 4,
        }
        self._rationale = rationale
        self.calls: list[JudgeInput] = []

    def judge(self, payload: JudgeInput) -> JudgeResult:
        self.calls.append(payload)
        overall = round(sum(self._scores.values()) / len(self._scores), 2)
        return JudgeResult(
            scores=dict(self._scores),
            overall=overall,
            rationale=self._rationale,
            version=self.version,
        )


class FakeIncidentJudge:
    """Capture the incident's cited evidence and return fixed reference-free scores."""

    version = "fake-incident-judge-0"

    def __init__(
        self,
        *,
        scores: dict[str, int] | None = None,
        rationale: str = "Fake incident judge rationale.",
    ) -> None:
        self._scores = scores or {
            "evidence_grounding": 4,
            "internal_consistency": 5,
            "uncertainty_honesty": 4,
            "explanatory_coverage": 3,
        }
        self._rationale = rationale
        self.calls: list[IncidentJudgeInput] = []

    def judge_incident(self, payload: IncidentJudgeInput) -> JudgeResult:
        self.calls.append(payload)
        overall = round(sum(self._scores.values()) / len(self._scores), 2)
        return JudgeResult(
            scores=dict(self._scores),
            overall=overall,
            rationale=self._rationale,
            version=self.version,
        )


class FakeIncidentFactExtractor:
    """Supply impact claims without consuming model responses reserved for causal analysis."""

    version = "fake-incident-facts-0"

    def __init__(self, impact_claims: list[FactsImpactClaim] | None = None) -> None:
        self._impact_claims = impact_claims or []
        self.calls = 0

    def extract(self, *, artifacts, timeline_events) -> IncidentFactsOutput:
        self.calls += 1
        return IncidentFactsOutput(impact_claims=list(self._impact_claims))


class FakeFalsifier:
    """Return a fixed challenge, or use a callback to challenge selected hypotheses
    differently.
    """

    version = "fake-falsifier-0"

    def __init__(
        self,
        challenge: Callable[[HypothesisToChallenge], HypothesisChallengeOutput] | None = None,
        *,
        severity: str = "material",
        counterclaims: list[FalsificationCounterclaim] | None = None,
        evidence_gaps: list[str] | None = None,
        falsification_tests: list[str] | None = None,
        raise_for: set[str] | None = None,
    ) -> None:
        self._challenge = challenge
        self._severity = severity
        self._counterclaims = counterclaims or []
        self._evidence_gaps = evidence_gaps or []
        self._falsification_tests = falsification_tests or []
        self._raise_for = raise_for or set()
        self.calls: list[HypothesisToChallenge] = []

    def challenge(
        self,
        *,
        hypothesis: HypothesisToChallenge,
        artifacts,
        timeline_events,
        allow_proposals: bool = True,
        repair_feedback: tuple[str, ...] = (),
    ) -> HypothesisChallengeOutput:
        self.calls.append(hypothesis)
        self.last_allow_proposals = allow_proposals
        self.last_repair_feedback = repair_feedback
        if hypothesis.title in self._raise_for:
            raise ValueError(f"fake falsifier cannot challenge {hypothesis.title!r}")
        if self._challenge is not None:
            return self._challenge(hypothesis)
        return HypothesisChallengeOutput(
            challenged_claim=f"Challenge of: {hypothesis.title}",
            severity=self._severity,
            counterclaims=list(self._counterclaims),
            evidence_gaps=list(self._evidence_gaps),
            falsification_tests=list(self._falsification_tests),
        )


class FakeClaimSupportVerifier:
    """Mark claims supported by default. A callback can override the verdict for each claim."""

    version = "fake-claim-support-0"

    def __init__(
        self,
        judge: Callable[[ClaimToVerify], ClaimSupportJudgment] | None = None,
        *,
        status: ClaimSupportStatus = ClaimSupportStatus.SUPPORTED,
        rationale: str = "The cited evidence supports the claim.",
    ) -> None:
        self._judge = judge
        self._status = status
        self._rationale = rationale
        self.calls: list[ClaimToVerify] = []

    def verify(self, claim: ClaimToVerify) -> ClaimSupportJudgment:
        self.calls.append(claim)
        if self._judge is not None:
            return self._judge(claim)
        return ClaimSupportJudgment(status=self._status, rationale=self._rationale)


def _trivial_rationale(candidate: RankingCandidate) -> RankingRationale:
    return RankingRationale(
        support_strength=f"support={candidate.support_status}",
        counterevidence_severity=f"severity={candidate.challenge_severity}",
        explanatory_coverage="coverage",
        evidence_gaps=f"gaps={candidate.evidence_gap_count}",
        assumption_dependence=f"assumption={candidate.assumption}",
        summary=f"Ranked {candidate.title}.",
    )


class FakeAdvisoryRanker:
    """Use the production ranker by default. Tests can reorder or omit candidates by title."""

    version = "fake-advisory-ranker-0"

    def __init__(
        self,
        *,
        order: list[str] | None = None,
        drop: set[str] | None = None,
        duplicate: str | None = None,
    ) -> None:
        self._order = order
        self._drop = drop or set()
        self._duplicate = duplicate
        self.calls: list[list[RankingCandidate]] = []

    def rank(
        self,
        candidates: list[RankingCandidate],
        *,
        repair_feedback: tuple[str, ...] = (),
    ) -> AdvisoryRankingOutput:
        self.calls.append(list(candidates))
        self.last_repair_feedback = repair_feedback
        kept = [c for c in candidates if c.title not in self._drop]
        if self._order is not None:
            by_title = {c.title: c for c in kept}
            ordered = [by_title[title] for title in self._order if title in by_title]
        else:
            # Reuse the production ordering so the fake is realistic by default.
            ranked = DeterministicAdvisoryRanker().rank(kept)
            by_id = {c.hypothesis_id: c for c in kept}
            ordered = [by_id[entry.hypothesis_id] for entry in ranked.rankings]
        rankings = [
            RankedCandidate(hypothesis_id=c.hypothesis_id, rationale=_trivial_rationale(c))
            for c in ordered
        ]
        if self._duplicate is not None:
            for candidate in ordered:
                if candidate.title == self._duplicate:
                    rankings.append(
                        RankedCandidate(
                            hypothesis_id=candidate.hypothesis_id,
                            rationale=_trivial_rationale(candidate),
                        )
                    )
                    break
        return AdvisoryRankingOutput(rankings=rankings)


class FakePostmortemComposer:
    """Capture the drafting context and return a fixed postmortem."""

    version = "fake-template-0"

    def __init__(
        self,
        *,
        summary: str = "Fake composed summary.",
        lessons: tuple[str, ...] = ("Fake lesson.",),
    ) -> None:
        self._summary = summary
        self._lessons = lessons
        self.calls: list[PostmortemComposerContext] = []

    def compose(self, context: PostmortemComposerContext) -> PostmortemDraft:
        self.calls.append(context)
        return PostmortemDraft(summary=self._summary, lessons_learned=self._lessons)
