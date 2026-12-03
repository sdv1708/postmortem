from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timezone

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..chunking import ChunkingStrategy, SourceAwareLineWindowChunker
from ..drafting import (
    DeterministicPostmortemComposer,
    HypothesisDigest,
    PostmortemComposer,
    PostmortemComposerContext,
)
from ..falsification import (
    FALSIFICATION_PROMPT_VERSION,
    FALSIFICATION_SCHEMA_VERSION,
    Falsifier,
    HypothesisChallengeOutput,
    HypothesisToChallenge,
    LLMFalsifier,
)
from ..incident_facts import (
    INCIDENT_FACTS_PROMPT_VERSION,
    INCIDENT_FACTS_SCHEMA_VERSION,
    IncidentFactExtractor,
    LLMIncidentFactExtractor,
)
from ..llm import LLMClient, OfflineLLMClient
from ..logging import log_event
from ..models import (
    ActionItem,
    AnalysisRun,
    Artifact,
    Counterclaim,
    EvidenceChunk,
    EvidenceRef,
    Hypothesis,
    HypothesisChallenge,
    ImpactClaim,
    Incident,
    ModelCallRecord,
    Postmortem,
    RetrievalTrace,
    TimelineEvent,
    RunArtifact,
)
from ..provenance import (
    FALSIFICATION_RETRIEVAL_STRATEGY,
    ROLE_BUILDER,
    ROLE_FALSIFIER,
    ROLE_INCIDENT_FACTS,
    ROLE_RANKER,
    ROLE_SUPPORT_VERIFIER,
    output_token_cap_for,
    STAGE2_ROLES,
    STAGE3_ROLES,
    SUPPORT_INPUT_STRATEGY,
    RecordingLLMClient,
)
from ..ranking import (
    ADVISORY_RANKING_SCHEMA_VERSION,
    AdvisoryRanker,
    DeterministicAdvisoryRanker,
    RankingCandidate,
)
from ..rca import (
    MAX_REMEDIATION_ITEMS,
    PROMPT_VERSION,
    RCA_SCHEMA_VERSION,
    RcaEvidenceRef,
    RcaGenerationOutput,
    build_rca_prompt,
)
from ..reasoning import (
    DEFAULT_REASONING_BUDGET,
    GATE_CHALLENGE_COVERAGE_INCOMPLETE,
    GATE_DUPLICATE_HYPOTHESIS,
    GATE_LIMIT_EXCEEDED,
    GATE_MISSING_DIMENSIONAL_RATIONALE,
    GATE_RANKING_COVERAGE_INCOMPLETE,
    GATE_SCHEMA_INVALID,
    FAILURE_LIMIT_EXCEEDED,
    BudgetLedger,
    CausalAnalysisError,
    ReasoningBudget,
    ReasoningGateError,
    append_repair_feedback,
    targeted_repair,
)
from ..retrieval import (
    DeterministicChunkArtifactRetrievalStrategy,
    RetrievalStrategy,
    RetrievedChunk,
)
from ..timestamps import parse_timestamp
from ..verification import (
    CLAIM_SUPPORT_PROMPT_VERSION,
    CLAIM_SUPPORT_SCHEMA_VERSION,
    CitationIntegrityStatus,
    CitationTarget,
    CitationVerifier,
    ClaimSupportStatus,
    ClaimSupportVerifier,
    ClaimToVerify,
    DeterministicCitationIntegrityVerifier,
    LLMClaimSupportVerifier,
)


logger = logging.getLogger("postmortem.stages")


def _as_naive_utc(value: datetime | None) -> datetime | None:
    """Store timestamps as naive UTC so SQLite and PostgreSQL return comparable values."""
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


class PipelineStageRunner:
    """Run the six analysis stages and persist their outputs for the next stage. The
    executor records returned warnings and usage, while AnalysisService owns the
    transaction.
    """

    def __init__(
        self,
        session: Session,
        chunker: ChunkingStrategy | None = None,
        llm_client: LLMClient | None = None,
        verifier: CitationVerifier | None = None,
        claim_support_verifier: ClaimSupportVerifier | None = None,
        postmortem_composer: PostmortemComposer | None = None,
        retrieval_strategy: RetrievalStrategy | None = None,
        incident_fact_extractor: IncidentFactExtractor | None = None,
        falsifier: Falsifier | None = None,
        advisory_ranker: AdvisoryRanker | None = None,
        reasoning_budget: ReasoningBudget | None = None,
        falsification_enabled: bool = True,
    ) -> None:
        self._session = session
        # Disable challenges only for the builder-only evaluation baseline.
        self._falsification_enabled = falsification_enabled
        self._chunker = chunker or SourceAwareLineWindowChunker()
        self._budget = reasoning_budget or DEFAULT_REASONING_BUDGET
        # Capture completion hashes and reported usage at the role boundary. Without
        # credentials, the offline client leaves deterministic stages available.
        self._llm_recorder = RecordingLLMClient(llm_client or OfflineLLMClient())
        self._llm = self._llm_recorder
        # Call records and retrieval traces share a sequence within each run.
        self._prov_seq: dict[str, int] = {}
        self._chunk_refs_cache: dict[str, list[RetrievedChunk]] = {}
        self._fact_extractor = incident_fact_extractor or LLMIncidentFactExtractor(self._llm)
        self._falsifier = falsifier or LLMFalsifier(self._llm)
        # The default ranker orders candidates deterministically using their persisted
        # evidence and challenges.
        self._ranker = advisory_ranker or DeterministicAdvisoryRanker()
        self._verifier = verifier or DeterministicCitationIntegrityVerifier()
        self._claim_support = claim_support_verifier or LLMClaimSupportVerifier(self._llm)
        # Compose from stored claims so drafting cannot add new factual assertions.
        self._composer = postmortem_composer or DeterministicPostmortemComposer()
        # Chunks guide retrieval. Citations still point to the underlying artifact lines.
        self._retrieval = retrieval_strategy or DeterministicChunkArtifactRetrievalStrategy()
        self._artifacts_cache: dict[str, list[Artifact]] = {}

    def __call__(self, stage: str, attempt: int, run: AnalysisRun) -> dict | None:
        if stage == "normalizing_evidence":
            return self._normalize_evidence(run)
        if stage == "extracting_incident_facts":
            return self._extract_incident_facts(run)
        if stage == "analyzing_causal_hypotheses":
            return self._generate_rca(run)
        if stage == "verifying_citations":
            return self._verify_citations(run)
        if stage == "drafting_postmortem":
            return self._draft_postmortem(run)
        if stage == "flagging_unsupported_claims":
            return self._flag_unsupported_claims(run)
        return None

    def _normalize_evidence(self, run: AnalysisRun) -> dict | None:
        """Rebuild source-aware retrieval chunks while preserving the original line numbers."""
        self._clear_chunks(run)
        artifacts = self._run_artifacts(run)
        warning_codes: list[str] = []
        total_chunks = 0
        sequence = 1
        for artifact in artifacts:
            chunks = self._chunker.chunk(artifact.source_type, artifact.source_name, artifact.body)
            total_chunks += len(chunks)
            if not chunks:
                warning_codes.append("chunk_count_anomaly")
            for chunk in chunks:
                self._session.add(
                    EvidenceChunk(
                        run_id=run.id,
                        artifact_id=artifact.id,
                        sequence=sequence,
                        source_type=chunk.source_type,
                        source_name=chunk.source_name,
                        line_start=chunk.line_start,
                        line_end=chunk.line_end,
                        text=chunk.text,
                        chunking_strategy=self._chunker.version,
                    )
                )
                sequence += 1
        if total_chunks == 0:
            warning_codes.append("chunk_count_anomaly")
        self._session.flush()
        warning_codes = _dedupe(warning_codes)
        log_event(
            logger,
            logging.INFO,
            "stage_normalizing_evidence_completed",
            run_id=run.id,
            artifact_count=len(artifacts),
            chunk_count=total_chunks,
            warning_codes=",".join(warning_codes) if warning_codes else None,
        )
        return {"warning_codes": warning_codes}

    def _extract_incident_facts(self, run: AnalysisRun) -> dict | None:
        """Extract timeline events from timestamped lines, then generate impact claims
        once for the run.
        """
        self._clear_timeline(run)
        # Remove the prior attempt's records before regenerating this stage.
        self._clear_provenance(run, STAGE2_ROLES)
        self._llm_recorder.drain()
        artifacts = self._run_artifacts(run)
        candidates: list[_Candidate] = []
        for artifact in artifacts:
            for offset, line in enumerate(artifact.body.split("\n")):
                parsed = parse_timestamp(line)
                if parsed is None:
                    continue
                line_number = offset + 1
                candidates.append(
                    _Candidate(
                        artifact=artifact,
                        line_number=line_number,
                        line_text=line,
                        original_ts_text=parsed.original_text,
                        normalized_ts=parsed.normalized,
                        uncertain=parsed.inferred,
                    )
                )

        ordered = _order_candidates(candidates)
        for sequence, candidate in enumerate(ordered, start=1):
            event = TimelineEvent(
                run_id=run.id,
                sequence=sequence,
                normalized_ts=_as_naive_utc(candidate.normalized_ts),
                original_ts_text=candidate.original_ts_text,
                uncertain=candidate.uncertain,
                description=candidate.description,
            )
            event.evidence_refs.append(
                EvidenceRef(
                    artifact_id=candidate.artifact.id,
                    source_name=candidate.artifact.source_name,
                    line_start=candidate.line_number,
                    line_end=candidate.line_number,
                    snippet=candidate.line_text,
                    confidence_score=0.5 if candidate.uncertain else 1.0,
                )
            )
            self._session.add(event)
        self._session.flush()
        log_event(
            logger,
            logging.INFO,
            "stage_extracting_timeline_completed",
            run_id=run.id,
            artifact_count=len(artifacts),
            timeline_event_count=len(ordered),
            uncertain_count=sum(1 for candidate in ordered if candidate.uncertain),
        )

        warning_codes = self._extract_impact_claims(run, artifacts)
        return {"warning_codes": warning_codes} if warning_codes else None

    def _extract_impact_claims(self, run: AnalysisRun, artifacts: list[Artifact]) -> list[str]:
        """Resolve impact citations against stored evidence and flag claims without
        supporting lines.
        """
        self._clear_impact_claims(run)
        if not artifacts:
            return []
        timeline = list(
            self._session.scalars(
                select(TimelineEvent)
                .where(TimelineEvent.run_id == run.id)
                .order_by(TimelineEvent.sequence.asc())
            )
        )
        try:
            output = self._fact_extractor.extract(artifacts=artifacts, timeline_events=timeline)
        except Exception:
            self._record_failed_captures(
                run,
                role=ROLE_INCIDENT_FACTS,
                substep="extract",
                prompt_version=INCIDENT_FACTS_PROMPT_VERSION,
                schema_version=INCIDENT_FACTS_SCHEMA_VERSION,
            )
            raise
        # Drain the extractor's capture before the next stage uses the same recording
        # client.
        self._record_model_call(
            run,
            role=ROLE_INCIDENT_FACTS,
            substep="extract",
            prompt_version=INCIDENT_FACTS_PROMPT_VERSION,
            schema_version=INCIDENT_FACTS_SCHEMA_VERSION,
            fallback_identity=self._fact_extractor.version,
            structured_output=_sanitized_facts_output(output),
        )
        by_id = {artifact.id: artifact for artifact in artifacts}
        warning_codes: list[str] = []
        for sequence, impact in enumerate(output.impact_claims, start=1):
            evidence = self._resolve_refs(by_id, impact.evidence, "supporting", warning_codes)
            assumption = not evidence
            if assumption:
                warning_codes.append("uncited_claim")
            claim = ImpactClaim(
                run_id=run.id,
                sequence=sequence,
                description=impact.description,
                assumption=assumption,
            )
            claim.evidence_refs.extend(evidence)
            self._session.add(claim)
        self._session.flush()
        warning_codes = _dedupe(warning_codes)
        log_event(
            logger,
            logging.INFO,
            "stage_extracting_impact_completed",
            run_id=run.id,
            impact_claim_count=len(output.impact_claims),
            warning_codes=",".join(warning_codes) if warning_codes else None,
        )
        return warning_codes

    def _generate_rca(self, run: AnalysisRun) -> dict | None:
        """Generate and challenge causal hypotheses, then rank them using their verified
        evidence. A retry rebuilds this stage's rows while retaining earlier timeline
        and evidence outputs.
        """
        self._clear_hypotheses(run)
        # Clear stale role captures as well as persisted records before a retry.
        self._clear_provenance(run, STAGE3_ROLES)
        self._llm_recorder.drain()
        artifacts = self._run_artifacts(run)
        if not artifacts:
            return None

        timeline = list(
            self._session.scalars(
                select(TimelineEvent)
                .where(TimelineEvent.run_id == run.id)
                .order_by(TimelineEvent.sequence.asc())
            )
        )
        retrieval = self._retrieval.select_for_rca(
            session=self._session,
            run=run,
            artifacts=artifacts,
            timeline_events=timeline,
        )
        available_by_id = {artifact.id: artifact for artifact in retrieval.artifacts}
        effective_chunks = tuple(
            chunk
            for chunk in retrieval.chunks
            if chunk.artifact_id in available_by_id
        )
        if effective_chunks:
            seen_artifact_ids = list(
                dict.fromkeys(chunk.artifact_id for chunk in effective_chunks)
            )
            prompt_artifacts = tuple(
                available_by_id[artifact_id] for artifact_id in seen_artifact_ids
            )
        else:
            prompt_artifacts = tuple(retrieval.artifacts)
        log_event(
            logger,
            logging.INFO,
            "stage_generating_rca_prompt_ready",
            run_id=run.id,
            artifact_count=len(prompt_artifacts),
            timeline_event_count=len(timeline),
            retrieval_strategy=self._retrieval.version,
        )
        # A single ledger accounts for every role in this causal stage.
        ledger = BudgetLedger(self._budget)
        system, user = build_rca_prompt(
            prompt_artifacts, timeline, chunks=effective_chunks
        )
        ledger.observe_retrieval(
            ROLE_BUILDER,
            len(effective_chunks),
            "builder:generate",
            artifact_summary=_format_chunk_contributors(
                effective_chunks, prompt_artifacts or artifacts
            ),
        )

        # Feed validation errors to the builder on its one permitted repair attempt.
        builder_usages: list[dict | None] = []

        def build_builder(feedback: tuple[str, ...]) -> RcaGenerationOutput:
            response = self._llm.complete(
                system=system,
                user=append_repair_feedback(user, feedback),
                max_output_tokens=output_token_cap_for(ROLE_BUILDER),
            )
            builder_usages.append(response.usage)
            try:
                return RcaGenerationOutput.model_validate_json(response.text)
            except ValidationError as exc:
                raise ReasoningGateError(
                    GATE_SCHEMA_INVALID,
                    [f"RCA output failed schema validation: {exc}"],
                )

        def validate_builder(output: RcaGenerationOutput) -> None:
            if len(output.hypotheses) > self._budget.max_initial_hypotheses:
                raise ReasoningGateError(
                    GATE_LIMIT_EXCEEDED,
                    [
                        f"builder generated {len(output.hypotheses)} initial hypotheses, "
                        f"exceeding the bounded maximum of {self._budget.max_initial_hypotheses}"
                    ],
                )
            # Compare normalized titles so cosmetic differences cannot create distinct
            # candidates.
            titles = [_normalize_hypothesis_title(h.title) for h in output.hypotheses]
            duplicates = sorted({t for t in titles if t and titles.count(t) > 1})
            if duplicates:
                raise ReasoningGateError(
                    GATE_DUPLICATE_HYPOTHESIS,
                    [f"builder generated duplicate hypotheses: {duplicates}"],
                )

        try:
            output = targeted_repair(
                role=ROLE_BUILDER,
                substep="builder:generate",
                ledger=ledger,
                produce=build_builder,
                validate=validate_builder,
            )
        except Exception:
            self._record_failed_captures(
                run,
                role=ROLE_BUILDER,
                substep="generate",
                prompt_version=PROMPT_VERSION,
                schema_version=RCA_SCHEMA_VERSION,
            )
            raise
        response_usage = _aggregate_usage(builder_usages)

        # Record both retrieved and cited chunks so a missing source can be distinguished
        # from an ignored one.
        builder_trace = self._record_retrieval(
            run,
            role=ROLE_BUILDER,
            substep="generate",
            chunks=effective_chunks,
            query=retrieval.query or "RCA candidate retrieval",
            strategy_version=self._retrieval.version,
            cited_ranges=self._builder_cited_ranges(output),
        )
        self._record_model_call(
            run,
            role=ROLE_BUILDER,
            substep="generate",
            prompt_version=PROMPT_VERSION,
            schema_version=RCA_SCHEMA_VERSION,
            fallback_identity=self._llm.label,
            structured_output=_sanitized_builder_output(output),
            retrieval_trace=builder_trace,
            ledger=ledger,
        )

        by_id = {artifact.id: artifact for artifact in prompt_artifacts}
        warning_codes: list[str] = []
        hypotheses: list[Hypothesis] = []
        # Allocate the run's remediation slots in hypothesis order.
        remediation_remaining = MAX_REMEDIATION_ITEMS
        for rank, hyp in enumerate(output.hypotheses, start=1):
            supporting = self._resolve_refs(
                by_id, hyp.supporting_evidence, "supporting", warning_codes
            )
            contradicting = self._resolve_refs(
                by_id, hyp.contradicting_evidence, "contradicting", warning_codes
            )
            assumption = not supporting
            if assumption:
                warning_codes.append("uncited_claim")
            hypothesis = Hypothesis(
                run_id=run.id,
                rank=rank,
                origin="initial",
                title=hyp.title,
                summary=hyp.summary,
                assumption=assumption,
                review_status="proposed",
                unknowns=list(hyp.unknowns),
                validation_steps=list(hyp.validation_steps),
            )
            hypothesis.evidence_refs.extend(supporting)
            hypothesis.evidence_refs.extend(contradicting)
            for sequence, remediation in enumerate(
                hyp.remediation_items[:remediation_remaining], start=1
            ):
                item = ActionItem(sequence=sequence, description=remediation.description)
                item.evidence_refs.extend(
                    self._resolve_refs(
                        by_id, remediation.evidence, "supporting", warning_codes
                    )
                )
                hypothesis.action_items.append(item)
            remediation_remaining -= len(hypothesis.action_items)
            self._session.add(hypothesis)
            hypotheses.append(hypothesis)

        self._session.flush()

        if self._falsification_enabled:
            self._run_falsification_round(run, hypotheses, timeline, warning_codes, ledger)

        self._rank_hypotheses(run, warning_codes, ledger)

        outcome: dict = {}
        if warning_codes:
            outcome["warning_codes"] = _dedupe(warning_codes)
        usage: dict = {"reasoning_budget": ledger.snapshot()}
        if response_usage:
            usage.update(response_usage)
        outcome["usage"] = usage
        log_event(
            logger,
            logging.INFO,
            "stage_generating_rca_completed",
            run_id=run.id,
            hypothesis_count=len(output.hypotheses),
            warning_codes=",".join(_dedupe(warning_codes)) if warning_codes else None,
            usage_keys=",".join(sorted(response_usage.keys())) if response_usage else None,
            total_calls=ledger.snapshot()["total_calls"],
        )
        return outcome or None

    def _run_falsification_round(
        self,
        run: AnalysisRun,
        initial_hypotheses: list[Hypothesis],
        timeline: list[TimelineEvent],
        warning_codes: list[str],
        ledger: BudgetLedger,
    ) -> None:
        """Challenge every initial candidate. When expansion is enabled, keep the first
        proposals within budget and challenge each once. New proposals from that
        second pass fail the stage.
        """
        if not initial_hypotheses:
            return
        all_artifacts = self._run_artifacts(run)
        by_id = {artifact.id: artifact for artifact in all_artifacts}

        # Disable proposals in the prompt when expansion has no budget.
        proposals_enabled = self._budget.max_proposed_hypotheses > 0
        proposed: list = []
        for hypothesis in initial_hypotheses:
            result = self._challenge_hypothesis(
                run, hypothesis, all_artifacts, timeline, by_id, warning_codes, ledger,
                allow_proposals=proposals_enabled,
            )
            if proposals_enabled:
                proposed.extend(result.proposed_hypotheses)

        # Keep the earliest proposals in rank order and warn if the model exceeds the cap.
        if len(proposed) > self._budget.max_proposed_hypotheses:
            log_event(
                logger,
                logging.INFO,
                "falsification_proposals_truncated",
                run_id=run.id,
                proposed=len(proposed),
                cap=self._budget.max_proposed_hypotheses,
            )
            warning_codes.append("proposals_truncated")
            proposed = proposed[: self._budget.max_proposed_hypotheses]

        proposed_hypotheses: list[Hypothesis] = []
        next_rank = len(initial_hypotheses)
        for offset, candidate in enumerate(proposed, start=1):
            next_rank += 1
            hypothesis = self._persist_proposed_hypothesis(
                run, candidate, next_rank, by_id, warning_codes
            )
            proposed_hypotheses.append(hypothesis)
        self._session.flush()
        for hypothesis in proposed_hypotheses:
            result = self._challenge_hypothesis(
                run, hypothesis, all_artifacts, timeline, by_id, warning_codes, ledger,
                allow_proposals=False,
            )
            if result.proposed_hypotheses:
                raise CausalAnalysisError(
                    FAILURE_LIMIT_EXCEEDED,
                    substep="falsifier:expansion",
                    detail=(
                        "falsification attempted a second expansion round while challenging "
                        "a proposed alternative"
                    ),
                    gate_code=GATE_LIMIT_EXCEEDED,
                )

        self._session.flush()
        total = len(initial_hypotheses) + len(proposed_hypotheses)
        log_event(
            logger,
            logging.INFO,
            "stage_challenging_hypotheses_completed",
            run_id=run.id,
            hypothesis_count=total,
            initial_count=len(initial_hypotheses),
            proposed_count=len(proposed_hypotheses),
            falsifier_version=self._falsifier.version,
        )

    def _challenge_hypothesis(
        self,
        run: AnalysisRun,
        hypothesis: Hypothesis,
        all_artifacts: list[Artifact],
        timeline: list[TimelineEvent],
        by_id: dict[str, Artifact],
        warning_codes: list[str],
        ledger: BudgetLedger,
        *,
        allow_proposals: bool,
    ) -> HypothesisChallengeOutput:
        """Challenge one candidate against the full run evidence. Persist its severity,
        counterclaims, and gaps so ranking can weigh them.
        """
        target = HypothesisToChallenge(
            title=hypothesis.title,
            summary=hypothesis.summary,
            supporting_snippets=tuple(
                ref.snippet for ref in hypothesis.evidence_refs if ref.role != "contradicting"
            ),
            contradicting_snippets=tuple(
                ref.snippet for ref in hypothesis.evidence_refs if ref.role == "contradicting"
            ),
        )
        substep = f"challenge:{hypothesis.origin or 'initial'}:{hypothesis.id}"

        def produce_challenge(feedback: tuple[str, ...]) -> HypothesisChallengeOutput:
            try:
                return self._falsifier.challenge(
                    hypothesis=target,
                    artifacts=all_artifacts,
                    timeline_events=timeline,
                    allow_proposals=allow_proposals,
                    repair_feedback=feedback,
                )
            except ReasoningGateError:
                raise
            except Exception as exc:
                # Route a missing challenge through the repair path to preserve complete
                # coverage.
                raise ReasoningGateError(
                    GATE_CHALLENGE_COVERAGE_INCOMPLETE,
                    [f"falsifier could not challenge hypothesis {hypothesis.title!r}: {exc}"],
                )

        def validate_challenge(result: HypothesisChallengeOutput) -> None:
            if not (result.challenged_claim or "").strip():
                raise ReasoningGateError(
                    GATE_CHALLENGE_COVERAGE_INCOMPLETE,
                    [f"challenge for hypothesis {hypothesis.title!r} has no challenged claim"],
                )

        # Charge the full evidence set to the falsifier's retrieval budget.
        run_chunks = self._run_chunk_refs(run)
        ledger.observe_retrieval(
            ROLE_FALSIFIER,
            len(run_chunks),
            substep,
            artifact_summary=_format_chunk_contributors(run_chunks, all_artifacts),
        )
        try:
            result = targeted_repair(
                role=ROLE_FALSIFIER,
                substep=substep,
                ledger=ledger,
                produce=produce_challenge,
                validate=validate_challenge,
            )
        except Exception:
            self._record_failed_captures(
                run,
                role=ROLE_FALSIFIER,
                substep=substep,
                prompt_version=FALSIFICATION_PROMPT_VERSION,
                schema_version=FALSIFICATION_SCHEMA_VERSION,
            )
            raise
        # Record which of the available chunks the falsifier cited.
        falsifier_trace = self._record_retrieval(
            run,
            role=ROLE_FALSIFIER,
            substep=substep,
            chunks=run_chunks,
            query=f"Falsification retrieval across all run artifacts for: {hypothesis.title}",
            strategy_version=FALSIFICATION_RETRIEVAL_STRATEGY,
            cited_ranges=[
                (ref.artifact_id, ref.line_start, ref.line_end)
                for counter in result.counterclaims
                for ref in counter.evidence
            ],
        )
        self._record_model_call(
            run,
            role=ROLE_FALSIFIER,
            substep=substep,
            prompt_version=FALSIFICATION_PROMPT_VERSION,
            schema_version=FALSIFICATION_SCHEMA_VERSION,
            fallback_identity=self._falsifier.version,
            structured_output=_sanitized_falsifier_output(result),
            retrieval_trace=falsifier_trace,
            ledger=ledger,
        )
        challenge = HypothesisChallenge(
            run_id=run.id,
            hypothesis_id=hypothesis.id,
            challenged_claim=result.challenged_claim,
            severity=result.severity,
            evidence_gaps=list(result.evidence_gaps),
            falsification_tests=list(result.falsification_tests),
            falsifier_version=self._falsifier.version,
        )
        for sequence, counter in enumerate(result.counterclaims, start=1):
            # Counterclaim snippets come from stored artifact lines.
            evidence = self._resolve_refs(by_id, counter.evidence, "supporting", warning_codes)
            assumption = not evidence
            if assumption:
                warning_codes.append("uncited_claim")
            counterclaim = Counterclaim(
                sequence=sequence,
                statement=counter.statement,
                assumption=assumption,
            )
            counterclaim.evidence_refs.extend(evidence)
            challenge.counterclaims.append(counterclaim)
        self._session.add(challenge)
        return result

    def _persist_proposed_hypothesis(
        self,
        run: AnalysisRun,
        candidate,
        rank: int,
        by_id: dict[str, Artifact],
        warning_codes: list[str],
    ) -> Hypothesis:
        """Persist a proposed alternative with the same evidence references and review
        rules as an initial hypothesis.
        """
        supporting = self._resolve_refs(
            by_id, candidate.supporting_evidence, "supporting", warning_codes
        )
        contradicting = self._resolve_refs(
            by_id, candidate.contradicting_evidence, "contradicting", warning_codes
        )
        assumption = not supporting
        if assumption:
            warning_codes.append("uncited_claim")
        hypothesis = Hypothesis(
            run_id=run.id,
            rank=rank,
            origin="proposed",
            title=candidate.title,
            summary=candidate.summary,
            assumption=assumption,
            review_status="proposed",
            unknowns=list(candidate.unknowns),
            validation_steps=list(candidate.validation_steps),
        )
        hypothesis.evidence_refs.extend(supporting)
        hypothesis.evidence_refs.extend(contradicting)
        for sequence, remediation in enumerate(candidate.remediation_items, start=1):
            item = ActionItem(sequence=sequence, description=remediation.description)
            item.evidence_refs.extend(
                self._resolve_refs(by_id, remediation.evidence, "supporting", warning_codes)
            )
            hypothesis.action_items.append(item)
        self._session.add(hypothesis)
        return hypothesis

    def _rank_hypotheses(
        self, run: AnalysisRun, warning_codes: list[str], ledger: BudgetLedger
    ) -> None:
        """Verify candidate citations, judge their support, and rank the challenged
        hypotheses. Keep the original builder order alongside the advisory rank.
        """
        hypotheses = list(
            self._session.scalars(
                select(Hypothesis).where(Hypothesis.run_id == run.id).order_by(Hypothesis.rank.asc())
            )
        )
        if not hypotheses:
            return

        self._incremental_citation_check(run, hypotheses)

        # The final audit emits warnings from these same judgments.
        provisional_warnings: list[str] = []
        for hypothesis in hypotheses:
            try:
                consulted = self._classify_claim(
                    hypothesis,
                    f"{hypothesis.title}: {hypothesis.summary}",
                    provisional_warnings,
                    before_verify=lambda hid=hypothesis.id: ledger.charge_call(
                        ROLE_SUPPORT_VERIFIER, f"support:{hid}"
                    ),
                )
            except Exception:
                self._record_failed_captures(
                    run,
                    role=ROLE_SUPPORT_VERIFIER,
                    substep=f"support:{hypothesis.id}",
                    prompt_version=CLAIM_SUPPORT_PROMPT_VERSION,
                    schema_version=CLAIM_SUPPORT_SCHEMA_VERSION,
                )
                raise
            if consulted:
                # Keep verified citation references in diagnostics. The support rationale
                # may quote evidence and belongs on the claim.
                support_trace = self._record_support_trace(run, hypothesis)
                self._record_model_call(
                    run,
                    role=ROLE_SUPPORT_VERIFIER,
                    substep=f"support:{hypothesis.id}",
                    prompt_version=CLAIM_SUPPORT_PROMPT_VERSION,
                    schema_version=CLAIM_SUPPORT_SCHEMA_VERSION,
                    fallback_identity=self._claim_support.version,
                    structured_output={"status": hypothesis.support_status},
                    retrieval_trace=support_trace,
                    ledger=ledger,
                )

        candidates = [self._ranking_candidate(hypothesis) for hypothesis in hypotheses]
        expected = {hypothesis.id for hypothesis in hypotheses}

        # Require exactly one entry per candidate and a rationale for each ranking
        # dimension.
        def produce_ranking(feedback: tuple[str, ...]):
            return self._ranker.rank(candidates, repair_feedback=feedback)

        def validate_ranking(output) -> None:
            ranked_ids = [entry.hypothesis_id for entry in output.rankings]
            seen = set(ranked_ids)
            if len(ranked_ids) != len(seen) or seen != expected:
                raise ReasoningGateError(
                    GATE_RANKING_COVERAGE_INCOMPLETE,
                    [
                        "advisory ranking must cover every hypothesis exactly once: "
                        f"missing {sorted(expected - seen)}, "
                        f"unexpected {sorted(seen - expected)}, "
                        f"duplicates {sorted({i for i in ranked_ids if ranked_ids.count(i) > 1})}"
                    ],
                )
            missing_rationale = [
                entry.hypothesis_id
                for entry in output.rankings
                if not _has_dimensioned_rationale(entry.rationale)
            ]
            if missing_rationale:
                raise ReasoningGateError(
                    GATE_MISSING_DIMENSIONAL_RATIONALE,
                    [
                        "advisory ranking entries missing dimensioned rationale: "
                        f"{sorted(missing_rationale)}"
                    ],
                )

        try:
            output = targeted_repair(
                role=ROLE_RANKER,
                substep="ranker:rank",
                ledger=ledger,
                produce=produce_ranking,
                validate=validate_ranking,
            )
        except Exception:
            self._record_failed_captures(
                run,
                role=ROLE_RANKER,
                substep="rank",
                prompt_version=self._ranker.version,
                schema_version=ADVISORY_RANKING_SCHEMA_VERSION,
            )
            raise

        by_id = {hypothesis.id: hypothesis for hypothesis in hypotheses}
        for position, entry in enumerate(output.rankings, start=1):
            hypothesis = by_id[entry.hypothesis_id]
            hypothesis.advisory_rank = position
            hypothesis.ranking_rationale = entry.rationale.model_dump()
        self._session.flush()
        # Record the deterministic ranker's version even though it reports no provider
        # usage.
        self._record_model_call(
            run,
            role=ROLE_RANKER,
            substep="rank",
            prompt_version=self._ranker.version,
            schema_version=ADVISORY_RANKING_SCHEMA_VERSION,
            fallback_identity=self._ranker.version,
            structured_output=_sanitized_ranker_output(output),
            ledger=ledger,
        )
        log_event(
            logger,
            logging.INFO,
            "stage_advisory_ranking_completed",
            run_id=run.id,
            hypothesis_count=len(hypotheses),
            ranker_version=self._ranker.version,
        )

    def _incremental_citation_check(
        self, run: AnalysisRun, hypotheses: list[Hypothesis]
    ) -> None:
        """Verify candidate, remediation, and counterclaim citations before ranking. The
        later citation audit rechecks the entire run.
        """
        bodies = {artifact.id: artifact.body for artifact in self._run_artifacts(run)}
        for hypothesis in hypotheses:
            refs = list(hypothesis.evidence_refs)
            for item in hypothesis.action_items:
                refs.extend(item.evidence_refs)
            if hypothesis.challenge is not None:
                for counterclaim in hypothesis.challenge.counterclaims:
                    refs.extend(counterclaim.evidence_refs)
            for ref in refs:
                ref.verifier_status = self._verifier.verify(
                    CitationTarget(
                        artifact_id=ref.artifact_id,
                        line_start=ref.line_start,
                        line_end=ref.line_end,
                        snippet=ref.snippet,
                    ),
                    bodies,
                ).value
        self._session.flush()

    def _ranking_candidate(self, hypothesis: Hypothesis) -> RankingCandidate:
        """Build the ranking input from the persisted hypothesis and challenge.
        Unsupported hypotheses contribute no positive citation count.
        """
        verified_supporting = sum(
            1
            for ref in hypothesis.evidence_refs
            if ref.role != "contradicting"
            and ref.verifier_status == CitationIntegrityStatus.VERIFIED.value
        )
        if hypothesis.support_status == ClaimSupportStatus.UNSUPPORTED.value:
            verified_supporting = 0
        challenge = hypothesis.challenge
        return RankingCandidate(
            hypothesis_id=hypothesis.id,
            title=hypothesis.title,
            origin=hypothesis.origin or "initial",
            builder_rank=hypothesis.rank,
            support_status=hypothesis.support_status,
            supported_citation_count=verified_supporting,
            challenge_severity=challenge.severity if challenge is not None else None,
            counterclaim_count=len(challenge.counterclaims) if challenge is not None else 0,
            evidence_gap_count=len(challenge.evidence_gaps) if challenge is not None else 0,
            assumption=hypothesis.assumption,
        )

    def _resolve_refs(
        self,
        by_id: dict[str, Artifact],
        refs: list[RcaEvidenceRef],
        role: str,
        warning_codes: list[str],
    ) -> list[EvidenceRef]:
        resolved: list[EvidenceRef] = []
        for ref in refs:
            evidence_ref = self._resolve_ref(by_id, ref, role)
            if evidence_ref is None:
                warning_codes.append("invalid_citation")
                continue
            resolved.append(evidence_ref)
        return resolved

    def _resolve_ref(
        self, by_id: dict[str, Artifact], ref: RcaEvidenceRef, role: str
    ) -> EvidenceRef | None:
        """Read the exact snippet from the stored lines. Return None for an unknown
        artifact or an invalid inclusive range.
        """
        artifact = by_id.get(ref.artifact_id)
        if artifact is None:
            return None
        lines = artifact.body.split("\n")
        if ref.line_start < 1 or ref.line_end < ref.line_start or ref.line_end > len(lines):
            return None
        snippet = "\n".join(lines[ref.line_start - 1 : ref.line_end])
        return EvidenceRef(
            artifact_id=artifact.id,
            source_name=artifact.source_name,
            line_start=ref.line_start,
            line_end=ref.line_end,
            snippet=snippet,
            confidence_score=ref.confidence_score,
            role=role,
        )

    def _verify_citations(self, run: AnalysisRun) -> dict | None:
        """Verify each persisted citation against its artifact, inclusive line range,
        and exact snippet. Flag failures for review.
        """
        bodies = {artifact.id: artifact.body for artifact in self._run_artifacts(run)}
        warning_codes: list[str] = []
        refs = self._run_evidence_refs(run)
        verified = 0
        for ref in refs:
            status = self._verifier.verify(
                CitationTarget(
                    artifact_id=ref.artifact_id,
                    line_start=ref.line_start,
                    line_end=ref.line_end,
                    snippet=ref.snippet,
                ),
                bodies,
            )
            ref.verifier_status = status.value
            if not status.ok:
                warning_codes.append("citation_integrity_failure")
            else:
                verified += 1
        self._session.flush()
        warning_codes = _dedupe(warning_codes)
        log_event(
            logger,
            logging.INFO,
            "stage_verifying_citations_completed",
            run_id=run.id,
            citation_total=len(refs),
            citation_verified=verified,
            warning_codes=",".join(warning_codes) if warning_codes else None,
        )
        return {"warning_codes": warning_codes} if warning_codes else None

    def _run_evidence_refs(self, run: AnalysisRun) -> list[EvidenceRef]:
        """Collect citations from the run's timeline, hypotheses, impact claims,
        remediation, and counterclaims.
        """
        refs: list[EvidenceRef] = list(
            self._session.scalars(
                select(EvidenceRef)
                .join(TimelineEvent, EvidenceRef.timeline_event_id == TimelineEvent.id)
                .where(TimelineEvent.run_id == run.id)
            )
        )
        refs += self._session.scalars(
            select(EvidenceRef)
            .join(Hypothesis, EvidenceRef.hypothesis_id == Hypothesis.id)
            .where(Hypothesis.run_id == run.id)
        )
        refs += self._session.scalars(
            select(EvidenceRef)
            .join(ImpactClaim, EvidenceRef.impact_claim_id == ImpactClaim.id)
            .where(ImpactClaim.run_id == run.id)
        )
        refs += self._session.scalars(
            select(EvidenceRef)
            .join(ActionItem, EvidenceRef.action_item_id == ActionItem.id)
            .join(Hypothesis, ActionItem.hypothesis_id == Hypothesis.id)
            .where(Hypothesis.run_id == run.id)
        )
        refs += self._session.scalars(
            select(EvidenceRef)
            .join(Counterclaim, EvidenceRef.counterclaim_id == Counterclaim.id)
            .join(HypothesisChallenge, Counterclaim.challenge_id == HypothesisChallenge.id)
            .where(HypothesisChallenge.run_id == run.id)
        )
        return refs

    def _draft_postmortem(self, run: AnalysisRun) -> dict | None:
        """Assemble a provisional draft from stored claims. Timeline, impact, and
        hypothesis rows are joined when the draft is read or exported.
        """
        self._clear_postmortem(run)
        incident = self._session.get(Incident, run.incident_id)
        timeline = list(
            self._session.scalars(
                select(TimelineEvent)
                .where(TimelineEvent.run_id == run.id)
                .order_by(TimelineEvent.sequence.asc())
            )
        )
        hypotheses = list(
            self._session.scalars(
                select(Hypothesis).where(Hypothesis.run_id == run.id).order_by(Hypothesis.rank.asc())
            )
        )
        draft = self._composer.compose(
            self._build_compose_context(run, incident, timeline, hypotheses)
        )
        self._session.add(
            Postmortem(
                run_id=run.id,
                summary=draft.summary,
                lessons_learned=list(draft.lessons_learned),
                evidence_sufficiency=draft.evidence_sufficiency,
                evidence_gaps=list(draft.evidence_gaps),
                next_validation_steps=list(draft.next_validation_steps),
                conclusion_status="provisional",
                composer_version=self._composer.version,
            )
        )
        self._session.flush()
        log_event(
            logger,
            logging.INFO,
            "stage_drafting_postmortem_completed",
            run_id=run.id,
            timeline_event_count=len(timeline),
            hypothesis_count=len(hypotheses),
            evidence_sufficiency=draft.evidence_sufficiency,
            evidence_gap_count=len(draft.evidence_gaps),
            validation_step_count=len(draft.next_validation_steps),
        )
        # Record insufficient evidence as a warning so the refusal remains visible to
        # reviewers and evaluations.
        if draft.evidence_sufficiency == "insufficient":
            return {"warning_codes": ["insufficient_evidence"]}
        return None

    def _build_compose_context(
        self,
        run: AnalysisRun,
        incident: Incident | None,
        timeline: list[TimelineEvent],
        hypotheses: list[Hypothesis],
    ) -> PostmortemComposerContext:
        # Only events with normalized timestamps can establish the time span.
        dated = [event for event in timeline if event.normalized_ts is not None]
        earliest = dated[0].original_ts_text if dated else None
        latest = dated[-1].original_ts_text if dated else None
        artifacts = self._run_artifacts(run)
        return PostmortemComposerContext(
            incident_title=incident.title if incident is not None else "Incident",
            incident_severity=incident.severity if incident is not None else None,
            artifact_count=len(artifacts),
            timeline_event_count=len(timeline),
            earliest_ts_text=earliest,
            latest_ts_text=latest,
            present_source_types=tuple(sorted({a.source_type for a in artifacts})),
            hypotheses=tuple(
                HypothesisDigest(
                    rank=hypothesis.rank,
                    title=hypothesis.title,
                    assumption=hypothesis.assumption,
                    unknowns=tuple(hypothesis.unknowns),
                    challenge_evidence_gaps=(
                        tuple(hypothesis.challenge.evidence_gaps)
                        if hypothesis.challenge is not None
                        else ()
                    ),
                    challenge_falsification_tests=(
                        tuple(hypothesis.challenge.falsification_tests)
                        if hypothesis.challenge is not None
                        else ()
                    ),
                )
                for hypothesis in hypotheses
            ),
        )

    def _clear_postmortem(self, run: AnalysisRun) -> None:
        existing = self._session.scalars(
            select(Postmortem).where(Postmortem.run_id == run.id)
        )
        for postmortem in existing:
            self._session.delete(postmortem)
        self._session.flush()

    def _flag_unsupported_claims(self, run: AnalysisRun) -> dict | None:
        """Flag weak hypotheses using their stored ranking judgments. Judge impact
        claims here because they did not participate in ranking.
        """
        hypotheses = list(
            self._session.scalars(
                select(Hypothesis).where(Hypothesis.run_id == run.id).order_by(Hypothesis.rank.asc())
            )
        )
        impact_claims = list(
            self._session.scalars(
                select(ImpactClaim)
                .where(ImpactClaim.run_id == run.id)
                .order_by(ImpactClaim.sequence.asc())
            )
        )
        warning_codes: list[str] = []
        classified = 0
        for hypothesis in hypotheses:
            if hypothesis.support_status == "unevaluated":
                # Older or partially populated records may lack a support judgment.
                self._classify_claim(
                    hypothesis, f"{hypothesis.title}: {hypothesis.summary}", warning_codes
                )
            else:
                self._warn_for_support(hypothesis.support_status, warning_codes)
            classified += 1
        for claim in impact_claims:
            self._classify_claim(claim, claim.description, warning_codes)
            classified += 1
        self._session.flush()
        warning_codes = _dedupe(warning_codes)
        log_event(
            logger,
            logging.INFO,
            "stage_flagging_unsupported_claims_completed",
            run_id=run.id,
            hypothesis_count=len(hypotheses),
            major_claim_count=classified,
            warning_codes=",".join(warning_codes) if warning_codes else None,
        )
        return {"warning_codes": warning_codes} if warning_codes else None

    def _warn_for_support(self, support_status: str, warning_codes: list[str]) -> None:
        """Surface the stored support verdict as a review warning."""
        if support_status == ClaimSupportStatus.UNSUPPORTED.value:
            warning_codes.append("unsupported_claim")
        elif support_status == ClaimSupportStatus.PARTIAL.value:
            warning_codes.append("partial_claim_support")

    def _classify_claim(
        self,
        claim,
        claim_text: str,
        warning_codes: list[str],
        *,
        before_verify: Callable[[], None] | None = None,
    ) -> bool:
        """Classify support using verified supporting snippets. Return True only when
        the semantic verifier was consulted.
        """
        supporting = [ref for ref in claim.evidence_refs if ref.role != "contradicting"]
        verified_supporting = [
            ref for ref in supporting if ref.verifier_status == CitationIntegrityStatus.VERIFIED.value
        ]
        if not supporting:
            claim.support_status = ClaimSupportStatus.UNSUPPORTED.value
            claim.support_rationale = (
                "No supporting evidence was cited, so this is recorded as an assumption "
                "rather than an evidence-backed claim."
            )
            warning_codes.append("unsupported_claim")
            return False
        if not verified_supporting:
            # A claim without a verified supporting citation cannot receive semantic
            # credit.
            claim.support_status = ClaimSupportStatus.UNSUPPORTED.value
            claim.support_rationale = (
                "No verified supporting citations were available, so this is recorded as "
                "unsupported until the cited evidence resolves to immutable artifact lines."
            )
            warning_codes.append("unsupported_claim")
            return False
        if before_verify is not None:
            before_verify()
        judgment = self._claim_support.verify(
            ClaimToVerify(
                claim_text=claim_text,
                evidence=tuple(ref.snippet for ref in verified_supporting),
            )
        )
        claim.support_status = judgment.status.value
        claim.support_rationale = judgment.rationale
        if judgment.status is ClaimSupportStatus.UNSUPPORTED:
            warning_codes.append("unsupported_claim")
        elif judgment.status is ClaimSupportStatus.PARTIAL:
            warning_codes.append("partial_claim_support")
        return True

    def _run_artifacts(self, run: AnalysisRun) -> list[Artifact]:
        # Evidence membership is fixed at run creation. Break timestamp ties by ID to keep
        # inferred events in stable order.
        cached = self._artifacts_cache.get(run.id)
        if cached is not None:
            return cached
        stmt = (
            select(Artifact)
            .join(RunArtifact, RunArtifact.artifact_id == Artifact.id)
            .where(RunArtifact.run_id == run.id)
            .order_by(RunArtifact.created_at.asc(), Artifact.id.asc())
        )
        artifacts = list(self._session.scalars(stmt))
        self._artifacts_cache[run.id] = artifacts
        return artifacts


    def _next_provenance_sequence(self, run: AnalysisRun) -> int:
        value = self._prov_seq.get(run.id, 0) + 1
        self._prov_seq[run.id] = value
        return value

    def _run_chunk_refs(self, run: AnalysisRun) -> list[RetrievedChunk]:
        """Return the full set of chunk references in evidence order for this run."""
        cached = self._chunk_refs_cache.get(run.id)
        if cached is not None:
            return cached
        refs = [
            RetrievedChunk(
                chunk_id=chunk.id,
                artifact_id=chunk.artifact_id,
                sequence=chunk.sequence,
                line_start=chunk.line_start,
                line_end=chunk.line_end,
            )
            for chunk in self._session.scalars(
                select(EvidenceChunk)
                .where(EvidenceChunk.run_id == run.id)
                .order_by(EvidenceChunk.sequence.asc())
            )
        ]
        self._chunk_refs_cache[run.id] = refs
        return refs

    def _builder_cited_ranges(
        self, output: RcaGenerationOutput
    ) -> list[tuple[str, int, int]]:
        """Collect cited ranges from the builder's supporting, contradicting, and
        remediation references.
        """
        ranges: list[tuple[str, int, int]] = []
        for hyp in output.hypotheses:
            refs = list(hyp.supporting_evidence) + list(hyp.contradicting_evidence)
            for remediation in hyp.remediation_items:
                refs.extend(remediation.evidence)
            for ref in refs:
                ranges.append((ref.artifact_id, ref.line_start, ref.line_end))
        return ranges

    def _record_retrieval(
        self,
        run: AnalysisRun,
        *,
        role: str,
        substep: str,
        chunks: list[RetrievedChunk] | tuple[RetrievedChunk, ...],
        query: str,
        strategy_version: str,
        cited_ranges: list[tuple[str, int, int]],
    ) -> RetrievalTrace:
        """Mark a retrieved chunk as cited when it overlaps a cited line range in the
        same artifact.
        """
        cited_by_artifact: dict[str, list[tuple[int, int]]] = {}
        for artifact_id, line_start, line_end in cited_ranges:
            cited_by_artifact.setdefault(artifact_id, []).append((line_start, line_end))
        chunk_refs: list[dict] = []
        for chunk in chunks:
            ranges = cited_by_artifact.get(chunk.artifact_id, [])
            cited = any(
                not (end < chunk.line_start or start > chunk.line_end)
                for (start, end) in ranges
            )
            chunk_refs.append(
                {
                    "chunk_id": chunk.chunk_id,
                    "artifact_id": chunk.artifact_id,
                    "sequence": chunk.sequence,
                    "line_start": chunk.line_start,
                    "line_end": chunk.line_end,
                    "cited": cited,
                }
            )
        trace = RetrievalTrace(
            run_id=run.id,
            sequence=self._next_provenance_sequence(run),
            role=role,
            substep=substep,
            query=query,
            strategy_version=strategy_version,
            chunk_refs=chunk_refs,
        )
        self._session.add(trace)
        self._session.flush()
        return trace

    def _record_support_trace(self, run: AnalysisRun, hypothesis: Hypothesis) -> RetrievalTrace:
        """Trace the chunks containing the verified supporting lines passed to the
        support verifier.
        """
        ranges = [
            (ref.artifact_id, ref.line_start, ref.line_end)
            for ref in hypothesis.evidence_refs
            if ref.role != "contradicting"
            and ref.verifier_status == CitationIntegrityStatus.VERIFIED.value
        ]
        overlapping = [
            chunk
            for chunk in self._run_chunk_refs(run)
            if any(
                artifact_id == chunk.artifact_id
                and not (end < chunk.line_start or start > chunk.line_end)
                for (artifact_id, start, end) in ranges
            )
        ]
        return self._record_retrieval(
            run,
            role=ROLE_SUPPORT_VERIFIER,
            substep=f"support:{hypothesis.id}",
            chunks=overlapping,
            query=f"Verified supporting citations judged for: {hypothesis.title}",
            strategy_version=SUPPORT_INPUT_STRATEGY,
            cited_ranges=ranges,
        )

    def _build_model_call_record(
        self,
        run: AnalysisRun,
        *,
        role: str,
        substep: str,
        prompt_version: str,
        schema_version: str,
        model_identity: str,
        input_hash: str | None,
        output_hash: str | None,
        usage: dict | None,
        outcome: str,
        structured_output: dict | None,
        retrieval_trace: RetrievalTrace | None,
    ) -> ModelCallRecord:
        return ModelCallRecord(
            run_id=run.id,
            sequence=self._next_provenance_sequence(run),
            role=role,
            substep=substep,
            prompt_version=prompt_version,
            schema_version=schema_version,
            model_identity=model_identity,
            input_hash=input_hash,
            output_hash=output_hash,
            usage=usage,
            outcome=outcome,
            structured_output=structured_output,
            retrieval_trace_id=retrieval_trace.id if retrieval_trace is not None else None,
        )

    def _record_failed_captures(
        self,
        run: AnalysisRun,
        *,
        role: str,
        substep: str,
        prompt_version: str,
        schema_version: str,
        retrieval_trace: RetrievalTrace | None = None,
    ) -> None:
        """Persist any buffered provider completions when a role fails before normal recording."""
        captures = self._llm_recorder.drain()
        if not captures or not self._session.is_active:
            return
        for cap in captures:
            self._session.add(
                self._build_model_call_record(
                    run,
                    role=role,
                    substep=substep,
                    prompt_version=prompt_version,
                    schema_version=schema_version,
                    model_identity=cap.model_identity,
                    input_hash=cap.input_hash,
                    output_hash=cap.output_hash,
                    usage=cap.usage,
                    outcome="failed",
                    structured_output=None,
                    retrieval_trace=retrieval_trace,
                )
            )
        self._session.flush()

    def _record_model_call(
        self,
        run: AnalysisRun,
        *,
        role: str,
        substep: str,
        prompt_version: str,
        schema_version: str,
        fallback_identity: str,
        structured_output: dict | None,
        retrieval_trace: RetrievalTrace | None = None,
        ledger: BudgetLedger | None = None,
    ) -> ModelCallRecord:
        """Record every captured provider completion for the role and charge all usage
        to the budget. Deterministic roles use their version as identity and have no
        provider usage.
        """
        captures = self._llm_recorder.drain()
        if not captures:
            record = self._build_model_call_record(
                run,
                role=role,
                substep=substep,
                prompt_version=prompt_version,
                schema_version=schema_version,
                model_identity=fallback_identity,
                input_hash=None,
                output_hash=None,
                usage=None,
                outcome="succeeded",
                structured_output=structured_output,
                retrieval_trace=retrieval_trace,
            )
            self._session.add(record)
            self._session.flush()
            return record

        last_record: ModelCallRecord | None = None
        last_index = len(captures) - 1
        for index, cap in enumerate(captures):
            is_final = index == last_index
            record = self._build_model_call_record(
                run,
                role=role,
                substep=substep,
                prompt_version=prompt_version,
                schema_version=schema_version,
                model_identity=cap.model_identity,
                input_hash=cap.input_hash,
                output_hash=cap.output_hash,
                usage=cap.usage,
                outcome="succeeded" if is_final else "failed",
                structured_output=structured_output if is_final else None,
                retrieval_trace=retrieval_trace,
            )
            self._session.add(record)
            last_record = record
        self._session.flush()
        if ledger is not None:
            for cap in captures:
                ledger.observe_usage(role, cap.usage, substep)
        assert last_record is not None
        return last_record

    def _clear_provenance(self, run: AnalysisRun, roles: frozenset[str]) -> None:
        """Clear previous records for the roles this stage will rerun."""
        for record in self._session.scalars(
            select(ModelCallRecord)
            .where(ModelCallRecord.run_id == run.id, ModelCallRecord.role.in_(roles))
        ):
            self._session.delete(record)
        for trace in self._session.scalars(
            select(RetrievalTrace)
            .where(RetrievalTrace.run_id == run.id, RetrievalTrace.role.in_(roles))
        ):
            self._session.delete(trace)
        self._session.flush()

    def _clear_timeline(self, run: AnalysisRun) -> None:
        existing = self._session.scalars(
            select(TimelineEvent).where(TimelineEvent.run_id == run.id)
        )
        for event in existing:
            self._session.delete(event)  # cascade removes its EvidenceRefs
        self._session.flush()

    def _clear_chunks(self, run: AnalysisRun) -> None:
        existing = self._session.scalars(
            select(EvidenceChunk).where(EvidenceChunk.run_id == run.id)
        )
        for chunk in existing:
            self._session.delete(chunk)
        self._session.flush()

    def _clear_hypotheses(self, run: AnalysisRun) -> None:
        existing = self._session.scalars(
            select(Hypothesis).where(Hypothesis.run_id == run.id)
        )
        for hypothesis in existing:
            # cascade removes action items and all hypothesis EvidenceRefs
            self._session.delete(hypothesis)
        self._session.flush()

    def _clear_impact_claims(self, run: AnalysisRun) -> None:
        existing = self._session.scalars(
            select(ImpactClaim).where(ImpactClaim.run_id == run.id)
        )
        for claim in existing:
            # cascade removes the impact claim's EvidenceRefs
            self._session.delete(claim)
        self._session.flush()


class _Candidate:
    __slots__ = (
        "artifact",
        "line_number",
        "line_text",
        "original_ts_text",
        "normalized_ts",
        "uncertain",
    )

    def __init__(
        self,
        artifact: Artifact,
        line_number: int,
        line_text: str,
        original_ts_text: str,
        normalized_ts,
        uncertain: bool,
    ) -> None:
        self.artifact = artifact
        self.line_number = line_number
        self.line_text = line_text
        self.original_ts_text = original_ts_text
        self.normalized_ts = normalized_ts
        self.uncertain = uncertain

    @property
    def description(self) -> str:
        # Show the log message without its timestamp prefix when possible.
        text = self.line_text.strip()
        if text.startswith(self.original_ts_text):
            text = text[len(self.original_ts_text):]
        return text.strip(" \t-:[]") or self.line_text.strip()


def _order_candidates(candidates: list[_Candidate]) -> list[_Candidate]:
    """Sort dated events chronologically and retain source order for inferred times."""
    dated = [c for c in candidates if c.normalized_ts is not None]
    undated = [c for c in candidates if c.normalized_ts is None]
    dated.sort(key=lambda c: c.normalized_ts)
    return dated + undated


# Model-generated prose may quote evidence. Diagnostic records retain line references,
# counts, and verdicts while the original text stays in the product tables.


def _citation_ref(ref) -> dict:
    """A citation as a reference only (artifact id + line range), never text."""
    return {
        "artifact_id": ref.artifact_id,
        "line_start": ref.line_start,
        "line_end": ref.line_end,
        "confidence_score": ref.confidence_score,
    }


def _sanitized_builder_output(output) -> dict:
    return {
        "hypothesis_count": len(output.hypotheses),
        "hypotheses": [
            {
                "supporting_citations": [_citation_ref(r) for r in hyp.supporting_evidence],
                "contradicting_citations": [_citation_ref(r) for r in hyp.contradicting_evidence],
                "unknown_count": len(hyp.unknowns),
                "validation_step_count": len(hyp.validation_steps),
                "remediation_count": len(hyp.remediation_items),
                "remediation_citations": [
                    _citation_ref(ref)
                    for remediation in hyp.remediation_items
                    for ref in remediation.evidence
                ],
            }
            for hyp in output.hypotheses
        ],
    }


def _sanitized_facts_output(output) -> dict:
    return {
        "impact_claim_count": len(output.impact_claims),
        "impact_citations": [
            _citation_ref(ref) for claim in output.impact_claims for ref in claim.evidence
        ],
    }


def _sanitized_falsifier_output(output) -> dict:
    return {
        "severity": output.severity,
        "counterclaim_count": len(output.counterclaims),
        "counterclaim_citations": [
            _citation_ref(ref) for counter in output.counterclaims for ref in counter.evidence
        ],
        "evidence_gap_count": len(output.evidence_gaps),
        "falsification_test_count": len(output.falsification_tests),
        "proposed_hypothesis_count": len(output.proposed_hypotheses),
    }


def _sanitized_ranker_output(output) -> dict:
    # Record the order only. Ranking rationales may quote evidence.
    return {"rankings": [{"hypothesis_id": entry.hypothesis_id} for entry in output.rankings]}


def _normalize_hypothesis_title(title: str) -> str:
    """Normalize titles for duplicate detection."""
    return " ".join((title or "").lower().split())


def _has_dimensioned_rationale(rationale) -> bool:
    """Check that the rationale addresses every required ranking dimension."""
    for dimension in (
        "support_strength",
        "counterevidence_severity",
        "explanatory_coverage",
        "evidence_gaps",
        "assumption_dependence",
    ):
        value = getattr(rationale, dimension, None)
        if not isinstance(value, str) or not value.strip():
            return False
    return True


def _format_chunk_contributors(
    chunks: list[RetrievedChunk] | tuple[RetrievedChunk, ...],
    artifacts: list[Artifact] | tuple[Artifact, ...],
    *,
    max_items: int = 5,
) -> str | None:
    """Summarize per-artifact chunk counts without exposing raw evidence text."""
    if not chunks:
        return None
    names_by_id = {artifact.id: artifact.source_name for artifact in artifacts}
    counts: dict[str, int] = {}
    order: dict[str, int] = {}
    for chunk in chunks:
        if chunk.artifact_id not in counts:
            order[chunk.artifact_id] = len(order)
            counts[chunk.artifact_id] = 0
        counts[chunk.artifact_id] += 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], order[item[0]]))
    parts = [
        f"{names_by_id.get(artifact_id, artifact_id)}: {count} chunk{'' if count == 1 else 's'}"
        for artifact_id, count in ranked[:max_items]
    ]
    if len(ranked) > max_items:
        parts.append(f"+{len(ranked) - max_items} more")
    return f"contributing artifacts: {', '.join(parts)}"


def _merge_usage_dicts(target: dict, source: dict) -> None:
    """Accumulate numeric token counters and nested usage breakdowns in place."""
    for key, value in source.items():
        if isinstance(value, dict):
            existing = target.get(key)
            if isinstance(existing, dict):
                _merge_usage_dicts(existing, value)
            else:
                nested: dict = {}
                _merge_usage_dicts(nested, value)
                target[key] = nested
        elif not isinstance(value, bool) and isinstance(value, (int, float)):
            prev = target.get(key)
            if not isinstance(prev, bool) and isinstance(prev, (int, float)):
                target[key] = prev + value
            else:
                target[key] = value
        else:
            target[key] = value


def _aggregate_usage(usages: list[dict | None]) -> dict | None:
    """Combine provider usage dicts across multiple attempts of one role."""
    merged: dict = {}
    for usage in usages:
        if usage:
            _merge_usage_dicts(merged, usage)
    return merged or None


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
