from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import (
    ACTION_ITEM_LINK_CHECK,
    ACTION_ITEM_REVIEW_STATUS_CHECK,
    Base,
    CAUSAL_FACTOR_ROLE_CHECK,
    EVIDENCE_REF_OWNER_CHECK,
    EVIDENCE_REF_ROLE_CHECK,
    HYPOTHESIS_CHALLENGE_SEVERITY_CHECK,
)


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    incidents: Mapped[list["Incident"]] = relationship(back_populates="workspace")


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    workspace: Mapped[Workspace] = relationship(back_populates="incidents")
    artifacts: Mapped[list["Artifact"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan", order_by="Artifact.created_at"
    )


class Artifact(Base):
    __tablename__ = "artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    line_count: Mapped[int] = mapped_column(Integer, nullable=False)
    included_in_analysis_run: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    incident: Mapped[Incident] = relationship(back_populates="artifacts")


class AnalysisRun(Base):
    """An asynchronous analysis run started from an Incident."""

    __tablename__ = "analysis_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Store a machine-readable failure code and the failed role without raw incident
    # evidence.
    failure_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    failed_substep: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Instance ownership and lease expiry guard restart reconciliation when multiple
    # backend processes share a database.
    owner_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    pipeline_version: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    model_provider: Mapped[str] = mapped_column(String(64), nullable=False)
    retrieval_strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    chunking_strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    verifier_version: Mapped[str] = mapped_column(String(64), nullable=False)
    # The recorded budget is null on runs created before budgets were tracked.
    reasoning_budget: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    incident: Mapped[Incident] = relationship()
    run_artifacts: Mapped[list["RunArtifact"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="RunArtifact.created_at"
    )
    stage_events: Mapped[list["RunStageEvent"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="RunStageEvent.sequence"
    )
    # Impact belongs to the run and is shared across hypotheses.
    impact_claims: Mapped[list["ImpactClaim"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="ImpactClaim.sequence"
    )
    model_call_records: Mapped[list["ModelCallRecord"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="ModelCallRecord.sequence"
    )
    retrieval_traces: Mapped[list["RetrievalTrace"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="RetrievalTrace.sequence"
    )


class RunArtifact(Base):
    """Immutable reference from an Analysis Run to an included Artifact."""

    __tablename__ = "run_artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    artifact_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run: Mapped[AnalysisRun] = relationship(back_populates="run_artifacts")
    artifact: Mapped[Artifact] = relationship()


class RunStageEvent(Base):
    """A persisted Run Stage Event for run-centric observability."""

    __tablename__ = "run_stage_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Position in the six-stage pipeline (1-based), used as the stable sort key
    # for the status page even before timestamps differ.
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    stage: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    # Attempt 2 is the stage's single retry.
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Usage is optional when a model or stage reports no token counts.
    usage: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    warning_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run: Mapped[AnalysisRun] = relationship(back_populates="stage_events")


class EvidenceChunk(Base):
    """A persisted normalized evidence chunk for one Analysis Run."""

    __tablename__ = "evidence_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    artifact_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    line_start: Mapped[int] = mapped_column(Integer, nullable=False)
    line_end: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    chunking_strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run: Mapped[AnalysisRun] = relationship()
    artifact: Mapped[Artifact] = relationship()


class RetrievalTrace(Base):
    """The evidence a Reasoning Role received for one substep."""

    __tablename__ = "retrieval_traces"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Monotonic order of provenance within the run so the diagnostics view can
    # present substeps in execution order without relying on timestamps.
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    substep: Mapped[str] = mapped_column(String(128), nullable=False)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    strategy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_refs: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run: Mapped[AnalysisRun] = relationship(back_populates="retrieval_traces")


class ModelCallRecord(Base):
    """Reproducibility metadata for one Reasoning Role invocation."""

    __tablename__ = "model_call_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    substep: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    model_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    # Null for a deterministic role and for a model that reports no usage.
    input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    output_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    usage: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, default="succeeded")
    # The validated structured output the role returned (a Role Handoff): the
    # model's own assertions and line-range citations, never Artifact text.
    structured_output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    retrieval_trace_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("retrieval_traces.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run: Mapped[AnalysisRun] = relationship(back_populates="model_call_records")
    retrieval_trace: Mapped["RetrievalTrace | None"] = relationship()


class TimelineEvent(Base):
    """A time-anchored event extracted from a run's normalized evidence."""

    __tablename__ = "timeline_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Stable display/sort order assigned at extraction time (chronological with
    # normalized events first, then inferred). Distinct from the timestamp so the
    # status page has a deterministic order even for unparseable timestamps.
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    normalized_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    original_ts_text: Mapped[str | None] = mapped_column(String(128), nullable=True)
    uncertain: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run: Mapped[AnalysisRun] = relationship()
    evidence_refs: Mapped[list["EvidenceRef"]] = relationship(
        back_populates="timeline_event",
        cascade="all, delete-orphan",
        order_by="EvidenceRef.line_start",
    )


class Hypothesis(Base):
    """A ranked RCA Hypothesis generated for ambiguous incident evidence."""

    __tablename__ = "hypotheses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Keep generation order for audit after challenges change the advisory ranking.
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    # Advisory rank starts at one and remains null until ranking completes. The
    # rationale explains the ordering.
    advisory_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ranking_rationale: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Both origins follow the same evidence and review checks.
    origin: Mapped[str] = mapped_column(String(16), nullable=False, default="initial")
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    # Uncited hypotheses remain available for review as assumptions.
    assumption: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # A review decision never changes the generated claim.
    review_status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    # Open questions and how to confirm/refute the hypothesis. These are reviewer
    # context, not factual incident claims, so they are plain string lists rather than
    # cited claims.
    unknowns: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    validation_steps: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # The flagging stage can revise this derived support verdict.
    support_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unevaluated")
    support_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run: Mapped[AnalysisRun] = relationship()
    evidence_refs: Mapped[list["EvidenceRef"]] = relationship(
        back_populates="hypothesis",
        cascade="all, delete-orphan",
        order_by="(EvidenceRef.role, EvidenceRef.line_start)",
    )
    action_items: Mapped[list["ActionItem"]] = relationship(
        back_populates="hypothesis",
        cascade="all, delete-orphan",
        order_by="ActionItem.sequence",
    )
    reviewer_notes: Mapped[list["ReviewerNote"]] = relationship(
        back_populates="hypothesis",
        cascade="all, delete-orphan",
        order_by="ReviewerNote.created_at",
    )
    # Clearing hypotheses for a retry also clears their challenges and counterclaims.
    challenge: Mapped["HypothesisChallenge | None"] = relationship(
        back_populates="hypothesis",
        cascade="all, delete-orphan",
        uselist=False,
    )


class HypothesisChallenge(Base):
    """A persisted falsification review of one RCA Hypothesis."""

    __tablename__ = "hypothesis_challenges"
    __table_args__ = (
        CheckConstraint(
            HYPOTHESIS_CHALLENGE_SEVERITY_CHECK,
            name="ck_hypothesis_challenges_severity",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # Denormalized run id so the falsifier substep's output is queryable per run
    # (audit / stage-4 citation walk) without joining through the hypothesis.
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    hypothesis_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("hypotheses.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    # The specific hypothesis claim the falsifier challenged.
    challenged_claim: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    # Evidence gaps and tests suggest follow-up work and require no citations.
    evidence_gaps: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    falsification_tests: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    falsifier_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    hypothesis: Mapped["Hypothesis"] = relationship(back_populates="challenge")
    counterclaims: Mapped[list["Counterclaim"]] = relationship(
        back_populates="challenge",
        cascade="all, delete-orphan",
        order_by="Counterclaim.sequence",
    )


class Counterclaim(Base):
    """A factual statement in a Hypothesis Challenge that weakens it."""

    __tablename__ = "counterclaims"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    challenge_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("hypothesis_challenges.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    # An uncited counterclaim remains visible as an assumption.
    assumption: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    challenge: Mapped[HypothesisChallenge] = relationship(back_populates="counterclaims")
    evidence_refs: Mapped[list["EvidenceRef"]] = relationship(
        back_populates="counterclaim",
        cascade="all, delete-orphan",
        order_by="EvidenceRef.line_start",
    )


class ReviewerNote(Base):
    """A human-authored review annotation separate from generated claims."""

    __tablename__ = "reviewer_notes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    hypothesis_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("hypotheses.id", ondelete="CASCADE"), nullable=True, index=True
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run: Mapped[AnalysisRun] = relationship()
    hypothesis: Mapped[Hypothesis | None] = relationship(back_populates="reviewer_notes")


class ImpactClaim(Base):
    """A run-level, evidence-backed statement of incident impact."""

    __tablename__ = "impact_claims"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    assumption: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    support_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unevaluated")
    support_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run: Mapped[AnalysisRun] = relationship(back_populates="impact_claims")
    evidence_refs: Mapped[list["EvidenceRef"]] = relationship(
        back_populates="impact_claim",
        cascade="all, delete-orphan",
        order_by="EvidenceRef.line_start",
    )


class ActionItem(Base):
    """A generated Remediation Proposal with a human decision overlay."""

    __tablename__ = "action_items"
    __table_args__ = (
        CheckConstraint(ACTION_ITEM_REVIEW_STATUS_CHECK, name="ck_action_items_review_status"),
        CheckConstraint(ACTION_ITEM_LINK_CHECK, name="ck_action_items_accepted_link"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    hypothesis_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("hypotheses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    # Review decisions leave the generated proposal text intact.
    review_status: Mapped[str] = mapped_column(String(16), nullable=False, default="proposed")
    decision_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by_principal: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decided_by_display: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Link target for an accepted proposal (exactly one set when accepted, both
    # null otherwise — enforced by ck_action_items_accepted_link). SET NULL on
    # delete so a (rare, pre-success) target removal degrades gracefully rather
    # than orphaning; post-decision the targets are immutable in practice.
    causal_factor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("causal_factors.id", ondelete="SET NULL"), nullable=True, index=True
    )
    evidence_gap_challenge_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("hypothesis_challenges.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # A gap has no separate database row. Its stable address is the challenge ID and
    # the list index.
    evidence_gap_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    hypothesis: Mapped[Hypothesis] = relationship(back_populates="action_items")
    evidence_refs: Mapped[list["EvidenceRef"]] = relationship(
        back_populates="action_item",
        cascade="all, delete-orphan",
        order_by="EvidenceRef.line_start",
    )
    causal_factor: Mapped["CausalFactor | None"] = relationship()
    evidence_gap_challenge: Mapped["HypothesisChallenge | None"] = relationship()


class Postmortem(Base):
    """The structured Postmortem composed for one Analysis Run."""

    __tablename__ = "postmortems"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("analysis_runs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    # Reflective follow-ups, stored as a JSON string list like a hypothesis's
    # unknowns; not Major Claims, so they carry no citations.
    lessons_learned: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # The draft needs at least one hypothesis backed by cited evidence. On refusal it
    # records what is missing and what to collect next.
    evidence_sufficiency: Mapped[str] = mapped_column(String(16), nullable=False, default="sufficient")
    evidence_gaps: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    next_validation_steps: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # The automated pipeline produces provisional drafts. Only human finalization
    # establishes a conclusion.
    conclusion_status: Mapped[str] = mapped_column(String(16), nullable=False, default="provisional")
    composer_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run: Mapped[AnalysisRun] = relationship()


class RootCauseConclusion(Base):
    """A reviewer's finalized, evidence-governed causal account."""

    __tablename__ = "root_cause_conclusions"
    __table_args__ = (
        # Only one original conclusion can exist per run. Revisions have a predecessor
        # and may share that run.
        Index(
            "ux_root_cause_conclusions_run_id",
            "run_id",
            unique=True,
            sqlite_where=text("supersedes_id IS NULL"),
            postgresql_where=text("supersedes_id IS NULL"),
        ),
        # A predecessor has at most one successor, keeping each revision chain linear.
        Index(
            "ux_root_cause_conclusions_supersedes_id",
            "supersedes_id",
            unique=True,
            sqlite_where=text("supersedes_id IS NOT NULL"),
            postgresql_where=text("supersedes_id IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # The partial unique index in __table_args__ covers original-conclusion run
    # lookups; a plain index keeps successor/representative lookups fast too.
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Original conclusions have no predecessor or resolved discrepancy. RESTRICT
    # preserves the revision chain.
    supersedes_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("root_cause_conclusions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    superseded_discrepancy_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("conclusion_discrepancies.id", ondelete="RESTRICT"),
        nullable=True,
    )
    # The reviewer's structured causal narrative. Not a generated Major Claim — the
    # evidence trust floor lives on the linked hypotheses' citations — so it carries
    # no EvidenceRefs of its own.
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    finalized_by_principal: Mapped[str] = mapped_column(String(255), nullable=False)
    finalized_by_display: Mapped[str | None] = mapped_column(String(255), nullable=True)
    finalized_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    run: Mapped[AnalysisRun] = relationship()
    supersedes: Mapped["RootCauseConclusion | None"] = relationship(
        remote_side="RootCauseConclusion.id",
        foreign_keys="RootCauseConclusion.supersedes_id",
        back_populates="superseded_by",
    )
    superseded_by: Mapped["RootCauseConclusion | None"] = relationship(
        back_populates="supersedes",
        foreign_keys="RootCauseConclusion.supersedes_id",
        uselist=False,
    )
    superseded_discrepancy: Mapped["ConclusionDiscrepancy | None"] = relationship(
        foreign_keys="RootCauseConclusion.superseded_discrepancy_id",
    )
    factors: Mapped[list["CausalFactor"]] = relationship(
        back_populates="conclusion",
        cascade="all, delete-orphan",
        order_by="(CausalFactor.role, CausalFactor.sequence)",
    )
    # Derive disputes from append-only discrepancy records so finalized conclusions
    # stay immutable.
    discrepancies: Mapped[list["ConclusionDiscrepancy"]] = relationship(
        back_populates="conclusion",
        # Specify the foreign key because the conclusion also links to the discrepancy
        # its revision resolved.
        foreign_keys="ConclusionDiscrepancy.conclusion_id",
        cascade="all, delete-orphan",
        order_by="ConclusionDiscrepancy.created_at",
    )
    # Store reviewer assumptions separately from evidence-backed factors.
    human_assumptions: Mapped[list["HumanAssumption"]] = relationship(
        back_populates="conclusion",
        cascade="all, delete-orphan",
        order_by="HumanAssumption.sequence",
    )


class CausalFactor(Base):
    """An accepted RCA Hypothesis included in a Root Cause Conclusion."""

    __tablename__ = "causal_factors"
    __table_args__ = (
        CheckConstraint(CAUSAL_FACTOR_ROLE_CHECK, name="ck_causal_factors_role"),
        # A hypothesis plays at most one causal role in a given conclusion.
        UniqueConstraint(
            "conclusion_id", "hypothesis_id", name="uq_causal_factors_unique_hypothesis"
        ),
        # Exactly one Failure Mechanism per conclusion: a partial unique index gives
        # at-most-one on both SQLite and PostgreSQL; the service enforces at-least-one.
        Index(
            "uq_causal_factors_one_failure_mechanism",
            "conclusion_id",
            unique=True,
            sqlite_where=text("role = 'failure_mechanism'"),
            postgresql_where=text("role = 'failure_mechanism'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    conclusion_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("root_cause_conclusions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # RESTRICT preserves the source hypothesis for a finalized conclusion.
    hypothesis_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("hypotheses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # failure_mechanism | trigger | amplifying_condition (enforced by the CHECK).
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    # Display/sort order within a role so repeatable Triggers / Amplifying
    # Conditions render in the order the reviewer chose them.
    sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # A partially supported factor requires the reviewer's explanation of its
    # remaining uncertainty.
    partial_support_acknowledgment: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Choosing a critically challenged failure mechanism requires an explicit reviewer
    # override.
    critical_challenge_override: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    conclusion: Mapped[RootCauseConclusion] = relationship(back_populates="factors")
    hypothesis: Mapped["Hypothesis"] = relationship()


class ConclusionDiscrepancy(Base):
    """An append-only human flag that a Root Cause Conclusion has a problem."""

    __tablename__ = "conclusion_discrepancies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    conclusion_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("root_cause_conclusions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Denormalized run id so a run's dispute state is queryable without joining
    # through the conclusion, mirroring HypothesisChallenge.run_id.
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # The human-authored account of what is wrong with the conclusion. Not a
    # generated Major Claim — it carries no EvidenceRefs.
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    raised_by_principal: Mapped[str] = mapped_column(String(255), nullable=False)
    raised_by_display: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    conclusion: Mapped[RootCauseConclusion] = relationship(
        back_populates="discrepancies",
        foreign_keys="ConclusionDiscrepancy.conclusion_id",
    )


class HumanAssumption(Base):
    """A reviewer-authored, explicitly labeled belief recorded with a conclusion."""

    __tablename__ = "human_assumptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    conclusion_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("root_cause_conclusions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Display/sort order so assumptions render in the order the reviewer entered them.
    sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # The reviewer's belief. Not a generated Major Claim and not evidence-backed, so
    # it carries no EvidenceRefs and is always rendered as an explicit assumption.
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    conclusion: Mapped[RootCauseConclusion] = relationship(back_populates="human_assumptions")


class EvaluationRun(Base):
    """A recorded evaluation of one scenario fixture."""

    __tablename__ = "evaluation_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    scenario_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    scenario_title: Mapped[str] = mapped_column(String(255), nullable=False)
    # Incident evaluations have no ground truth. Mirror the incident identity in the
    # scenario columns for older dashboard readers.
    evaluation_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="scenario")
    # Set only for an incident evaluation: the evaluated Incident and Analysis Run.
    incident_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    analysis_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # Evaluation execution status, distinct from the underlying run's status.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="succeeded")
    analysis_run_status: Mapped[str] = mapped_column(String(16), nullable=False)
    # Historical runs use the default multi-pass configuration.
    analysis_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="multi_pass")
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    pipeline_version: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    model_provider: Mapped[str] = mapped_column(String(64), nullable=False)
    retrieval_strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    chunking_strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    verifier_version: Mapped[str] = mapped_column(String(64), nullable=False)
    # Null when no judge ran (no model configured). The deterministic floor stands
    # on its own without it.
    judge_version: Mapped[str | None] = mapped_column(String(64), nullable=True)

    citation_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    citation_verified: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Historical runs without cost records default to zero.
    model_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Deterministic check results: [{"name", "passed", "detail"}].
    checks: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    # Warning Code counts aggregated across the run's stage events: {code: count}.
    warning_code_counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Judge rubric scores: {"scores": {...}, "overall": float, "rationale": str}
    # or null when no judge ran.
    judge_scores: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class EvidenceRef(Base):
    """A relational citation to an exact Artifact line range."""

    __tablename__ = "evidence_refs"
    __table_args__ = (
        CheckConstraint(
            EVIDENCE_REF_OWNER_CHECK,
            name="ck_evidence_refs_exactly_one_owner",
        ),
        CheckConstraint(
            EVIDENCE_REF_ROLE_CHECK,
            name="ck_evidence_refs_allowed_role",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    timeline_event_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("timeline_events.id", ondelete="CASCADE"), nullable=True, index=True
    )
    hypothesis_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("hypotheses.id", ondelete="CASCADE"), nullable=True, index=True
    )
    impact_claim_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("impact_claims.id", ondelete="CASCADE"), nullable=True, index=True
    )
    action_item_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("action_items.id", ondelete="CASCADE"), nullable=True, index=True
    )
    counterclaim_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("counterclaims.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # Non-hypothesis citations default to supporting.
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="supporting")
    artifact_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    line_start: Mapped[int] = mapped_column(Integer, nullable=False)
    line_end: Mapped[int] = mapped_column(Integer, nullable=False)
    snippet: Mapped[str] = mapped_column(Text, nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    # References start unverified. The citation stage updates their integrity status.
    verifier_status: Mapped[str] = mapped_column(String(24), nullable=False, default="unverified")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    timeline_event: Mapped["TimelineEvent"] = relationship(back_populates="evidence_refs")
    hypothesis: Mapped["Hypothesis"] = relationship(back_populates="evidence_refs")
    impact_claim: Mapped["ImpactClaim"] = relationship(back_populates="evidence_refs")
    action_item: Mapped["ActionItem"] = relationship(back_populates="evidence_refs")
    counterclaim: Mapped["Counterclaim"] = relationship(back_populates="evidence_refs")
    artifact: Mapped[Artifact] = relationship()
