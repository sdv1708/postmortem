from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session, sessionmaker

from ..auth import Principal, require_principal, require_user
from ..config import Settings
from ..evaluation import IncidentPostmortemJudge, LLMIncidentJudge
from ..llm import build_llm_client
from ..logging import log_event
from ..markdown_export import ExportMode, render_markdown
from ..models import AnalysisRun
from ..schemas import (
    AnalysisRunCreate,
    AnalysisRunRead,
    ConclusionDiscrepancyCreate,
    ConclusionDiscrepancyRead,
    EvaluationRunRead,
    HypothesisRead,
    HypothesisReviewCreate,
    ImpactClaimRead,
    ActionItemRead,
    MarkdownExportCreate,
    MarkdownExportRead,
    PostmortemRead,
    RemediationDecisionCreate,
    ReviewerNoteCreate,
    ReviewerNoteRead,
    RootCauseConclusionCreate,
    RootCauseConclusionRead,
    RunDiagnosticsRead,
    SupersedingConclusionCreate,
    TimelineEventRead,
)
from ..services import (
    AnalysisRunNotFoundError,
    AnalysisService,
    ArtifactNotFoundError,
    ConclusionAlreadyFinalizedError,
    ConclusionNotFoundError,
    ConclusionNotReadyError,
    ConclusionService,
    ConclusionSupersessionError,
    ConclusionValidationError,
    EvaluationRunner,
    HypothesisNotFoundError,
    IncidentEvaluationError,
    IncidentNotFoundError,
    NoArtifactsError,
    PostmortemNotFoundError,
    RUN_LEASE_TTL_SECONDS,
    RetrievalBudgetExceededError,
    RemediationLinkNotFoundError,
    RemediationProposalNotFoundError,
    RemediationService,
    RemediationValidationError,
    analysis_run_read,
    conclusion_read,
    discrepancy_read,
    evaluation_run_read,
    hypothesis_read,
    impact_claim_read,
    remediation_proposal_read,
    renew_run_lease,
    reviewer_note_read,
    timeline_event_read,
)
from .deps import get_db, require_owned_incident


logger = logging.getLogger("postmortem.api.analysis_runs")


router = APIRouter(
    prefix="/api/incidents/{incident_id}/analysis-runs",
    tags=["analysis-runs"],
    # The ownership check applies to every route under this incident.
    dependencies=[Depends(require_user), Depends(require_owned_incident)],
)


def _run_lease_heartbeat(
    session_factory: sessionmaker[Session],
    run_id: str,
    owner_id: str,
    stop_event: threading.Event,
    *,
    interval_seconds: float,
) -> None:
    while not stop_event.wait(interval_seconds):
        heartbeat_session = session_factory()
        try:
            if renew_run_lease(heartbeat_session, run_id, owner_id):
                heartbeat_session.commit()
            else:
                heartbeat_session.rollback()
                return
        except Exception:
            heartbeat_session.rollback()
        finally:
            heartbeat_session.close()


def execute_analysis_run_background(
    session_factory: sessionmaker[Session],
    run_id: str,
    settings: Settings | None = None,
    *,
    owner_id: str | None = None,
) -> None:
    # Build the generation client inside the worker's own database session.
    settings = settings or Settings.from_env()
    client = build_llm_client(settings)
    session = session_factory()
    log_event(
        logger,
        logging.INFO,
        "analysis_run_background_started",
        run_id=run_id,
        model_provider=client.label,
    )
    stop_event = threading.Event()
    heartbeat: threading.Thread | None = None
    if owner_id is not None:
        heartbeat = threading.Thread(
            target=_run_lease_heartbeat,
            args=(session_factory, run_id, owner_id, stop_event),
            kwargs={"interval_seconds": max(1.0, RUN_LEASE_TTL_SECONDS / 3)},
            daemon=True,
        )
        heartbeat.start()
    try:
        AnalysisService(session, llm_client=client, owner_id=owner_id).execute_run(
            run_id, commit_progress=True
        )
        session.commit()
        log_event(logger, logging.INFO, "analysis_run_background_completed", run_id=run_id)
    except Exception as exc:
        session.rollback()
        try:
            run = session.get(AnalysisRun, run_id)
            if run is not None and run.status not in {"succeeded", "failed"}:
                now = datetime.now(timezone.utc)
                error_text = str(exc) or exc.__class__.__name__
                for event in run.stage_events:
                    if event.status == "running":
                        event.status = "failed"
                        event.completed_at = now
                        event.error = error_text
                run.status = "failed"
                run.error = error_text
                run.completed_at = now
                run.lease_expires_at = None
                session.commit()
        except Exception:
            session.rollback()
        log_event(logger, logging.ERROR, "analysis_run_background_failed", run_id=run_id)
        raise
    finally:
        stop_event.set()
        if heartbeat is not None:
            heartbeat.join(timeout=2.0)
        session.close()


def schedule_analysis_run(
    background_tasks: BackgroundTasks,
    session_factory: sessionmaker[Session],
    run_id: str,
    settings: Settings,
    *,
    owner_id: str | None = None,
) -> None:
    log_event(logger, logging.INFO, "analysis_run_background_scheduled", run_id=run_id)
    background_tasks.add_task(
        execute_analysis_run_background, session_factory, run_id, settings, owner_id=owner_id
    )


@router.post("", response_model=AnalysisRunRead, status_code=status.HTTP_201_CREATED)
def start_analysis_run(
    incident_id: str,
    payload: AnalysisRunCreate,
    background_tasks: BackgroundTasks,
    request: Request,
    db: Session = Depends(get_db),
) -> AnalysisRunRead:
    """Queue an analysis run and return its ID for status polling."""
    try:
        client = build_llm_client(request.app.state.settings)
        owner_id = getattr(request.app.state, "instance_id", None)
        run = AnalysisService(db, llm_client=client, owner_id=owner_id).start_run(
            incident_id, payload, execute_inline=False
        )
        # Commit the run and evidence locks before the background session reads them.
        db.commit()
        scheduler = getattr(request.app.state, "run_scheduler", None)
        if scheduler is None:
            schedule_analysis_run(
                background_tasks,
                request.app.state.session_factory,
                run.id,
                request.app.state.settings,
                owner_id=owner_id,
            )
        else:
            scheduler(background_tasks, request.app.state.session_factory, run.id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except ArtifactNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="artifact not found")
    except NoArtifactsError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="cannot start an analysis run without artifacts",
        )
    except RetrievalBudgetExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.to_detail(),
        )
    return AnalysisRunRead.model_validate(analysis_run_read(run))


@router.get("", response_model=list[AnalysisRunRead])
def list_analysis_runs(incident_id: str, db: Session = Depends(get_db)) -> list[AnalysisRunRead]:
    try:
        runs = AnalysisService(db).list_runs(incident_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    return [AnalysisRunRead.model_validate(analysis_run_read(run)) for run in runs]


@router.get("/{run_id}", response_model=AnalysisRunRead)
def get_analysis_run(
    incident_id: str, run_id: str, db: Session = Depends(get_db)
) -> AnalysisRunRead:
    try:
        run = AnalysisService(db).get_run(incident_id, run_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    return AnalysisRunRead.model_validate(analysis_run_read(run))


def _resolve_incident_judge(request: Request) -> IncidentPostmortemJudge | None:
    """Use the injected judge for replay, or build a reference-free judge when a model
    is configured.
    """
    injected = getattr(request.app.state, "incident_evaluation_judge", None)
    if injected is not None:
        return injected
    settings = request.app.state.settings
    if settings.llm_api_key:
        return LLMIncidentJudge(build_llm_client(settings))
    return None


@router.get("/{run_id}/evaluation", response_model=EvaluationRunRead | None)
def get_run_evaluation(
    incident_id: str, run_id: str, db: Session = Depends(get_db)
) -> EvaluationRunRead | None:
    """Return the most recent evaluation of this run, or null if it has none."""
    try:
        AnalysisService(db).get_run(incident_id, run_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    row = EvaluationRunner(db).latest_incident_evaluation(incident_id, run_id)
    if row is None:
        return None
    return EvaluationRunRead.model_validate(evaluation_run_read(row))


@router.post(
    "/{run_id}/evaluation",
    response_model=EvaluationRunRead,
    status_code=status.HTTP_201_CREATED,
)
def run_run_evaluation(
    incident_id: str, run_id: str, request: Request, db: Session = Depends(get_db)
) -> EvaluationRunRead:
    """Evaluate a completed run against its own evidence. The optional model judge
    scores grounding, consistency, and honesty separately from the deterministic
    checks.
    """
    try:
        AnalysisService(db).get_run(incident_id, run_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    runner = EvaluationRunner(db, incident_judge=_resolve_incident_judge(request))
    try:
        row = runner.evaluate_incident_run(incident_id, run_id)
    except IncidentEvaluationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return EvaluationRunRead.model_validate(evaluation_run_read(row))


@router.get("/{run_id}/timeline", response_model=list[TimelineEventRead])
def list_run_timeline(
    incident_id: str, run_id: str, db: Session = Depends(get_db)
) -> list[TimelineEventRead]:
    """Sorted Timeline Events for a run, each citing exact Artifact lines."""
    try:
        events = AnalysisService(db).list_timeline(incident_id, run_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    return [TimelineEventRead.model_validate(timeline_event_read(event)) for event in events]


@router.get("/{run_id}/impact", response_model=list[ImpactClaimRead])
def list_run_impact_claims(
    incident_id: str, run_id: str, db: Session = Depends(get_db)
) -> list[ImpactClaimRead]:
    """Return the impact claims extracted for the whole run."""
    try:
        claims = AnalysisService(db).list_impact_claims(incident_id, run_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    return [ImpactClaimRead.model_validate(impact_claim_read(claim)) for claim in claims]


@router.get("/{run_id}/hypotheses", response_model=list[HypothesisRead])
def list_run_hypotheses(
    incident_id: str, run_id: str, db: Session = Depends(get_db)
) -> list[HypothesisRead]:
    """Return the ranked hypotheses with supporting and contradicting evidence."""
    try:
        hypotheses = AnalysisService(db).list_hypotheses(incident_id, run_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    return [HypothesisRead.model_validate(hypothesis_read(h)) for h in hypotheses]


@router.get("/{run_id}/postmortem", response_model=PostmortemRead)
def get_run_postmortem(
    incident_id: str, run_id: str, db: Session = Depends(get_db)
) -> PostmortemRead:
    """Return the structured postmortem and its evidence, or 404 before drafting."""
    try:
        document = AnalysisService(db).get_postmortem_document(incident_id, run_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    except PostmortemNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="this run has not produced a postmortem yet",
        )
    return PostmortemRead.model_validate(document)


@router.get("/{run_id}/diagnostics", response_model=RunDiagnosticsRead)
def get_run_diagnostics(
    incident_id: str, run_id: str, db: Session = Depends(get_db)
) -> RunDiagnosticsRead:
    """Return this run's role records and retrieval traces with line references and metadata."""
    try:
        diagnostics = AnalysisService(db).get_run_diagnostics(incident_id, run_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    return RunDiagnosticsRead.model_validate(diagnostics)


@router.post("/{run_id}/postmortem/export", response_model=MarkdownExportRead)
def export_run_postmortem(
    incident_id: str,
    run_id: str,
    payload: MarkdownExportCreate,
    db: Session = Depends(get_db),
) -> MarkdownExportRead:
    """Render the current structured postmortem as Markdown."""
    try:
        document = AnalysisService(db).get_postmortem_document(incident_id, run_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    except PostmortemNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="this run has not produced a postmortem yet",
        )
    postmortem = PostmortemRead.model_validate(document)
    markdown = render_markdown(postmortem, ExportMode(payload.mode))
    return MarkdownExportRead(
        run_id=run_id,
        mode=payload.mode,
        filename=f"postmortem-{run_id}-{payload.mode}.md",
        markdown=markdown,
    )


@router.post("/{run_id}/hypotheses/{hypothesis_id}/review", response_model=HypothesisRead)
def review_run_hypothesis(
    incident_id: str,
    run_id: str,
    hypothesis_id: str,
    payload: HypothesisReviewCreate,
    db: Session = Depends(get_db),
) -> HypothesisRead:
    """Record the reviewer's decision on a generated hypothesis."""
    try:
        hypothesis = AnalysisService(db).review_hypothesis(
            incident_id, run_id, hypothesis_id, payload.decision
        )
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    except HypothesisNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="hypothesis not found")
    return HypothesisRead.model_validate(hypothesis_read(hypothesis))


@router.post("/{run_id}/review-notes", response_model=ReviewerNoteRead, status_code=status.HTTP_201_CREATED)
def add_run_reviewer_note(
    incident_id: str,
    run_id: str,
    payload: ReviewerNoteCreate,
    db: Session = Depends(get_db),
) -> ReviewerNoteRead:
    """Attach a reviewer note to the run."""
    try:
        note = AnalysisService(db).add_reviewer_note(incident_id, run_id, payload)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    except HypothesisNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="hypothesis not found")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return ReviewerNoteRead.model_validate(reviewer_note_read(note))


@router.post(
    "/{run_id}/conclusion",
    response_model=RootCauseConclusionRead,
    status_code=status.HTTP_201_CREATED,
)
def finalize_run_conclusion(
    incident_id: str,
    run_id: str,
    payload: RootCauseConclusionCreate,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_principal),
) -> RootCauseConclusionRead:
    """Finalize one accepted failure mechanism and any accepted triggers or amplifiers.
    Each factor requires verified evidence.
    """
    try:
        conclusion = ConclusionService(db).finalize(incident_id, run_id, payload, principal)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    except HypothesisNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="hypothesis not found")
    except ConclusionNotReadyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="this run has not completed successfully, so it cannot be finalized",
        )
    except ConclusionAlreadyFinalizedError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="a root cause conclusion is already finalized for this run and is immutable",
        )
    except ConclusionValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return RootCauseConclusionRead.model_validate(conclusion_read(conclusion))


@router.get("/{run_id}/conclusion", response_model=RootCauseConclusionRead)
def get_run_conclusion(
    incident_id: str, run_id: str, db: Session = Depends(get_db)
) -> RootCauseConclusionRead:
    """Return the human conclusion, or 404 while the draft is provisional."""
    try:
        conclusion = ConclusionService(db).get_conclusion(incident_id, run_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    except ConclusionNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="this run has no finalized root cause conclusion yet",
        )
    return RootCauseConclusionRead.model_validate(conclusion_read(conclusion))


@router.post(
    "/{run_id}/conclusion/discrepancies",
    response_model=ConclusionDiscrepancyRead,
    status_code=status.HTTP_201_CREATED,
)
def raise_run_conclusion_discrepancy(
    incident_id: str,
    run_id: str,
    payload: ConclusionDiscrepancyCreate,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_principal),
) -> ConclusionDiscrepancyRead:
    """Record a discrepancy and mark the conclusion disputed, preserving the original
    for review.
    """
    try:
        discrepancy = ConclusionService(db).raise_discrepancy(
            incident_id, run_id, payload, principal
        )
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    except ConclusionNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="this run has no finalized root cause conclusion to dispute",
        )
    except ConclusionValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return ConclusionDiscrepancyRead.model_validate(discrepancy_read(discrepancy))


@router.post(
    "/{run_id}/conclusion/supersede",
    response_model=RootCauseConclusionRead,
    status_code=status.HTTP_201_CREATED,
)
def supersede_run_conclusion(
    incident_id: str,
    run_id: str,
    payload: SupersedingConclusionCreate,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_principal),
) -> RootCauseConclusionRead:
    """Resolve a dispute by appending a successor. Reinterpreting existing evidence can
    reuse the run. New evidence requires a new run.
    """
    try:
        conclusion = ConclusionService(db).supersede(incident_id, run_id, payload, principal)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    except HypothesisNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="hypothesis not found")
    except ConclusionNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="the conclusion to supersede was not found for this incident",
        )
    except ConclusionNotReadyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="this run has not completed successfully, so it cannot finalize a conclusion",
        )
    except ConclusionSupersessionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ConclusionValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return RootCauseConclusionRead.model_validate(conclusion_read(conclusion))


@router.get("/{run_id}/remediation", response_model=list[ActionItemRead])
def list_run_remediation(
    incident_id: str, run_id: str, db: Session = Depends(get_db)
) -> list[ActionItemRead]:
    """List remediation proposals with their current review decisions."""
    try:
        proposals = RemediationService(db).list_proposals(incident_id, run_id)
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    return [ActionItemRead.model_validate(remediation_proposal_read(p)) for p in proposals]


@router.post(
    "/{run_id}/remediation/{action_item_id}/decision",
    response_model=ActionItemRead,
)
def decide_run_remediation(
    incident_id: str,
    run_id: str,
    action_item_id: str,
    payload: RemediationDecisionCreate,
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_principal),
) -> ActionItemRead:
    """Accept, reject, or defer a proposal. Acceptance requires a link to a causal
    factor or documented evidence gap.
    """
    try:
        proposal = RemediationService(db).decide(
            incident_id, run_id, action_item_id, payload, principal
        )
    except IncidentNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
    except AnalysisRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="analysis run not found")
    except RemediationProposalNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="remediation proposal not found"
        )
    except RemediationLinkNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="remediation link target not found for this incident",
        )
    except RemediationValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return ActionItemRead.model_validate(remediation_proposal_read(proposal))
