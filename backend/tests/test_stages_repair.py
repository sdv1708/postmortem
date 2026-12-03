"""Exercise role-level repair, budget exhaustion and the state preserved after terminal
failure.
"""

from __future__ import annotations

import json

from postmortem.falsification import LLMFalsifier
from postmortem.models import EvidenceChunk, Hypothesis, ModelCallRecord, Postmortem, TimelineEvent
from postmortem.provenance import ROLE_BUILDER, ROLE_FALSIFIER, ROLE_SUPPORT_VERIFIER
from postmortem.ranking import (
    AdvisoryRankingOutput,
    DeterministicAdvisoryRanker,
    RankedCandidate,
    RankingCandidate,
    RankingRationale,
)
from postmortem.llm import FakeLLMClient
from postmortem.reasoning import BudgetLedger, ReasoningBudget
from postmortem.schemas import AnalysisRunCreate, ArtifactCreate, IncidentCreate
from postmortem.services import AnalysisService, ArtifactService, IncidentService, StagedRunExecutor
from postmortem.services.stages import PipelineStageRunner
from postmortem.verification import CitationIntegrityStatus

from tests._fakes import FakeClaimSupportVerifier, FakeFalsifier, FakeIncidentFactExtractor


def _one_hypothesis(artifact_id: str) -> str:
    return json.dumps(
        {
            "hypotheses": [
                {
                    "title": "Solo",
                    "summary": "The single suspected cause.",
                    "supporting_evidence": [
                        {"artifact_id": artifact_id, "line_start": 1, "line_end": 2}
                    ],
                }
            ]
        }
    )


def _challenge_json() -> str:
    return json.dumps(
        {
            "challenged_claim": "The deploy is not clearly the cause.",
            "severity": "material",
            "counterclaims": [],
            "evidence_gaps": [],
            "falsification_tests": [],
            "proposed_hypotheses": [],
        }
    )


def _support_json() -> str:
    return json.dumps({"status": "supported", "rationale": "The cited lines support it."})


def _uncited_hypothesis() -> str:
    return json.dumps(
        {
            "hypotheses": [
                {
                    "title": "Uncited guess",
                    "summary": "No evidence cited.",
                    "supporting_evidence": [],
                }
            ]
        }
    )


BODY = (
    "2026-05-09T14:28:31Z deploy v184 rolled out\n"
    "2026-05-09T14:31:10Z db connection pool exhausted\n"
    "2026-05-09T14:32:02Z api 500 rate climbing\n"
    "2026-05-09T14:33:40Z cache node evicted under memory pressure"
)


def _incident(session):
    return IncidentService(session).create(IncidentCreate(title="Ambiguous outage"))


def _add(session, incident_id):
    return ArtifactService(session).create(
        incident_id,
        ArtifactCreate(source_type="logs", source_name="api.log", body=BODY),
    )


def _two_hypotheses(artifact_id: str) -> str:
    return json.dumps(
        {
            "hypotheses": [
                {
                    "title": "Alpha",
                    "summary": "Cause alpha.",
                    "supporting_evidence": [
                        {"artifact_id": artifact_id, "line_start": 1, "line_end": 2}
                    ],
                },
                {
                    "title": "Beta",
                    "summary": "Cause beta.",
                    "supporting_evidence": [
                        {"artifact_id": artifact_id, "line_start": 3, "line_end": 4}
                    ],
                },
            ]
        }
    )


def _hypotheses(session, run_id):
    return list(
        session.query(Hypothesis).filter(Hypothesis.run_id == run_id).order_by(Hypothesis.rank)
    )


def _rca_event(session, run_id):
    from postmortem.models import RunStageEvent

    return (
        session.query(RunStageEvent)
        .filter(
            RunStageEvent.run_id == run_id,
            RunStageEvent.stage == "analyzing_causal_hypotheses",
        )
        .order_by(RunStageEvent.sequence.desc())
        .first()
    )


def _service(session, *, llm, falsifier=None, ranker=None, budget=None):
    return AnalysisService(
        session,
        llm_client=llm,
        claim_support_verifier=FakeClaimSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=falsifier or FakeFalsifier(),
        advisory_ranker=ranker,
        reasoning_budget=budget,
    )


class _RepairOnceRanker:
    """Drop a candidate on the first call and include every candidate on repair."""

    version = "repair-once-ranker-0"

    def __init__(self) -> None:
        self.calls = 0

    def rank(
        self,
        candidates: list[RankingCandidate],
        *,
        repair_feedback: tuple[str, ...] = (),
    ) -> AdvisoryRankingOutput:
        self.calls += 1
        self.last_repair_feedback = repair_feedback
        kept = list(candidates)
        if self.calls == 1:
            kept = kept[:-1]  # drop the last candidate → coverage gate fails
        ranked = DeterministicAdvisoryRanker().rank(kept)
        by_id = {c.hypothesis_id: c for c in kept}
        return AdvisoryRankingOutput(
            rankings=[
                RankedCandidate(
                    hypothesis_id=entry.hypothesis_id,
                    rationale=_rationale(by_id[entry.hypothesis_id]),
                )
                for entry in ranked.rankings
            ]
        )


def _rationale(candidate: RankingCandidate) -> RankingRationale:
    return RankingRationale(
        support_strength="s",
        counterevidence_severity="c",
        explanatory_coverage="e",
        evidence_gaps="g",
        assumption_dependence="a",
        summary=f"Ranked {candidate.title}.",
    )


# --- Successful repair ------------------------------------------------------


def test_builder_schema_failure_is_repaired_once_and_run_succeeds(fresh_session):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    # Only the builder receives a second response after its first output fails validation.
    run = _service(
        fresh_session,
        llm=FakeLLMClient(["{ not valid json", _two_hypotheses(artifact.id)]),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "succeeded"
    assert run.failure_code is None
    assert [h.title for h in _hypotheses(fresh_session, run.id)] == ["Alpha", "Beta"]
    # The recorded budget shows exactly one builder repair was spent.
    snapshot = _rca_event(fresh_session, run.id).usage["reasoning_budget"]
    assert snapshot["roles"]["builder"]["calls"] == 1
    assert snapshot["roles"]["builder"]["repair_calls"] == 1


def test_ranking_coverage_failure_is_repaired_once_and_run_succeeds(fresh_session):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    ranker = _RepairOnceRanker()
    run = _service(
        fresh_session,
        llm=FakeLLMClient([_two_hypotheses(artifact.id)]),
        ranker=ranker,
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "succeeded"
    # The ranker was invoked twice (original + one repair); the builder and falsifier
    # were not re-run, so their single outputs stand.
    assert ranker.calls == 2
    ranks = [h.advisory_rank for h in _hypotheses(fresh_session, run.id)]
    assert sorted(ranks) == [1, 2]
    snapshot = _rca_event(fresh_session, run.id).usage["reasoning_budget"]
    assert snapshot["roles"]["ranker"]["repair_calls"] == 1


def test_falsifier_repair_is_informed_by_the_gate_errors(fresh_session):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    # Seed a valid builder result, an invalid challenge and a valid challenge. The repair prompt
    # must describe the validation error.
    client = FakeLLMClient(
        [_one_hypothesis(artifact.id), "{ not valid json", _challenge_json()]
    )
    run = AnalysisService(
        fresh_session,
        llm_client=client,
        claim_support_verifier=FakeClaimSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=LLMFalsifier(client),
        reasoning_budget=None,
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "succeeded"
    # calls: 0 = builder, 1 = falsifier first attempt, 2 = falsifier informed repair.
    assert len(client.calls) >= 3
    first_challenge_prompt = client.calls[1][1]
    repair_prompt = client.calls[2][1]
    assert "rejected by a deterministic validation gate" not in first_challenge_prompt
    assert "rejected by a deterministic validation gate" in repair_prompt
    # The specific gate error that caused the repair is fed back to the role.
    assert "could not challenge hypothesis" in repair_prompt


# --- Failed repair ----------------------------------------------------------


def test_unrepairable_falsifier_fails_stage_and_preserves_outputs(fresh_session):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    run = _service(
        fresh_session,
        llm=FakeLLMClient([_two_hypotheses(artifact.id)]),
        falsifier=FakeFalsifier(raise_for={"Beta"}),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "failed"
    assert run.failure_code == "repair_exhausted"
    assert run.failed_substep.startswith("challenge:initial:")
    assert fresh_session.query(Postmortem).filter_by(run_id=run.id).count() == 0
    # Prior substep outputs remain inspectable: chunks, timeline, and the builder's
    # hypotheses persisted before the falsifier failed.
    assert fresh_session.query(EvidenceChunk).filter_by(run_id=run.id).count() >= 1
    assert fresh_session.query(TimelineEvent).filter_by(run_id=run.id).count() == 4
    assert len(_hypotheses(fresh_session, run.id)) == 2
    assert _rca_event(fresh_session, run.id).attempt == 1


# --- Budget exhaustion ------------------------------------------------------


def test_total_call_budget_exhaustion_fails_stage_without_builder_only_success(
    fresh_session,
):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    # One allowed call lets the builder finish but leaves no budget for the required challenge.
    run = _service(
        fresh_session,
        llm=FakeLLMClient([_two_hypotheses(artifact.id)]),
        budget=ReasoningBudget(max_total_calls=1),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "failed"
    assert run.failure_code == "budget_exhausted"
    assert run.failed_substep.startswith("challenge:initial:")
    assert fresh_session.query(Postmortem).filter_by(run_id=run.id).count() == 0
    # The builder's hypotheses persisted before the budget ran out, but no challenge
    # did, so the run is not a degraded builder-only success.
    assert len(_hypotheses(fresh_session, run.id)) == 2


def test_support_verifier_token_budget_is_enforced(fresh_session):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    # Two 100-token verifier calls exceed the 150-token role budget. The builder alone stays
    # within it.
    client = FakeLLMClient(
        [_two_hypotheses(artifact.id), _support_json(), _support_json()],
        usage={"prompt_tokens": 100},
    )
    run = AnalysisService(
        fresh_session,
        llm_client=client,
        # Do NOT inject a fake support verifier: the default LLMClaimSupportVerifier
        # funnels through the recorded client so its token usage is observed.
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
        reasoning_budget=ReasoningBudget(max_input_tokens_per_role=150),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "failed"
    assert run.failure_code == "budget_exhausted"
    assert run.failed_substep.startswith("support:")
    assert fresh_session.query(Postmortem).filter_by(run_id=run.id).count() == 0


def test_zero_builder_call_budget_fails_at_builder_substep(fresh_session):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    run = _service(
        fresh_session,
        llm=FakeLLMClient([_two_hypotheses(artifact.id)]),
        budget=ReasoningBudget(max_calls_per_role=0),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "failed"
    assert run.failure_code == "budget_exhausted"
    assert run.failed_substep == "builder:generate"
    # The gate fired before the builder persisted anything.
    assert _hypotheses(fresh_session, run.id) == []


def test_support_verifier_not_called_when_call_budget_is_exhausted(fresh_session):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    spy_verifier = FakeClaimSupportVerifier()
    # Two-call budget: builder (1) + falsifier (1) consume both slots before support verification.
    run = AnalysisService(
        fresh_session,
        llm_client=FakeLLMClient([_one_hypothesis(artifact.id)]),
        claim_support_verifier=spy_verifier,
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
        reasoning_budget=ReasoningBudget(max_total_calls=2),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "failed"
    assert run.failure_code == "budget_exhausted"
    assert run.failed_substep.startswith("support:")
    assert spy_verifier.calls == []
    assert (
        fresh_session.query(ModelCallRecord)
        .filter_by(run_id=run.id, role=ROLE_SUPPORT_VERIFIER)
        .count()
        == 0
    )
    assert fresh_session.query(Postmortem).filter_by(run_id=run.id).count() == 0


def test_no_evidence_hypothesis_classified_unsupported_for_free_on_exhausted_budget(
    fresh_session,
):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    spy_verifier = FakeClaimSupportVerifier()
    # Builder (1) + falsifier (1) consume both slots; the uncited hypothesis still receives
    # its deterministic unsupported classification without charging the ledger or invoking the spy.
    run = AnalysisService(
        fresh_session,
        llm_client=FakeLLMClient([_uncited_hypothesis()]),
        claim_support_verifier=spy_verifier,
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
        reasoning_budget=ReasoningBudget(max_total_calls=2),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert spy_verifier.calls == []
    hyps = _hypotheses(fresh_session, run.id)
    assert len(hyps) == 1
    assert hyps[0].support_status == "unsupported"
    assert run.status == "failed"
    assert run.failure_code == "budget_exhausted"
    assert run.failed_substep == "ranker:rank"
    assert (
        fresh_session.query(ModelCallRecord)
        .filter_by(run_id=run.id, role=ROLE_SUPPORT_VERIFIER)
        .count()
        == 0
    )


def test_unverified_citations_classified_unsupported_for_free_on_exhausted_budget(
    fresh_session,
):
    class _BrokenCitationVerifier:
        def verify(self, target, artifact_bodies):
            return CitationIntegrityStatus.SNIPPET_MISMATCH

    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    spy_verifier = FakeClaimSupportVerifier()
    runner = PipelineStageRunner(
        fresh_session,
        llm_client=FakeLLMClient([_one_hypothesis(artifact.id)]),
        verifier=_BrokenCitationVerifier(),
        claim_support_verifier=spy_verifier,
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
        reasoning_budget=ReasoningBudget(max_total_calls=2),
    )
    run = AnalysisService(
        fresh_session,
        executor=StagedRunExecutor(stage_runner=runner),
        reasoning_budget=ReasoningBudget(max_total_calls=2),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert spy_verifier.calls == []
    hyps = _hypotheses(fresh_session, run.id)
    assert len(hyps) == 1
    assert hyps[0].support_status == "unsupported"
    assert run.status == "failed"
    assert run.failure_code == "budget_exhausted"
    assert run.failed_substep == "ranker:rank"

    # Also confirm directly against an exhausted ledger that _classify_claim charges 0 calls.
    ledger = BudgetLedger(ReasoningBudget(max_total_calls=2))
    ledger.charge_call(ROLE_BUILDER, "builder:generate")
    ledger.charge_call(ROLE_FALSIFIER, f"challenge:initial:{hyps[0].id}")
    warnings: list[str] = []
    consulted = runner._classify_claim(
        hyps[0],
        f"{hyps[0].title}: {hyps[0].summary}",
        warnings,
        before_verify=lambda: ledger.charge_call(
            ROLE_SUPPORT_VERIFIER, f"support:{hyps[0].id}"
        ),
    )
    assert consulted is False
    assert hyps[0].support_status == "unsupported"
    assert spy_verifier.calls == []
    assert ledger.snapshot()["total_calls"] == 2
    assert ROLE_SUPPORT_VERIFIER not in ledger.snapshot()["roles"]


# --- Recorded budget on success ---------------------------------------------


def test_recorded_budget_is_exposed_in_experiment_metadata(fresh_session):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    budget = ReasoningBudget(max_calls_per_role=9)
    run = _service(
        fresh_session,
        llm=FakeLLMClient([_two_hypotheses(artifact.id)]),
        budget=budget,
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "succeeded"
    # The budget the stage ran under is recorded as comparable Experiment Metadata.
    assert run.reasoning_budget["max_calls_per_role"] == 9
    assert run.reasoning_budget["repair_calls_per_role"] == 1


def test_runtime_retrieval_budget_failure_preserves_lock_and_allows_smaller_subset_retry(
    fresh_session,
):
    from postmortem.models import Artifact, RunArtifact
    from postmortem.services import StagedRunExecutor, run_artifact_ids
    from postmortem.services.stages import PipelineStageRunner

    incident = _incident(fresh_session)
    # Two artifacts: oversized-by-budget (3 chunks) and small (1 chunk).
    big_body = "\n".join(f"log line {i}" for i in range(90))
    big = ArtifactService(fresh_session).create(
        incident.id,
        ArtifactCreate(source_type="logs", source_name="big.log", body=big_body),
    )
    small = ArtifactService(fresh_session).create(
        incident.id,
        ArtifactCreate(source_type="incident_notes", source_name="small.md", body="brief summary"),
    )
    fresh_session.commit()

    budget = ReasoningBudget(max_retrieval_chunks_per_role=2)
    # Bypass preflight via StagedRunExecutor directly so runtime Stage 3 budget failure
    # locks both artifacts on the failed run (simulating historical runtime failure).
    direct_runner = PipelineStageRunner(
        fresh_session,
        llm_client=FakeLLMClient([_two_hypotheses(small.id)]),
        claim_support_verifier=FakeClaimSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
        reasoning_budget=budget,
    )
    failed_run = AnalysisService(
        fresh_session,
        executor=StagedRunExecutor(stage_runner=direct_runner),
        reasoning_budget=budget,
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert failed_run.status == "failed"
    assert failed_run.completed_at is not None
    assert failed_run.failure_code == "budget_exhausted"
    assert failed_run.failed_substep == "builder:generate"
    assert "big.log" in failed_run.error
    assert "log line 0" not in failed_run.error
    assert fresh_session.get(Artifact, big.id).included_in_analysis_run is True
    assert fresh_session.get(Artifact, small.id).included_in_analysis_run is True

    # Historical failed run remains auditable, and a smaller valid subset (including the
    # already-locked small artifact) succeeds on a new run.
    retry_run = _service(
        fresh_session,
        llm=FakeLLMClient([_one_hypothesis(small.id)]),
        budget=budget,
    ).start_run(incident.id, AnalysisRunCreate(artifact_ids=[small.id]))
    fresh_session.commit()

    assert retry_run.status == "succeeded"
    assert retry_run.completed_at is not None
    assert run_artifact_ids(retry_run) == [small.id]
    assert run_artifact_ids(failed_run) == [big.id, small.id]
    assert fresh_session.query(RunArtifact).filter_by(run_id=failed_run.id).count() == 2
    assert fresh_session.get(Artifact, big.id).included_in_analysis_run is True
    assert fresh_session.get(Artifact, big.id).body == big_body


def test_falsifier_runtime_retrieval_budget_exceeded_records_diagnostics(fresh_session):
    from postmortem.retrieval import RetrievalResult, RetrievedChunk

    class BuilderSubsetRetrieval:
        version = "subset-1"

        def select_for_rca(self, *, session, run, artifacts, timeline_events):
            # Builder sees only 1 chunk (within budget=2), while Stage 1 normalized 3 chunks
            # for the falsifier to check against all run evidence.
            return RetrievalResult(
                artifacts=(artifacts[0],),
                chunks=(
                    RetrievedChunk(
                        chunk_id="subset-chunk-1",
                        artifact_id=artifacts[0].id,
                        sequence=1,
                        line_start=1,
                        line_end=1,
                    ),
                ),
                query="subset",
            )

    incident = _incident(fresh_session)
    big_body = "\n".join(f"line {i}" for i in range(90))
    artifact = ArtifactService(fresh_session).create(
        incident.id,
        ArtifactCreate(source_type="logs", source_name="falsifier-big.log", body=big_body),
    )
    fresh_session.commit()

    run = AnalysisService(
        fresh_session,
        llm_client=FakeLLMClient([_one_hypothesis(artifact.id)]),
        claim_support_verifier=FakeClaimSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
        retrieval_strategy=BuilderSubsetRetrieval(),
        reasoning_budget=ReasoningBudget(max_retrieval_chunks_per_role=2),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "failed"
    assert run.completed_at is not None
    assert run.failure_code == "budget_exhausted"
    assert run.failed_substep.startswith("challenge:initial:")
    assert "3 chunks" in run.error
    assert "2 chunks" in run.error
    assert "falsifier-big.log" in run.error
