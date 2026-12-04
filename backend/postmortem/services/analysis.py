from __future__ import annotations

import ctypes
import logging
import os
import socket
import sys
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..chunking import ChunkingStrategy, SourceAwareLineWindowChunker
from ..config import DEFAULT_EXPERIMENT_METADATA
from ..drafting import PostmortemComposer
from ..falsification import Falsifier
from ..incident_facts import IncidentFactExtractor
from ..llm import LLMClient
from ..ranking import AdvisoryRanker
from ..logging import log_event
from ..models import (
    AnalysisRun,
    Artifact,
    Hypothesis,
    ImpactClaim,
    ModelCallRecord,
    Postmortem,
    RetrievalTrace,
    ReviewerNote,
    RootCauseConclusion,
    RunArtifact,
    RunStageEvent,
    TimelineEvent,
)
from ..pipeline import FAILURE_SERVER_RESTARTED, RUN_STAGES
from ..rca import PROMPT_VERSION
from ..reasoning import DEFAULT_REASONING_BUDGET, ReasoningBudget
from ..retrieval import (
    RETRIEVAL_STRATEGY_VERSION,
    DeterministicChunkArtifactRetrievalStrategy,
    RetrievalStrategy,
)
from ..schemas import (
    AnalysisRunCreate,
    RetrievalBudgetArtifactBreakdown,
    RetrievalBudgetExceededDetail,
    ReviewerNoteCreate,
)
from ..verification import (
    CITATION_VERIFIER_VERSION,
    CLAIM_SUPPORT_VERIFIER_VERSION,
    ClaimSupportVerifier,
)
from .artifacts import ArtifactNotFoundError
from .incidents import IncidentService
from .run_executor import RunExecutor, StagedRunExecutor, StageFailedError, StageRecorder
from .stages import PipelineStageRunner


class AnalysisRunNotFoundError(LookupError):
    pass


class HypothesisNotFoundError(LookupError):
    pass


class PostmortemNotFoundError(LookupError):
    """Raised when a run has not yet produced a structured Postmortem."""


class NoArtifactsError(ValueError):
    """Raised when a run is started with no Artifacts to analyze."""


class RetrievalBudgetExceededError(ValueError):
    """Raised when deterministic preflight shows selected artifacts exceed the retrieval chunk budget."""

    def __init__(
        self,
        *,
        limit: int,
        actual_chunks: int,
        chunking_strategy: str,
        artifacts: list[dict[str, object]],
    ) -> None:
        self.code = "retrieval_budget_exceeded"
        self.budget = "max_retrieval_chunks_per_role"
        self.limit = limit
        self.actual_chunks = actual_chunks
        self.chunking_strategy = chunking_strategy
        self.artifacts = artifacts
        top = ", ".join(
            f"{item['source_name']} ({item['chunk_count']} chunks)"
            for item in artifacts[:3]
        )
        suffix = f" Largest contributors: {top}." if top else ""
        self.message = (
            f"Selected evidence produces {actual_chunks} chunks under {chunking_strategy}, "
            f"exceeding the {self.budget} limit of {limit}.{suffix} "
            "Deselect or split oversized artifact(s) and retry."
        )
        super().__init__(self.message)

    def to_detail(self) -> dict[str, object]:
        return RetrievalBudgetExceededDetail(
            code=self.code,
            message=self.message,
            budget=self.budget,
            limit=self.limit,
            actual_chunks=self.actual_chunks,
            chunking_strategy=self.chunking_strategy,
            artifacts=[RetrievalBudgetArtifactBreakdown(**item) for item in self.artifacts],
        ).model_dump()


# A review decision changes the hypothesis status while preserving the generated claim.
HYPOTHESIS_REVIEW_STATUSES: frozenset[str] = frozenset({"accepted", "rejected", "proposed"})
RUN_LEASE_TTL_SECONDS = 60
logger = logging.getLogger("postmortem.analysis")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def make_instance_id() -> str:
    """Return a unique identifier encoding host, PID, and random token for one app process."""
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:12]}"


def _parse_owner_host_pid(owner_id: str | None) -> tuple[str, int] | None:
    if not owner_id:
        return None
    parts = owner_id.rsplit(":", 2)
    if len(parts) != 3:
        return None
    host, pid_text, _ = parts
    try:
        pid = int(pid_text)
    except ValueError:
        return None
    if not host or pid <= 0:
        return None
    return host, pid


def _is_process_alive(pid: int) -> bool:
    """Check whether a local OS process ID is still running."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        process_query_limited_information = 0x1000
        still_active = 259
        error_access_denied = 5
        handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
        if not handle:
            return ctypes.get_last_error() == error_access_denied
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return True
            return exit_code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class AnalysisService:
    """Create runs, lock their evidence, and manage pipeline execution and review."""

    def __init__(
        self,
        session: Session,
        executor: RunExecutor | None = None,
        llm_client: LLMClient | None = None,
        claim_support_verifier: ClaimSupportVerifier | None = None,
        postmortem_composer: PostmortemComposer | None = None,
        retrieval_strategy: RetrievalStrategy | None = None,
        incident_fact_extractor: IncidentFactExtractor | None = None,
        falsifier: Falsifier | None = None,
        advisory_ranker: AdvisoryRanker | None = None,
        reasoning_budget: ReasoningBudget | None = None,
        falsification_enabled: bool = True,
        chunker: ChunkingStrategy | None = None,
        owner_id: str | None = None,
        lease_ttl_seconds: int = RUN_LEASE_TTL_SECONDS,
    ) -> None:
        self._session = session
        self._llm_client = llm_client
        # The evaluation baseline disables falsification. Product runs enable it.
        self._falsification_enabled = falsification_enabled
        self._reasoning_budget = reasoning_budget or DEFAULT_REASONING_BUDGET
        self._chunker: ChunkingStrategy = chunker or SourceAwareLineWindowChunker()
        self._retrieval_strategy = retrieval_strategy
        self._owner_id = owner_id
        self._lease_ttl_seconds = lease_ttl_seconds
        self._has_custom_executor = executor is not None
        self._retrieval_strategy_version = (
            retrieval_strategy.version
            if retrieval_strategy is not None
            else RETRIEVAL_STRATEGY_VERSION
        )
        self._claim_support_verifier_version = (
            claim_support_verifier.version
            if claim_support_verifier is not None
            else CLAIM_SUPPORT_VERIFIER_VERSION
        )
        self._executor = executor or StagedRunExecutor(
            stage_runner=PipelineStageRunner(
                session,
                chunker=self._chunker,
                llm_client=llm_client,
                claim_support_verifier=claim_support_verifier,
                postmortem_composer=postmortem_composer,
                retrieval_strategy=retrieval_strategy,
                incident_fact_extractor=incident_fact_extractor,
                falsifier=falsifier,
                advisory_ranker=advisory_ranker,
                reasoning_budget=self._reasoning_budget,
                falsification_enabled=falsification_enabled,
            )
        )

    def start_run(
        self,
        incident_id: str,
        payload: AnalysisRunCreate,
        *,
        execute_inline: bool = True,
    ) -> AnalysisRun:
        log_event(
            logger,
            logging.INFO,
            "analysis_run_create_requested",
            incident_id=incident_id,
            selected_artifacts=("all" if payload.artifact_ids is None else len(payload.artifact_ids)),
            execute_inline=execute_inline,
        )
        IncidentService(self._session).get(incident_id)
        artifacts = self._resolve_artifacts(incident_id, payload.artifact_ids)
        self._validate_deterministic_retrieval_budget(artifacts)

        # Snapshot each strategy version when the run is created so evaluations can compare
        # like runs.
        metadata = {
            **DEFAULT_EXPERIMENT_METADATA,
            "chunking_strategy": self._chunker.version,
            "retrieval_strategy": self._retrieval_strategy_version,
            "verifier_version": f"{CITATION_VERIFIER_VERSION}+{self._claim_support_verifier_version}",
        }
        if self._llm_client is not None:
            metadata["model_provider"] = self._llm_client.label
            metadata["prompt_version"] = PROMPT_VERSION
        lease_expires_at = (
            _utcnow() + timedelta(seconds=self._lease_ttl_seconds)
            if not execute_inline and self._owner_id is not None
            else None
        )
        run = AnalysisRun(
            incident_id=incident_id,
            status="queued",
            owner_id=self._owner_id if not execute_inline else None,
            lease_expires_at=lease_expires_at,
            reasoning_budget=self._reasoning_budget.as_metadata(),
            **metadata,
        )
        self._session.add(run)
        self._session.flush()

        # Lock artifact bodies before the first stage so cited lines remain stable.
        for artifact in artifacts:
            self._session.add(RunArtifact(run_id=run.id, artifact_id=artifact.id))
            artifact.included_in_analysis_run = True
        self._session.flush()
        log_event(
            logger,
            logging.INFO,
            "analysis_run_created",
            run_id=run.id,
            incident_id=incident_id,
            artifact_count=len(artifacts),
            model_provider=metadata["model_provider"],
            retrieval_strategy=metadata["retrieval_strategy"],
            chunking_strategy=metadata["chunking_strategy"],
            verifier_version=metadata["verifier_version"],
        )

        if execute_inline:
            self.execute_run(run.id)
        return run

    def execute_run(self, run_id: str, *, commit_progress: bool = False) -> AnalysisRun:
        log_event(logger, logging.INFO, "analysis_run_execute_requested", run_id=run_id)
        run = self._session.get(AnalysisRun, run_id)
        if run is None:
            log_event(logger, logging.WARNING, "analysis_run_execute_missing", run_id=run_id)
            raise AnalysisRunNotFoundError(run_id)
        if run.status in {"running", "succeeded", "failed"}:
            log_event(
                logger,
                logging.INFO,
                "analysis_run_execute_skipped",
                run_id=run.id,
                status=run.status,
            )
            return run
        self._execute(run, commit_progress=commit_progress)
        return run

    def get_run(self, incident_id: str, run_id: str) -> AnalysisRun:
        IncidentService(self._session).get(incident_id)
        run = self._session.get(AnalysisRun, run_id)
        if run is None or run.incident_id != incident_id:
            raise AnalysisRunNotFoundError(run_id)
        return run

    def list_runs(self, incident_id: str) -> list[AnalysisRun]:
        IncidentService(self._session).get(incident_id)
        stmt = (
            select(AnalysisRun)
            .where(AnalysisRun.incident_id == incident_id)
            .order_by(AnalysisRun.created_at.desc())
        )
        return list(self._session.scalars(stmt))

    def list_timeline(self, incident_id: str, run_id: str) -> list[TimelineEvent]:
        """Return timeline events and their citations in run order."""
        self.get_run(incident_id, run_id)
        stmt = (
            select(TimelineEvent)
            .where(TimelineEvent.run_id == run_id)
            .order_by(TimelineEvent.sequence.asc())
        )
        return list(self._session.scalars(stmt))

    def list_impact_claims(self, incident_id: str, run_id: str) -> list[ImpactClaim]:
        """Return impact claims once per run, with their source references."""
        self.get_run(incident_id, run_id)
        stmt = (
            select(ImpactClaim)
            .where(ImpactClaim.run_id == run_id)
            .order_by(ImpactClaim.sequence.asc())
        )
        return list(self._session.scalars(stmt))

    def list_hypotheses(self, incident_id: str, run_id: str) -> list[Hypothesis]:
        """Return this run's hypotheses in review order with their citations."""
        self.get_run(incident_id, run_id)
        return list(self._session.scalars(_hypotheses_in_advisory_order(run_id)))

    def get_postmortem(self, incident_id: str, run_id: str) -> Postmortem:
        """Return the run's draft, or raise if the drafting stage has not produced one."""
        self.get_run(incident_id, run_id)
        postmortem = self._session.scalar(
            select(Postmortem).where(Postmortem.run_id == run_id)
        )
        if postmortem is None:
            raise PostmortemNotFoundError(run_id)
        return postmortem

    def get_postmortem_document(self, incident_id: str, run_id: str) -> dict:
        """Assemble the draft, timeline, impact, hypotheses, and current conclusion for
        display.
        """
        postmortem = self.get_postmortem(incident_id, run_id)
        timeline = list(
            self._session.scalars(
                select(TimelineEvent)
                .where(TimelineEvent.run_id == run_id)
                .order_by(TimelineEvent.sequence.asc())
            )
        )
        impact_claims = list(
            self._session.scalars(
                select(ImpactClaim)
                .where(ImpactClaim.run_id == run_id)
                .order_by(ImpactClaim.sequence.asc())
            )
        )
        hypotheses = list(self._session.scalars(_hypotheses_in_advisory_order(run_id)))
        # After a reinterpretation, show the latest conclusion for this run.
        from .conclusions import representative_conclusion

        run_conclusions = list(
            self._session.scalars(
                select(RootCauseConclusion).where(RootCauseConclusion.run_id == run_id)
            )
        )
        conclusion = representative_conclusion(run_conclusions, run_id)
        return postmortem_read(
            postmortem,
            postmortem.run.incident,
            timeline,
            impact_claims,
            hypotheses,
            conclusion=conclusion,
        )

    def get_run_diagnostics(self, incident_id: str, run_id: str) -> dict:
        """Return ordered model-call records and retrieval traces for this incident's run."""
        self.get_run(incident_id, run_id)
        records = list(
            self._session.scalars(
                select(ModelCallRecord)
                .where(ModelCallRecord.run_id == run_id)
                .order_by(ModelCallRecord.sequence.asc())
            )
        )
        traces = list(
            self._session.scalars(
                select(RetrievalTrace)
                .where(RetrievalTrace.run_id == run_id)
                .order_by(RetrievalTrace.sequence.asc())
            )
        )
        return run_diagnostics_read(run_id, records, traces)

    def review_hypothesis(
        self, incident_id: str, run_id: str, hypothesis_id: str, decision: str
    ) -> Hypothesis:
        """Record the reviewer's decision while preserving the generated claim."""
        self.get_run(incident_id, run_id)
        hypothesis = self._session.get(Hypothesis, hypothesis_id)
        if hypothesis is None or hypothesis.run_id != run_id:
            raise HypothesisNotFoundError(hypothesis_id)
        if decision not in HYPOTHESIS_REVIEW_STATUSES:
            raise ValueError(f"invalid review decision: {decision}")
        hypothesis.review_status = decision
        self._session.flush()
        log_event(
            logger,
            logging.INFO,
            "hypothesis_review_recorded",
            run_id=run_id,
            incident_id=incident_id,
            hypothesis_id=hypothesis_id,
            decision=decision,
        )
        return hypothesis

    def add_reviewer_note(
        self, incident_id: str, run_id: str, payload: ReviewerNoteCreate
    ) -> ReviewerNote:
        """Add a reviewer note without changing the generated claim."""
        self.get_run(incident_id, run_id)
        hypothesis = None
        if payload.hypothesis_id is not None:
            hypothesis = self._session.get(Hypothesis, payload.hypothesis_id)
            if hypothesis is None or hypothesis.run_id != run_id:
                raise HypothesisNotFoundError(payload.hypothesis_id)
        body = payload.body.strip()
        if not body:
            raise ValueError("reviewer note body cannot be blank")
        note = ReviewerNote(run_id=run_id, hypothesis_id=payload.hypothesis_id, body=body)
        if hypothesis is None:
            self._session.add(note)
        else:
            hypothesis.reviewer_notes.append(note)
        self._session.flush()
        log_event(
            logger,
            logging.INFO,
            "reviewer_note_added",
            run_id=run_id,
            incident_id=incident_id,
            hypothesis_id=payload.hypothesis_id,
            body_chars=len(body),
        )
        return note

    def _resolve_artifacts(
        self, incident_id: str, artifact_ids: list[str] | None
    ) -> list[Artifact]:
        if artifact_ids is None:
            stmt = (
                select(Artifact)
                .where(Artifact.incident_id == incident_id)
                .order_by(Artifact.created_at.asc())
            )
            artifacts = list(self._session.scalars(stmt))
        else:
            deduped_ids = list(dict.fromkeys(artifact_ids))
            artifacts = []
            for artifact_id in deduped_ids:
                artifact = self._session.get(Artifact, artifact_id)
                if artifact is None or artifact.incident_id != incident_id:
                    raise ArtifactNotFoundError(artifact_id)
                artifacts.append(artifact)

        if not artifacts:
            raise NoArtifactsError(incident_id)
        return artifacts

    def _retrieval_deterministically_loads_all_chunks(self) -> bool:
        """True when active execution uses the default all-chunks deterministic strategy."""
        if self._has_custom_executor:
            return False
        return (
            self._retrieval_strategy is None
            or type(self._retrieval_strategy) is DeterministicChunkArtifactRetrievalStrategy
        )

    def _validate_deterministic_retrieval_budget(self, artifacts: list[Artifact]) -> None:
        """Run exact chunking preflight before creating a run or locking artifacts."""
        if not self._retrieval_deterministically_loads_all_chunks():
            return
        limit = self._reasoning_budget.max_retrieval_chunks_per_role
        breakdown: list[dict[str, object]] = []
        total_chunks = 0
        for index, artifact in enumerate(artifacts):
            chunk_count = len(
                self._chunker.chunk(artifact.source_type, artifact.source_name, artifact.body)
            )
            total_chunks += chunk_count
            breakdown.append(
                {
                    "artifact_id": artifact.id,
                    "source_name": artifact.source_name,
                    "source_type": artifact.source_type,
                    "line_count": artifact.line_count,
                    "chunk_count": chunk_count,
                    "exceeds_limit": chunk_count > limit,
                    "_order": index,
                }
            )
        if total_chunks > limit:
            breakdown.sort(key=lambda item: (-int(item["chunk_count"]), int(item["_order"])))
            for item in breakdown:
                item.pop("_order", None)
            log_event(
                logger,
                logging.WARNING,
                "analysis_run_preflight_budget_exceeded",
                limit=limit,
                actual_chunks=total_chunks,
                chunking_strategy=self._chunker.version,
                artifact_count=len(artifacts),
            )
            raise RetrievalBudgetExceededError(
                limit=limit,
                actual_chunks=total_chunks,
                chunking_strategy=self._chunker.version,
                artifacts=breakdown,
            )

    def _execute(self, run: AnalysisRun, *, commit_progress: bool = False) -> None:
        started = _utcnow()
        run_id = run.id
        incident_id = run.incident_id
        claim_conditions = [AnalysisRun.id == run_id, AnalysisRun.status == "queued"]
        claim_values: dict[str, object] = {
            "status": "running",
            "started_at": started,
            "updated_at": started,
        }
        if self._owner_id is not None:
            claim_conditions.append(
                (AnalysisRun.owner_id.is_(None)) | (AnalysisRun.owner_id == self._owner_id)
            )
            claim_values["owner_id"] = self._owner_id
            claim_values["lease_expires_at"] = started + timedelta(seconds=self._lease_ttl_seconds)
        # Atomically claim queued -> running so concurrent callers cannot duplicate paid work.
        claimed = self._session.execute(
            update(AnalysisRun)
            .where(*claim_conditions)
            .values(**claim_values)
            .execution_options(synchronize_session="fetch")
        )
        if claimed.rowcount != 1:
            self._session.refresh(run)
            log_event(
                logger,
                logging.INFO,
                "analysis_run_execute_skipped",
                run_id=run_id,
                status=run.status,
            )
            return
        self._session.flush()
        if commit_progress:
            self._session.commit()
        log_event(
            logger,
            logging.INFO,
            "analysis_run_started",
            run_id=run_id,
            incident_id=incident_id,
            commit_progress=commit_progress,
        )
        recorder = StageRecorder(self._session, run, commit_on_change=commit_progress)
        try:
            self._executor.execute(run, recorder)
        except Exception as exc:
            # Preserve earlier stage events and evidence locks so a failed run remains
            # inspectable. If the session became unflushable, roll back and persist the
            # terminal failed state on a fresh transaction without clobbering an
            # externally reconciled run.
            failure_error = str(exc) or exc.__class__.__name__
            failure_code = exc.failure_code if isinstance(exc, StageFailedError) else None
            failed_substep = exc.failed_substep if isinstance(exc, StageFailedError) else None
            completed_at = _utcnow()
            failure_conditions = [AnalysisRun.id == run_id, AnalysisRun.status == "running"]
            if self._owner_id is not None:
                failure_conditions.append(
                    (AnalysisRun.owner_id.is_(None)) | (AnalysisRun.owner_id == self._owner_id)
                )
            try:
                if not self._session.is_active:
                    raise RuntimeError("session requires rollback")
                failed_update = self._session.execute(
                    update(AnalysisRun)
                    .where(*failure_conditions)
                    .values(
                        status="failed",
                        error=failure_error,
                        failure_code=failure_code,
                        failed_substep=failed_substep,
                        completed_at=completed_at,
                        updated_at=completed_at,
                        lease_expires_at=None,
                    )
                    .execution_options(synchronize_session="fetch")
                )
                if failed_update.rowcount != 1:
                    self._session.refresh(run)
                    log_event(
                        logger,
                        logging.WARNING,
                        "analysis_run_failure_skipped_lost_ownership",
                        run_id=run_id,
                        status=run.status,
                        failure_code=run.failure_code,
                    )
                    return
                self._session.refresh(run)
                self._session.flush()
                if commit_progress:
                    self._session.commit()
            except Exception:
                self._session.rollback()
                persisted = self._session.get(AnalysisRun, run_id)
                if persisted is not None and persisted.status == "running" and (
                    self._owner_id is None or persisted.owner_id in (None, self._owner_id)
                ):
                    persisted.status = "failed"
                    persisted.error = failure_error
                    persisted.failure_code = failure_code
                    persisted.failed_substep = failed_substep
                    persisted.completed_at = completed_at
                    persisted.lease_expires_at = None
                    self._session.flush()
                    if commit_progress:
                        self._session.commit()
            log_event(
                logger,
                logging.ERROR,
                "analysis_run_failed",
                run_id=run_id,
                incident_id=incident_id,
                error=failure_error,
                failure_code=failure_code,
                failed_substep=failed_substep,
                duration_ms=_elapsed_ms(started, completed_at),
            )
            return
        completed_at = _utcnow()
        finalize_conditions = [AnalysisRun.id == run_id, AnalysisRun.status == "running"]
        if self._owner_id is not None:
            finalize_conditions.append(
                (AnalysisRun.owner_id.is_(None)) | (AnalysisRun.owner_id == self._owner_id)
            )
        finalized = self._session.execute(
            update(AnalysisRun)
            .where(*finalize_conditions)
            .values(
                status="succeeded",
                completed_at=completed_at,
                updated_at=completed_at,
                lease_expires_at=None,
            )
            .execution_options(synchronize_session="fetch")
        )
        if finalized.rowcount != 1:
            self._session.refresh(run)
            log_event(
                logger,
                logging.WARNING,
                "analysis_run_finalize_skipped_lost_ownership",
                run_id=run_id,
                incident_id=incident_id,
                status=run.status,
                failure_code=run.failure_code,
            )
            return
        self._session.refresh(run)
        self._session.flush()
        if commit_progress:
            self._session.commit()
        log_event(
            logger,
            logging.INFO,
            "analysis_run_succeeded",
            run_id=run_id,
            incident_id=incident_id,
            duration_ms=_elapsed_ms(started, completed_at),
        )


def _elapsed_ms(start: datetime | None, end: datetime | None) -> int | None:
    if start is None or end is None:
        return None
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    return max(0, int((end - start).total_seconds() * 1000))


def _interrupted_substep(
    previous_status: str,
    stage_events: list[RunStageEvent],
    interrupted_stage: str | None,
) -> str | None:
    if interrupted_stage is not None:
        return interrupted_stage
    if previous_status == "queued" and not stage_events:
        return None
    completed = {event.stage for event in stage_events if event.status == "succeeded"}
    for stage in RUN_STAGES:
        if stage not in completed:
            return stage
    return "finalizing_run"


def renew_run_lease(
    session: Session,
    run_id: str,
    owner_id: str,
    *,
    ttl_seconds: int = RUN_LEASE_TTL_SECONDS,
) -> bool:
    """Extend the lease for an actively executing run owned by ``owner_id``."""
    now = _utcnow()
    new_expiry = now + timedelta(seconds=ttl_seconds)
    updated = session.execute(
        update(AnalysisRun)
        .where(
            AnalysisRun.id == run_id,
            AnalysisRun.status == "running",
            AnalysisRun.owner_id == owner_id,
        )
        .values(lease_expires_at=new_expiry, updated_at=now)
    )
    return updated.rowcount == 1


def _is_run_abandoned(
    run: AnalysisRun,
    *,
    now: datetime,
    current_host: str,
    is_pid_alive: Callable[[int], bool],
) -> bool:
    """Return True only when a queued/running run is unowned, expired, or from a dead local PID."""
    if run.owner_id is None and run.lease_expires_at is None:
        return True
    if run.lease_expires_at is not None and _as_utc(run.lease_expires_at) <= now:
        return True
    parsed = _parse_owner_host_pid(run.owner_id)
    if parsed is not None:
        owner_host, owner_pid = parsed
        if owner_host == current_host and not is_pid_alive(owner_pid):
            return True
    return False


def reconcile_interrupted_runs(
    session: Session,
    *,
    now: datetime | None = None,
    current_host: str | None = None,
    is_pid_alive: Callable[[int], bool] = _is_process_alive,
) -> list[AnalysisRun]:
    """Transition abandoned runs stranded in queued/running across a server restart
    to a terminal failed state. Active runs owned by a live process with an
    unexpired lease are left untouched.
    """
    stmt = (
        select(AnalysisRun)
        .where(AnalysisRun.status.in_(("queued", "running")))
        .order_by(AnalysisRun.created_at.asc())
    )
    candidates = list(session.scalars(stmt))
    if not candidates:
        return []

    check_time = _as_utc(now) if now is not None else _utcnow()
    host = current_host if current_host is not None else socket.gethostname()
    abandoned = [
        run
        for run in candidates
        if _is_run_abandoned(run, now=check_time, current_host=host, is_pid_alive=is_pid_alive)
    ]
    if not abandoned:
        return []

    for run in abandoned:
        previous_status = run.status
        events = list(run.stage_events)
        interrupted_stage: str | None = None
        for event in events:
            if event.status == "running":
                event.status = "failed"
                event.completed_at = check_time
                event.duration_ms = _elapsed_ms(event.started_at, check_time)
                event.error = "Interrupted by server restart"
                interrupted_stage = event.stage

        completed_stages = [
            stage
            for stage in RUN_STAGES
            if any(event.stage == stage and event.status == "succeeded" for event in events)
        ]
        failed_substep = _interrupted_substep(previous_status, events, interrupted_stage)

        if previous_status == "queued" and not events:
            message = (
                "Analysis run was interrupted by a server restart before execution started. "
                "Locked evidence is preserved; start a new run to retry."
            )
        elif completed_stages:
            completed_list = ", ".join(completed_stages)
            message = (
                f"Analysis run was interrupted by a server restart after completing "
                f"{len(completed_stages)} stage(s) ({completed_list}). "
                "Completed stage outputs and locked evidence are preserved; "
                "start a new run to complete analysis without duplicating prior work."
            )
        else:
            message = (
                "Analysis run was interrupted by a server restart before any stage completed. "
                "Locked evidence is preserved; start a new run to retry."
            )

        run.status = "failed"
        run.failure_code = FAILURE_SERVER_RESTARTED
        run.failed_substep = failed_substep
        run.error = message
        run.completed_at = check_time
        run.lease_expires_at = None
        log_event(
            logger,
            logging.WARNING,
            "analysis_run_reconciled_after_restart",
            run_id=run.id,
            incident_id=run.incident_id,
            previous_status=previous_status,
            completed_stage_count=len(completed_stages),
            failed_substep=failed_substep,
        )

    session.flush()
    return abandoned


def _hypotheses_in_advisory_order(run_id: str):
    """Prefer advisory rank. Fall back to builder order for hypotheses without a ranking."""
    return (
        select(Hypothesis)
        .where(Hypothesis.run_id == run_id)
        .order_by(
            Hypothesis.advisory_rank.is_(None),
            Hypothesis.advisory_rank.asc(),
            Hypothesis.rank.asc(),
        )
    )


def run_artifact_ids(run: AnalysisRun) -> list[str]:
    return [ref.artifact_id for ref in run.run_artifacts]


def timeline_event_read(event: TimelineEvent) -> dict:
    """Include the UTC offset when serializing timestamps stored as naive UTC."""
    normalized = event.normalized_ts
    if normalized is not None and normalized.tzinfo is None:
        normalized = normalized.replace(tzinfo=timezone.utc)
    return {
        "id": event.id,
        "sequence": event.sequence,
        "normalized_ts": normalized,
        "original_ts_text": event.original_ts_text,
        "uncertain": event.uncertain,
        "description": event.description,
        "evidence_refs": list(event.evidence_refs),
    }


def impact_claim_read(claim) -> dict:
    return {
        "id": claim.id,
        "sequence": claim.sequence,
        "description": claim.description,
        "assumption": claim.assumption,
        "support_status": claim.support_status,
        "support_rationale": claim.support_rationale,
        "evidence_refs": list(claim.evidence_refs),
    }


def _remediation_link_read(item) -> dict | None:
    """Resolve a reviewed proposal's causal factor or evidence gap for display."""
    factor = item.causal_factor
    if factor is not None:
        title = factor.hypothesis.title if factor.hypothesis is not None else None
        role_label = factor.role.replace("_", " ")
        return {
            "kind": "causal_factor",
            "label": f"{role_label}: {title}" if title else role_label,
            "causal_factor_id": factor.id,
            "causal_factor_role": factor.role,
            "hypothesis_id": factor.hypothesis_id,
            "hypothesis_title": title,
        }
    challenge = item.evidence_gap_challenge
    if challenge is not None:
        gaps = list(challenge.evidence_gaps or [])
        index = item.evidence_gap_index
        text = gaps[index] if index is not None and 0 <= index < len(gaps) else None
        return {
            "kind": "evidence_gap",
            "label": f"Evidence gap: {text}" if text else "Evidence gap",
            "evidence_gap_challenge_id": challenge.id,
            "evidence_gap_index": index,
            "evidence_gap_text": text,
        }
    return None


def _action_item_read(item) -> dict:
    decided_at = item.decided_at
    if decided_at is not None and decided_at.tzinfo is None:
        decided_at = decided_at.replace(tzinfo=timezone.utc)
    return {
        "id": item.id,
        "sequence": item.sequence,
        "description": item.description,
        "evidence_refs": list(item.evidence_refs),
        "review_status": item.review_status or "proposed",
        "decision_rationale": item.decision_rationale,
        "decided_by": item.decided_by_principal,
        "decided_by_display": item.decided_by_display,
        "decided_at": decided_at,
        "link": _remediation_link_read(item),
    }


def reviewer_note_read(note: ReviewerNote) -> dict:
    """Shape a ReviewerNote with unambiguous UTC timestamps."""
    created_at = note.created_at
    if created_at is not None and created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return {
        "id": note.id,
        "run_id": note.run_id,
        "hypothesis_id": note.hypothesis_id,
        "body": note.body,
        "created_at": created_at,
    }


def hypothesis_read(hypothesis: Hypothesis) -> dict:
    """Split supporting evidence from counterevidence so both are visible in review."""
    supporting = [ref for ref in hypothesis.evidence_refs if ref.role != "contradicting"]
    contradicting = [ref for ref in hypothesis.evidence_refs if ref.role == "contradicting"]
    challenge = hypothesis.challenge
    # Compute the challenge label from the current leader and its persisted challenge.
    leading_but_critically_challenged = (
        hypothesis.advisory_rank == 1
        and challenge is not None
        and challenge.severity == "critical"
    )
    return {
        "id": hypothesis.id,
        "run_id": hypothesis.run_id,
        "rank": hypothesis.rank,
        "advisory_rank": hypothesis.advisory_rank,
        "ranking_rationale": hypothesis.ranking_rationale,
        "leading_but_critically_challenged": leading_but_critically_challenged,
        "origin": hypothesis.origin or "initial",
        "title": hypothesis.title,
        "summary": hypothesis.summary,
        "assumption": hypothesis.assumption,
        "review_status": hypothesis.review_status,
        "support_status": hypothesis.support_status,
        "support_rationale": hypothesis.support_rationale,
        "unknowns": list(hypothesis.unknowns),
        "validation_steps": list(hypothesis.validation_steps),
        "supporting_evidence": supporting,
        "contradicting_evidence": contradicting,
        "action_items": [_action_item_read(item) for item in hypothesis.action_items],
        "reviewer_notes": [reviewer_note_read(note) for note in hypothesis.reviewer_notes],
        "challenge": challenge_read(hypothesis.challenge) if hypothesis.challenge else None,
    }


def counterclaim_read(counterclaim) -> dict:
    """Return a counterclaim with its source references."""
    return {
        "id": counterclaim.id,
        "sequence": counterclaim.sequence,
        "statement": counterclaim.statement,
        "assumption": counterclaim.assumption,
        "evidence_refs": list(counterclaim.evidence_refs),
    }


def challenge_read(challenge) -> dict:
    """Return the challenged claim, severity, counterclaims, and evidence gaps."""
    return {
        "id": challenge.id,
        "challenged_claim": challenge.challenged_claim,
        "severity": challenge.severity,
        "counterclaims": [counterclaim_read(c) for c in challenge.counterclaims],
        "evidence_gaps": list(challenge.evidence_gaps),
        "falsification_tests": list(challenge.falsification_tests),
    }


def postmortem_read(
    postmortem, incident, timeline_events, impact_claims, hypotheses, *, conclusion=None
) -> dict:
    """Assemble factual sections from the run's stored rows and include its current
    conclusion.
    """
    # Import here because the conclusion service also uses the run and hypothesis
    # exceptions.
    from .conclusions import conclusion_read

    # Derive the displayed status from the immutable conclusion's dispute and successor
    # links.
    if conclusion is None:
        conclusion_status = postmortem.conclusion_status or "provisional"
    elif conclusion.superseded_by is not None:
        conclusion_status = "superseded"
    elif len(conclusion.discrepancies) > 0:
        conclusion_status = "disputed"
    else:
        conclusion_status = postmortem.conclusion_status or "provisional"

    return {
        "id": postmortem.id,
        "run_id": postmortem.run_id,
        "incident_title": incident.title if incident is not None else "Incident",
        "incident_severity": incident.severity if incident is not None else None,
        "summary": postmortem.summary,
        "lessons_learned": list(postmortem.lessons_learned),
        "evidence_sufficiency": postmortem.evidence_sufficiency or "sufficient",
        "evidence_gaps": list(postmortem.evidence_gaps or []),
        "next_validation_steps": list(postmortem.next_validation_steps or []),
        "conclusion_status": conclusion_status,
        "composer_version": postmortem.composer_version,
        "timeline": [timeline_event_read(event) for event in timeline_events],
        "impact_claims": [impact_claim_read(claim) for claim in impact_claims],
        "hypotheses": [hypothesis_read(hypothesis) for hypothesis in hypotheses],
        "conclusion": conclusion_read(conclusion) if conclusion is not None else None,
        "created_at": postmortem.created_at,
    }


def retrieval_trace_read(trace: RetrievalTrace) -> dict:
    """Mark which retrieved line ranges the role cited. Diagnostics contain references
    rather than artifact text.
    """
    chunk_refs = list(trace.chunk_refs or [])
    cited_count = sum(1 for chunk in chunk_refs if chunk.get("cited"))
    return {
        "id": trace.id,
        "sequence": trace.sequence,
        "role": trace.role,
        "substep": trace.substep,
        "query": trace.query,
        "strategy_version": trace.strategy_version,
        "chunk_count": len(chunk_refs),
        "cited_count": cited_count,
        "chunks": [
            {
                "chunk_id": chunk.get("chunk_id", ""),
                "artifact_id": chunk.get("artifact_id", ""),
                "sequence": chunk.get("sequence", 0),
                "line_start": chunk.get("line_start", 0),
                "line_end": chunk.get("line_end", 0),
                "cited": bool(chunk.get("cited")),
            }
            for chunk in chunk_refs
        ],
    }


def model_call_record_read(record: ModelCallRecord) -> dict:
    """Return model identity, versions, hashes, usage, and the sanitized role output."""
    created_at = record.created_at
    if created_at is not None and created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return {
        "id": record.id,
        "sequence": record.sequence,
        "role": record.role,
        "substep": record.substep,
        "prompt_version": record.prompt_version,
        "schema_version": record.schema_version,
        "model_identity": record.model_identity,
        "input_hash": record.input_hash,
        "output_hash": record.output_hash,
        "usage": record.usage,
        "outcome": record.outcome or "succeeded",
        "structured_output": record.structured_output,
        "retrieval_trace_id": record.retrieval_trace_id,
        "created_at": created_at,
    }


def run_diagnostics_read(
    run_id: str,
    records: list[ModelCallRecord],
    traces: list[RetrievalTrace],
) -> dict:
    """Pair the run's role records with its retrieval traces."""
    return {
        "run_id": run_id,
        "model_call_records": [model_call_record_read(record) for record in records],
        "retrieval_traces": [retrieval_trace_read(trace) for trace in traces],
    }


def analysis_run_read(run: AnalysisRun) -> dict:
    """Shape an AnalysisRun for the AnalysisRunRead schema."""
    return {
        "id": run.id,
        "incident_id": run.incident_id,
        "status": run.status,
        "error": run.error,
        "failure_code": run.failure_code,
        "failed_substep": run.failed_substep,
        "experiment_metadata": run,
        "artifact_ids": run_artifact_ids(run),
        "stage_events": list(run.stage_events),
        "created_at": run.created_at,
        "updated_at": run.updated_at,
        "started_at": run.started_at,
        "completed_at": run.completed_at,
    }
