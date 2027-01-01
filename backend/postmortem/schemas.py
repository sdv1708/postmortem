from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .investigation import Failed, Finding, Hypothesis, Inconclusive, Limits, Step

Severity = Literal["sev0", "sev1", "sev2", "sev3", "sev4"]
IncidentStatus = Literal["open", "investigating", "mitigated", "resolved", "closed"]
ArtifactSourceType = Literal["incident_notes", "logs", "stack_trace", "deployment_notes", "other"]
RunStatus = Literal["queued", "running", "succeeded", "failed"]
RunStage = Literal[
    "normalizing_evidence",
    "extracting_incident_facts",
    "analyzing_causal_hypotheses",
    "verifying_citations",
    "drafting_postmortem",
    "flagging_unsupported_claims",
]
StageStatus = Literal["running", "succeeded", "failed"]


class IncidentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    summary: str | None = None
    severity: Severity | None = None
    status: IncidentStatus = "open"
    started_at: datetime | None = None
    detected_at: datetime | None = None
    resolved_at: datetime | None = None


class IncidentUpdate(BaseModel):
    """Update only the incident fields supplied by the reviewer."""

    status: IncidentStatus | None = None
    severity: Severity | None = None
    summary: str | None = None


class IncidentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    workspace_id: str
    title: str
    summary: str | None
    severity: str | None
    status: str
    started_at: datetime | None
    detected_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ArtifactLine(BaseModel):
    number: int
    text: str


class ArtifactCreate(BaseModel):
    source_type: ArtifactSourceType
    source_name: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1)


class ArtifactReplace(BaseModel):
    source_type: ArtifactSourceType | None = None
    source_name: str | None = Field(default=None, min_length=1, max_length=255)
    body: str = Field(min_length=1)


class ArtifactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    incident_id: str
    source_type: str
    source_name: str
    body: str
    line_count: int
    included_in_analysis_run: bool
    created_at: datetime
    updated_at: datetime
    lines: list[ArtifactLine]


class AnalysisRunCreate(BaseModel):
    """Command payload to start an Analysis Run."""

    artifact_ids: list[str] | None = None


class RetrievalBudgetArtifactBreakdown(BaseModel):
    """Per-artifact chunk breakdown when deterministic preflight exceeds the retrieval limit."""

    artifact_id: str
    source_name: str
    source_type: str
    line_count: int
    chunk_count: int
    exceeds_limit: bool


class RetrievalBudgetExceededDetail(BaseModel):
    """Structured HTTP 422 detail returned when deterministic retrieval exceeds its budget."""

    code: Literal["retrieval_budget_exceeded"] = "retrieval_budget_exceeded"
    message: str
    budget: Literal["max_retrieval_chunks_per_role"] = "max_retrieval_chunks_per_role"
    limit: int
    actual_chunks: int
    chunking_strategy: str
    artifacts: list[RetrievalBudgetArtifactBreakdown]


class ExperimentMetadata(BaseModel):
    """Versioned metadata recorded per run for experiment tracking."""

    model_config = ConfigDict(from_attributes=True)

    pipeline_version: str
    prompt_version: str
    model_provider: str
    retrieval_strategy: str
    chunking_strategy: str
    verifier_version: str
    # Older runs may lack a recorded budget.
    reasoning_budget: dict | None = None


class RunStageEventRead(BaseModel):
    """A persisted Run Stage Event surfaced for the status page."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    sequence: int
    stage: RunStage
    status: StageStatus
    attempt: int
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    usage: dict | None
    warning_codes: list[str]
    error: str | None


class AnalysisRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    incident_id: str
    status: RunStatus
    error: str | None
    # Failure codes identify the role and failed substep without exposing incident
    # evidence.
    failure_code: str | None = None
    failed_substep: str | None = None
    experiment_metadata: ExperimentMetadata
    artifact_ids: list[str]
    stage_events: list[RunStageEventRead]
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


HypothesisReviewStatus = Literal["proposed", "accepted", "rejected"]

ClaimSupportStatus = Literal["unevaluated", "supported", "partial", "unsupported"]

CitationVerifierStatus = Literal[
    "unverified",
    "verified",
    "artifact_missing",
    "line_range_invalid",
    "snippet_mismatch",
]


class EvidenceRefRead(BaseModel):
    """A relational citation to exact Artifact lines."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    artifact_id: str
    source_name: str
    line_start: int
    line_end: int
    snippet: str
    confidence_score: float
    verifier_status: CitationVerifierStatus


class TimelineEventRead(BaseModel):
    """A timeline candidate with its citations."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    sequence: int
    normalized_ts: datetime | None
    original_ts_text: str | None
    uncertain: bool
    description: str
    evidence_refs: list[EvidenceRefRead]


class ImpactClaimRead(BaseModel):
    """A run-level, evidence-backed impact statement."""

    id: str
    sequence: int
    description: str
    assumption: bool
    support_status: ClaimSupportStatus
    support_rationale: str | None
    evidence_refs: list[EvidenceRefRead]


# Only accepted proposals link to a causal factor or evidence gap.
RemediationStatus = Literal["proposed", "accepted", "rejected", "deferred"]
RemediationLinkKind = Literal["causal_factor", "evidence_gap"]


class RemediationLinkRead(BaseModel):
    """The Causal Factor or Evidence Gap an accepted proposal links to."""

    kind: RemediationLinkKind
    label: str
    causal_factor_id: str | None = None
    causal_factor_role: str | None = None
    hypothesis_id: str | None = None
    hypothesis_title: str | None = None
    evidence_gap_challenge_id: str | None = None
    evidence_gap_index: int | None = None
    evidence_gap_text: str | None = None


class ActionItemRead(BaseModel):
    """A generated proposal plus the reviewer's decision and link, if accepted."""

    id: str
    sequence: int
    description: str
    evidence_refs: list[EvidenceRefRead]
    review_status: RemediationStatus = "proposed"
    decision_rationale: str | None = None
    decided_by: str | None = None
    decided_by_display: str | None = None
    decided_at: datetime | None = None
    link: RemediationLinkRead | None = None


class RemediationLinkCreate(BaseModel):
    """The link an accepted Remediation Proposal must supply."""

    kind: RemediationLinkKind
    causal_factor_id: str | None = None
    evidence_gap_challenge_id: str | None = None
    evidence_gap_index: int | None = None


class RemediationDecisionCreate(BaseModel):
    """Record the decision separately from the proposal. Acceptance requires a
    causal-factor or evidence-gap link.
    """

    decision: RemediationStatus
    rationale: str | None = Field(default=None, max_length=4000)
    link: RemediationLinkCreate | None = None


class ReviewerNoteRead(BaseModel):
    """A human-authored review annotation separate from generated claims."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    hypothesis_id: str | None
    body: str
    created_at: datetime


# Severity describes how a challenge affects a candidate's suitability as a causal
# factor.
ChallengeSeverity = Literal["critical", "material", "minor"]


class CounterclaimRead(BaseModel):
    """A factual statement that weakens a hypothesis."""

    id: str
    sequence: int
    statement: str
    assumption: bool
    evidence_refs: list[EvidenceRefRead]


class HypothesisChallengeRead(BaseModel):
    """The bounded falsifier's challenge of one RCA Hypothesis."""

    id: str
    challenged_claim: str
    severity: ChallengeSeverity
    counterclaims: list[CounterclaimRead]
    evidence_gaps: list[str]
    falsification_tests: list[str]


class RankingRationaleRead(BaseModel):
    """Per-dimension explanation of a hypothesis's advisory rank."""

    support_strength: str
    counterevidence_severity: str
    explanatory_coverage: str
    evidence_gaps: str
    assumption_dependence: str
    summary: str


class HypothesisRead(BaseModel):
    """A hypothesis with its original and advisory ranks, challenge, evidence and review
    decision.
    """

    id: str
    run_id: str
    rank: int
    advisory_rank: int | None = None
    ranking_rationale: RankingRationaleRead | None = None
    leading_but_critically_challenged: bool = False
    # Origin records which role introduced the hypothesis.
    origin: Literal["initial", "proposed"]
    title: str
    summary: str
    assumption: bool
    review_status: HypothesisReviewStatus
    support_status: ClaimSupportStatus
    support_rationale: str | None
    unknowns: list[str]
    validation_steps: list[str]
    supporting_evidence: list[EvidenceRefRead]
    contradicting_evidence: list[EvidenceRefRead]
    action_items: list[ActionItemRead]
    reviewer_notes: list[ReviewerNoteRead] = Field(default_factory=list)
    challenge: HypothesisChallengeRead | None = None


class HypothesisReviewCreate(BaseModel):
    """Command payload to accept or reject a hypothesis."""

    decision: Literal["accepted", "rejected", "proposed"]


class ReviewerNoteCreate(BaseModel):
    """Command payload to add a Reviewer Note."""

    body: str = Field(min_length=1, max_length=4000)
    hypothesis_id: str | None = None


# Each conclusion requires one failure mechanism and permits multiple triggers and
# amplifiers.
CausalRole = Literal["failure_mechanism", "trigger", "amplifying_condition"]


class CausalFactorCreate(BaseModel):
    """A reviewer's assignment of a causal role to an accepted hypothesis, with
    qualifications when required.
    """

    hypothesis_id: str
    role: CausalRole
    partial_support_acknowledgment: str | None = Field(default=None, max_length=4000)
    critical_challenge_override: str | None = Field(default=None, max_length=4000)


class RootCauseConclusionCreate(BaseModel):
    """A reviewer's final causal account with one failure mechanism and optional
    triggers and amplifiers.
    """

    summary: str = Field(min_length=1, max_length=4000)
    factors: list[CausalFactorCreate] = Field(min_length=1)
    human_assumptions: list[str] = Field(default_factory=list)


class SupersedingConclusionCreate(RootCauseConclusionCreate):
    """Command payload to finalize a Superseding Conclusion."""

    supersedes_conclusion_id: str
    discrepancy_id: str


class HumanAssumptionRead(BaseModel):
    """A labeled, unevidenced reviewer belief recorded with a conclusion."""

    id: str
    statement: str
    created_at: datetime


class CausalFactorRead(BaseModel):
    """A Causal Factor in a finalized conclusion, with its hypothesis provenance."""

    id: str
    role: CausalRole
    hypothesis_id: str
    title: str
    summary: str
    support_status: ClaimSupportStatus
    advisory_rank: int | None
    supporting_evidence: list[EvidenceRefRead]
    partial_support_acknowledgment: str | None = None
    critical_challenge_override: str | None = None
    challenge: HypothesisChallengeRead | None = None


class ConclusionDiscrepancyCreate(BaseModel):
    """Command payload to flag a finalized conclusion as disputed."""

    explanation: str = Field(min_length=1, max_length=4000)


class ConclusionDiscrepancyRead(BaseModel):
    """An append-only flag disputing a Root Cause Conclusion."""

    id: str
    conclusion_id: str
    run_id: str
    explanation: str
    raised_by: str
    raised_by_display: str | None
    created_at: datetime


class SupersededLinkRead(BaseModel):
    """A summary-level link to another conclusion in a supersession chain."""

    id: str
    run_id: str
    incident_id: str
    summary: str
    finalized_by: str
    finalized_by_display: str | None
    finalized_at: datetime
    disputed: bool
    discrepancies: list[ConclusionDiscrepancyRead] = Field(default_factory=list)


class RootCauseConclusionRead(BaseModel):
    """A finalized human judgment and its dispute or supersession history."""

    id: str
    run_id: str
    incident_id: str
    summary: str
    finalized_by: str
    finalized_by_display: str | None
    finalized_at: datetime
    failure_mechanism: CausalFactorRead
    triggers: list[CausalFactorRead]
    amplifying_conditions: list[CausalFactorRead]
    human_assumptions: list[HumanAssumptionRead] = Field(default_factory=list)
    disputed: bool
    discrepancies: list[ConclusionDiscrepancyRead]
    supersedes: SupersededLinkRead | None = None
    superseded_by: SupersededLinkRead | None = None
    history: list[SupersededLinkRead] = Field(default_factory=list)
    authoritative: bool = True
    created_at: datetime


ExportMode = Literal["clean", "audit"]


class PostmortemRead(BaseModel):
    """The structured Postmortem for the Review Surface."""

    id: str
    run_id: str
    incident_title: str
    incident_severity: str | None
    summary: str
    lessons_learned: list[str]
    # A refusal lists the missing evidence and the next steps for collecting it.
    evidence_sufficiency: Literal["sufficient", "insufficient"]
    evidence_gaps: list[str]
    next_validation_steps: list[str]
    # Automated drafts start provisional. Disputing or superseding a finalized
    # conclusion preserves the original judgment for audit.
    conclusion_status: Literal["provisional", "finalized", "disputed", "superseded"]
    composer_version: str
    timeline: list[TimelineEventRead]
    impact_claims: list[ImpactClaimRead]
    hypotheses: list[HypothesisRead]
    conclusion: RootCauseConclusionRead | None = None
    created_at: datetime


class RetrievalTraceChunkRead(BaseModel):
    """One ordered Chunk reference in a Retrieval Trace."""

    chunk_id: str
    artifact_id: str
    sequence: int
    line_start: int
    line_end: int
    cited: bool


class RetrievalTraceRead(BaseModel):
    """The evidence a Reasoning Role received for one substep."""

    id: str
    sequence: int
    role: str
    substep: str
    query: str
    strategy_version: str
    chunk_count: int
    cited_count: int
    chunks: list[RetrievalTraceChunkRead]


class ModelCallRecordRead(BaseModel):
    """Reproducibility metadata for one Reasoning Role invocation."""

    id: str
    sequence: int
    role: str
    substep: str
    prompt_version: str
    schema_version: str
    model_identity: str
    input_hash: str | None
    output_hash: str | None
    usage: dict | None
    outcome: str = "succeeded"
    structured_output: dict | None
    retrieval_trace_id: str | None
    created_at: datetime


class RunDiagnosticsRead(BaseModel):
    """Role invocations and retrieval traces for an analysis run, without raw prompts or
    evidence bodies.
    """

    run_id: str
    model_call_records: list[ModelCallRecordRead]
    retrieval_traces: list[RetrievalTraceRead]


class MarkdownExportCreate(BaseModel):
    """Command payload to render a Markdown export."""

    mode: ExportMode = "clean"


class MarkdownExportRead(BaseModel):
    """A rendered Markdown export: derived from structured data only."""

    run_id: str
    mode: ExportMode
    filename: str
    markdown: str


class ScenarioSummaryRead(BaseModel):
    """A file-based Incident Scenario the demo operator can seed."""

    id: str
    title: str
    severity: str | None
    summary: str | None
    ambiguity_notes: str | None
    evaluation_tags: list[str]
    expected_hypothesis_families: list[str]
    evidence_count: int


class ScenarioSeedRead(BaseModel):
    """Result of seeding a scenario: the created Incident and its started run."""

    scenario_id: str
    incident_id: str
    run_id: str
    run_status: RunStatus


class EvaluationCheckRead(BaseModel):
    """One deterministic check outcome in an Evaluation Run."""

    name: str
    passed: bool
    detail: str


class JudgeScoresRead(BaseModel):
    """Semantic judge rubric scores; never the citation-validity authority."""

    scores: dict[str, int]
    overall: float
    rationale: str


class EvaluationRunCreate(BaseModel):
    """Command payload to run evaluation."""

    scenario_id: str | None = None


class EvaluationRunRead(BaseModel):
    """A persisted evaluation with deterministic checks, optional judge scores and
    observed costs.
    """

    id: str
    # Incident evaluations have no reference postmortem. They carry incident and run
    # IDs alongside the dashboard's scenario columns.
    evaluation_kind: str
    incident_id: str | None
    analysis_run_id: str | None
    scenario_id: str
    scenario_title: str
    status: str
    analysis_run_status: RunStatus
    analysis_mode: str
    passed: bool
    experiment_metadata: ExperimentMetadata
    check_suite_version: str
    judge_version: str | None
    citation_total: int
    citation_verified: int
    model_calls: int
    total_tokens: int
    latency_ms: int
    checks: list[EvaluationCheckRead]
    warning_code_counts: dict[str, int]
    judge_scores: JudgeScoresRead | None
    error: str | None
    created_at: datetime


class InvestigationSummary(BaseModel):
    """The status, result, and totals of one recorded Investigation."""

    id: str
    saved_at: datetime
    status: Literal["concluded", "inconclusive", "failed"]
    result: Hypothesis | Inconclusive | Failed
    step_count: int
    tool_call_count: int
    duration_s: float


class InvestigationRead(InvestigationSummary):
    limits: Limits
    steps: tuple[Step, ...]
    findings: tuple[Finding, ...]


class InvestigationList(BaseModel):
    investigations: list[InvestigationSummary]
    # Names of the files in the folder that are not a valid Trajectory.
    unreadable: list[str]
