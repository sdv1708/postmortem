from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import Principal
from ..logging import log_event
from ..models import (
    AnalysisRun,
    CausalFactor,
    ConclusionDiscrepancy,
    HumanAssumption,
    Hypothesis,
    Postmortem,
    RootCauseConclusion,
)
from ..schemas import (
    ConclusionDiscrepancyCreate,
    CausalFactorCreate,
    RootCauseConclusionCreate,
    SupersedingConclusionCreate,
)
from .analysis import AnalysisRunNotFoundError, HypothesisNotFoundError, challenge_read
from .incidents import IncidentService


logger = logging.getLogger("postmortem.conclusions")

FAILURE_MECHANISM = "failure_mechanism"
_SUFFICIENT_SUPPORT: frozenset[str] = frozenset({"supported", "partial"})
PARTIAL_SUPPORT = "partial"
CRITICAL_SEVERITY = "critical"


class ConclusionValidationError(ValueError):
    """Raised when a finalization request violates the causal-factor contract."""


class ConclusionNotReadyError(LookupError):
    """Raised when a run has not produced a Postmortem to finalize against."""


class ConclusionAlreadyFinalizedError(Exception):
    """Raised when the run already has an original conclusion."""


class ConclusionNotFoundError(LookupError):
    """Raised when a run has no finalized Root Cause Conclusion yet."""


class ConclusionSupersessionError(Exception):
    """Raised when a proposed successor would break the conclusion chain."""


class ConclusionService:
    """Validate and persist the reviewer's conclusion, causal factors, and qualifications."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def _get_run(self, incident_id: str, run_id: str) -> AnalysisRun:
        IncidentService(self._session).get(incident_id)
        run = self._session.get(AnalysisRun, run_id)
        if run is None or run.incident_id != incident_id:
            raise AnalysisRunNotFoundError(run_id)
        return run

    def get_conclusion(self, incident_id: str, run_id: str) -> RootCauseConclusion:
        """Return the conclusion currently presented for this run, or raise if none exists."""
        self._get_run(incident_id, run_id)
        conclusion = self._run_representative(run_id)
        if conclusion is None:
            raise ConclusionNotFoundError(run_id)
        return conclusion

    def list_supersedable(self, incident_id: str) -> list[RootCauseConclusion]:
        """List disputed conclusions in this incident that have no successor."""
        IncidentService(self._session).get(incident_id)
        conclusions = list(
            self._session.scalars(
                select(RootCauseConclusion)
                .join(AnalysisRun, RootCauseConclusion.run_id == AnalysisRun.id)
                .where(AnalysisRun.incident_id == incident_id)
                .order_by(RootCauseConclusion.created_at.asc())
            )
        )
        return [c for c in conclusions if c.discrepancies and c.superseded_by is None]

    def _run_representative(self, run_id: str) -> RootCauseConclusion | None:
        """Return this run's current conclusion, following same-run reinterpretations."""
        conclusions = list(
            self._session.scalars(
                select(RootCauseConclusion).where(RootCauseConclusion.run_id == run_id)
            )
        )
        return representative_conclusion(conclusions, run_id)

    def finalize(
        self,
        incident_id: str,
        run_id: str,
        payload: RootCauseConclusionCreate,
        principal: Principal,
    ) -> RootCauseConclusion:
        """Finalize a completed run with exactly one accepted failure mechanism and
        verified evidence for each factor.
        """
        run, postmortem = self._require_ready_run(incident_id, run_id)

        existing = self._run_representative(run_id)
        if existing is not None:
            raise ConclusionAlreadyFinalizedError(run_id)

        qualifications, summary, assumptions = self._validate_payload(run_id, payload)
        conclusion = self._persist_conclusion(
            run_id,
            postmortem,
            payload,
            principal,
            qualifications,
            summary,
            assumptions,
            on_conflict=lambda: ConclusionAlreadyFinalizedError(run_id),
        )
        log_event(
            logger,
            logging.INFO,
            "root_cause_conclusion_finalized",
            run_id=run_id,
            incident_id=incident_id,
            conclusion_id=conclusion.id,
            factor_count=len(payload.factors),
            human_assumption_count=len(assumptions),
            finalized_by=principal.id,
        )
        return conclusion

    def supersede(
        self,
        incident_id: str,
        run_id: str,
        payload: SupersedingConclusionCreate,
        principal: Principal,
    ) -> RootCauseConclusion:
        """Append the successor to a disputed conclusion. A new run can contribute new
        evidence only if it has no conclusion yet.
        """
        run, postmortem = self._require_ready_run(incident_id, run_id)

        predecessor = self._session.get(
            RootCauseConclusion, payload.supersedes_conclusion_id
        )
        # Treat an out-of-incident predecessor as missing.
        if predecessor is None or predecessor.run.incident_id != incident_id:
            raise ConclusionNotFoundError(payload.supersedes_conclusion_id)

        if not predecessor.discrepancies:
            raise ConclusionSupersessionError(
                "only a disputed conclusion can be superseded"
            )
        # The unique index on supersedes_id also enforces this under concurrent writes.
        if predecessor.superseded_by is not None:
            raise ConclusionSupersessionError(
                "this conclusion has already been superseded"
            )

        discrepancy = next(
            (d for d in predecessor.discrepancies if d.id == payload.discrepancy_id),
            None,
        )
        if discrepancy is None:
            raise ConclusionValidationError(
                "the discrepancy does not belong to the conclusion being superseded"
            )

        # Reuse the run for reinterpretation. A successor based on new evidence needs a run
        # without a conclusion.
        same_run = run_id == predecessor.run_id
        if not same_run and self._run_representative(run_id) is not None:
            raise ConclusionSupersessionError(
                "the target analysis run already has its own conclusion"
            )

        qualifications, summary, assumptions = self._validate_payload(run_id, payload)
        conclusion = self._persist_conclusion(
            run_id,
            postmortem,
            payload,
            principal,
            qualifications,
            summary,
            assumptions,
            supersedes_id=predecessor.id,
            superseded_discrepancy_id=discrepancy.id,
            on_conflict=lambda: ConclusionSupersessionError(
                "this conclusion has already been superseded"
            ),
        )
        # Setting the successor's foreign key leaves the cached relationship stale in this
        # session.
        self._session.expire(predecessor, ["superseded_by"])
        log_event(
            logger,
            logging.INFO,
            "root_cause_conclusion_superseded",
            run_id=run_id,
            incident_id=incident_id,
            conclusion_id=conclusion.id,
            supersedes_id=predecessor.id,
            discrepancy_id=discrepancy.id,
            same_run=same_run,
            finalized_by=principal.id,
        )
        return conclusion

    def _require_ready_run(
        self, incident_id: str, run_id: str
    ) -> tuple[AnalysisRun, Postmortem]:
        """Require a successful run with a persisted postmortem before review."""
        run = self._get_run(incident_id, run_id)
        if run.status != "succeeded":
            raise ConclusionNotReadyError(run_id)
        postmortem = self._session.scalar(
            select(Postmortem).where(Postmortem.run_id == run_id)
        )
        if postmortem is None:
            raise ConclusionNotReadyError(run_id)
        return run, postmortem

    def _validate_payload(
        self, run_id: str, payload: RootCauseConclusionCreate
    ) -> tuple[dict[str, tuple[str | None, str | None]], str, list[str]]:
        """Validate the causal roles and evidence, then normalize the reviewer's summary
        and assumptions.
        """
        factors = payload.factors
        failure_mechanisms = [f for f in factors if f.role == FAILURE_MECHANISM]
        if len(failure_mechanisms) != 1:
            raise ConclusionValidationError(
                "a Root Cause Conclusion requires exactly one failure mechanism"
            )

        seen: set[str] = set()
        qualifications: dict[str, tuple[str | None, str | None]] = {}
        for factor in factors:
            if factor.hypothesis_id in seen:
                raise ConclusionValidationError(
                    "a hypothesis cannot play more than one causal role"
                )
            seen.add(factor.hypothesis_id)
            hypothesis = self._validate_hypothesis(run_id, factor.hypothesis_id)
            qualifications[factor.hypothesis_id] = self._validate_qualifications(
                factor, hypothesis
            )

        summary = payload.summary.strip()
        if not summary:
            raise ConclusionValidationError("conclusion summary cannot be blank")

        # Keep the reviewer's assumptions separate from factors with verified evidence.
        assumptions = [a.strip() for a in payload.human_assumptions if a.strip()]
        return qualifications, summary, assumptions

    def _persist_conclusion(
        self,
        run_id: str,
        postmortem: Postmortem,
        payload: RootCauseConclusionCreate,
        principal: Principal,
        qualifications: dict[str, tuple[str | None, str | None]],
        summary: str,
        assumptions: list[str],
        *,
        supersedes_id: str | None = None,
        superseded_discrepancy_id: str | None = None,
        on_conflict,
    ) -> RootCauseConclusion:
        """Persist a conclusion and its factors. A successor also records the
        predecessor and the discrepancy it resolves.
        """
        conclusion = RootCauseConclusion(
            run_id=run_id,
            summary=summary,
            finalized_by_principal=principal.id,
            finalized_by_display=principal.display,
            supersedes_id=supersedes_id,
            superseded_discrepancy_id=superseded_discrepancy_id,
        )
        self._session.add(conclusion)
        try:
            self._session.flush()
        except IntegrityError as exc:
            # Translate concurrent attempts to finalize the same run or supersede the same
            # conclusion.
            self._session.rollback()
            raise on_conflict() from exc

        # Preserve the reviewer's order within each causal role.
        role_sequence: dict[str, int] = {}
        for factor in payload.factors:
            sequence = role_sequence.get(factor.role, 0)
            role_sequence[factor.role] = sequence + 1
            acknowledgment, override = qualifications[factor.hypothesis_id]
            self._session.add(
                CausalFactor(
                    conclusion_id=conclusion.id,
                    hypothesis_id=factor.hypothesis_id,
                    role=factor.role,
                    sequence=sequence,
                    partial_support_acknowledgment=acknowledgment,
                    critical_challenge_override=override,
                )
            )

        for sequence, statement in enumerate(assumptions):
            self._session.add(
                HumanAssumption(
                    conclusion_id=conclusion.id,
                    sequence=sequence,
                    statement=statement,
                )
            )

        postmortem.conclusion_status = "finalized"
        self._session.flush()
        return conclusion

    def _validate_hypothesis(self, run_id: str, hypothesis_id: str) -> Hypothesis:
        hypothesis = self._session.get(Hypothesis, hypothesis_id)
        # Return the same error for absent hypotheses and hypotheses from another run.
        if hypothesis is None or hypothesis.run_id != run_id:
            raise HypothesisNotFoundError(hypothesis_id)
        if hypothesis.review_status != "accepted":
            raise ConclusionValidationError(
                f"hypothesis {hypothesis_id} must be accepted before it can be a causal factor"
            )
        if hypothesis.support_status not in _SUFFICIENT_SUPPORT:
            raise ConclusionValidationError(
                f"hypothesis {hypothesis_id} is not supported by evidence "
                f"(support: {hypothesis.support_status})"
            )
        # Only verified supporting citations count toward finalization.
        verified_supporting = any(
            ref.role != "contradicting" and ref.verifier_status == "verified"
            for ref in hypothesis.evidence_refs
        )
        if not verified_supporting:
            raise ConclusionValidationError(
                f"hypothesis {hypothesis_id} has no verified supporting citation"
            )
        return hypothesis

    def _validate_qualifications(
        self, factor: CausalFactorCreate, hypothesis: Hypothesis
    ) -> tuple[str | None, str | None]:
        """Require an acknowledgment for partial support and an override for a
        critically challenged failure mechanism. Store only the qualifications that
        apply.
        """
        acknowledgment: str | None = None
        if hypothesis.support_status == PARTIAL_SUPPORT:
            acknowledgment = (factor.partial_support_acknowledgment or "").strip()
            if not acknowledgment:
                raise ConclusionValidationError(
                    f"hypothesis {hypothesis.id} has partial support and requires a "
                    "partial-support acknowledgment describing what is supported and "
                    "what remains uncertain"
                )

        override: str | None = None
        challenge = hypothesis.challenge
        is_critically_challenged = (
            challenge is not None and challenge.severity == CRITICAL_SEVERITY
        )
        if factor.role == FAILURE_MECHANISM and is_critically_challenged:
            override = (factor.critical_challenge_override or "").strip()
            if not override:
                raise ConclusionValidationError(
                    f"hypothesis {hypothesis.id} has an unresolved critical challenge "
                    "and cannot be the failure mechanism without a critical-challenge "
                    "override addressing it"
                )
        return acknowledgment, override

    def raise_discrepancy(
        self,
        incident_id: str,
        run_id: str,
        payload: ConclusionDiscrepancyCreate,
        principal: Principal,
    ) -> ConclusionDiscrepancy:
        """Append an immutable discrepancy to dispute the current conclusion."""
        self._get_run(incident_id, run_id)
        conclusion = self._run_representative(run_id)
        if conclusion is None:
            raise ConclusionNotFoundError(run_id)

        explanation = payload.explanation.strip()
        if not explanation:
            raise ConclusionValidationError("discrepancy explanation cannot be blank")

        # A sequential retry with the same explanation reuses the existing discrepancy.
        existing = next(
            (d for d in conclusion.discrepancies if d.explanation == explanation),
            None,
        )
        if existing is not None:
            log_event(
                logger,
                logging.INFO,
                "conclusion_discrepancy_retry_ignored",
                run_id=run_id,
                incident_id=incident_id,
                conclusion_id=conclusion.id,
                discrepancy_id=existing.id,
            )
            return existing

        # Attach through the relationship so reads in this session see the new discrepancy.
        discrepancy = ConclusionDiscrepancy(
            conclusion=conclusion,
            run_id=run_id,
            explanation=explanation,
            raised_by_principal=principal.id,
            raised_by_display=principal.display,
        )
        self._session.add(discrepancy)
        self._session.flush()

        log_event(
            logger,
            logging.INFO,
            "conclusion_discrepancy_raised",
            run_id=run_id,
            incident_id=incident_id,
            conclusion_id=conclusion.id,
            discrepancy_id=discrepancy.id,
            raised_by=principal.id,
        )
        return discrepancy


def representative_conclusion(
    conclusions: list[RootCauseConclusion], run_id: str
) -> RootCauseConclusion | None:
    """Return the tail of this run's conclusion chain. A conclusion superseded in a
    different run stays visible here with a link to its successor.
    """
    for conclusion in conclusions:
        successor = conclusion.superseded_by
        if successor is None or successor.run_id != run_id:
            return conclusion
    return conclusions[-1] if conclusions else None


def causal_factor_read(factor: CausalFactor) -> dict:
    """Include the factor's hypothesis and any acknowledgment or override supplied by
    the reviewer.
    """
    hypothesis = factor.hypothesis
    supporting = [
        ref for ref in hypothesis.evidence_refs if ref.role != "contradicting"
    ]
    challenge = hypothesis.challenge
    return {
        "id": factor.id,
        "role": factor.role,
        "hypothesis_id": factor.hypothesis_id,
        "title": hypothesis.title,
        "summary": hypothesis.summary,
        "support_status": hypothesis.support_status,
        "advisory_rank": hypothesis.advisory_rank,
        "supporting_evidence": supporting,
        "partial_support_acknowledgment": factor.partial_support_acknowledgment,
        "critical_challenge_override": factor.critical_challenge_override,
        "challenge": challenge_read(challenge) if challenge is not None else None,
    }


def human_assumption_read(assumption: HumanAssumption) -> dict:
    """Serialize the reviewer's assumption separately from cited factors."""
    return {
        "id": assumption.id,
        "statement": assumption.statement,
        "created_at": _aware(assumption.created_at),
    }


def conclusion_read(conclusion: RootCauseConclusion) -> dict:
    """Group the factors by causal role and include the dispute history and chain links."""
    factors = list(conclusion.factors)
    failure_mechanism = next(f for f in factors if f.role == FAILURE_MECHANISM)
    triggers = [f for f in factors if f.role == "trigger"]
    amplifying = [f for f in factors if f.role == "amplifying_condition"]
    # Derive dispute status from the discrepancy and successor records.
    discrepancies = list(conclusion.discrepancies)
    disputed = bool(discrepancies)
    superseded_by = conclusion.superseded_by
    authoritative = not disputed and superseded_by is None
    return {
        "id": conclusion.id,
        "run_id": conclusion.run_id,
        "incident_id": conclusion.run.incident_id,
        "summary": conclusion.summary,
        "finalized_by": conclusion.finalized_by_principal,
        "finalized_by_display": conclusion.finalized_by_display,
        "finalized_at": _aware(conclusion.finalized_at),
        "failure_mechanism": causal_factor_read(failure_mechanism),
        "triggers": [causal_factor_read(f) for f in triggers],
        "amplifying_conditions": [causal_factor_read(f) for f in amplifying],
        "human_assumptions": [
            human_assumption_read(a) for a in conclusion.human_assumptions
        ],
        "disputed": disputed,
        "discrepancies": [discrepancy_read(d) for d in discrepancies],
        "supersedes": superseded_link_read(conclusion.supersedes)
        if conclusion.supersedes is not None
        else None,
        "superseded_by": superseded_link_read(superseded_by)
        if superseded_by is not None
        else None,
        "history": [superseded_link_read(c) for c in _predecessor_chain(conclusion)],
        "authoritative": authoritative,
        "created_at": _aware(conclusion.created_at),
    }


def _predecessor_chain(conclusion: RootCauseConclusion) -> list[RootCauseConclusion]:
    """Return summaries of the predecessor chain, oldest first."""
    chain: list[RootCauseConclusion] = []
    seen: set[str] = set()
    current = conclusion.supersedes
    while current is not None and current.id not in seen:
        seen.add(current.id)
        chain.append(current)
        current = current.supersedes
    chain.reverse()
    return chain


def superseded_link_read(conclusion: RootCauseConclusion) -> dict:
    """Build a summary link to a related conclusion."""
    discrepancies = list(conclusion.discrepancies)
    return {
        "id": conclusion.id,
        "run_id": conclusion.run_id,
        "incident_id": conclusion.run.incident_id,
        "summary": conclusion.summary,
        "finalized_by": conclusion.finalized_by_principal,
        "finalized_by_display": conclusion.finalized_by_display,
        "finalized_at": _aware(conclusion.finalized_at),
        "disputed": bool(discrepancies),
        "discrepancies": [discrepancy_read(d) for d in discrepancies],
    }


def discrepancy_read(discrepancy: ConclusionDiscrepancy) -> dict:
    """Serialize a discrepancy with its author and timestamp."""
    return {
        "id": discrepancy.id,
        "conclusion_id": discrepancy.conclusion_id,
        "run_id": discrepancy.run_id,
        "explanation": discrepancy.explanation,
        "raised_by": discrepancy.raised_by_principal,
        "raised_by_display": discrepancy.raised_by_display,
        "created_at": _aware(discrepancy.created_at),
    }


def _aware(value):
    """Re-attach UTC tz to naive stored timestamps so the API emits a `...Z` instant."""
    from datetime import timezone

    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value
