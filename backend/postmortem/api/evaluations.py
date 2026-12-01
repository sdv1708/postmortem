from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from ..auth import require_user
from ..evaluation import LLMPostmortemJudge, PostmortemJudge
from ..llm import build_llm_client
from ..scenarios import ScenarioNotFoundError, ScenarioValidationError
from ..schemas import EvaluationRunCreate, EvaluationRunRead
from ..services.evaluation import EvaluationRunner, evaluation_run_read
from .deps import get_db, get_workspace_id


router = APIRouter(prefix="/api/evaluations", tags=["evaluations"], dependencies=[Depends(require_user)])


def _resolve_judge(request: Request) -> PostmortemJudge | None:
    """Prefer an injected replay judge. Use the configured model when available,
    otherwise run only deterministic checks.
    """
    injected = getattr(request.app.state, "evaluation_judge", None)
    if injected is not None:
        return injected
    settings = request.app.state.settings
    if settings.llm_api_key:
        return LLMPostmortemJudge(build_llm_client(settings))
    return None


@router.get("", response_model=list[EvaluationRunRead])
def list_evaluations(
    db: Session = Depends(get_db), workspace_id: str = Depends(get_workspace_id)
) -> list[EvaluationRunRead]:
    """Return shared scenario benchmarks and this workspace's incident evaluations,
    newest first.
    """
    runs = EvaluationRunner(db).list_recorded(workspace_id)
    return [EvaluationRunRead.model_validate(evaluation_run_read(run)) for run in runs]


@router.post("", response_model=list[EvaluationRunRead], status_code=status.HTTP_201_CREATED)
def run_evaluations(
    payload: EvaluationRunCreate, request: Request, db: Session = Depends(get_db)
) -> list[EvaluationRunRead]:
    """Evaluate one or all bundled scenarios in isolated databases and persist the results."""
    runner = EvaluationRunner(db, judge=_resolve_judge(request))
    try:
        # Each scenario produces one multi-pass result and one builder-only result.
        if payload.scenario_id is not None:
            recorded = runner.run_and_record(payload.scenario_id)
        else:
            recorded = runner.run_all()
    except ScenarioNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="scenario not found")
    except ScenarioValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return [EvaluationRunRead.model_validate(evaluation_run_read(run)) for run in recorded]
