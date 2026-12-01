from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..auth import require_user
from ..scenarios import (
    LoadedScenario,
    ScenarioNotFoundError,
    ScenarioValidationError,
)
from ..schemas import ScenarioSeedRead, ScenarioSummaryRead
from ..services.scenarios import ScenarioSeedService
from .deps import get_db, get_workspace_id


router = APIRouter(prefix="/api/scenarios", tags=["scenarios"], dependencies=[Depends(require_user)])


def _summary(scenario: LoadedScenario) -> ScenarioSummaryRead:
    return ScenarioSummaryRead(
        id=scenario.id,
        title=scenario.title,
        severity=scenario.severity,
        summary=scenario.summary,
        ambiguity_notes=scenario.ambiguity_notes,
        evaluation_tags=list(scenario.evaluation_tags),
        expected_hypothesis_families=list(scenario.expected_hypothesis_families),
        evidence_count=len(scenario.evidence),
    )


@router.get("", response_model=list[ScenarioSummaryRead])
def list_demo_scenarios(db: Session = Depends(get_db)) -> list[ScenarioSummaryRead]:
    """List the synthetic incident scenarios available for replay."""
    return [_summary(scenario) for scenario in ScenarioSeedService(db).list_available()]


@router.post("/{scenario_id}/seed", response_model=ScenarioSeedRead, status_code=status.HTTP_201_CREATED)
def seed_demo_scenario(
    scenario_id: str,
    db: Session = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> ScenarioSeedRead:
    """Seed evidence into the visitor's workspace and run the bundled replay offline."""
    try:
        incident, run = ScenarioSeedService(db).seed_and_run(scenario_id, workspace_id=workspace_id)
    except ScenarioNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="scenario not found")
    except ScenarioValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return ScenarioSeedRead(
        scenario_id=scenario_id,
        incident_id=incident.id,
        run_id=run.id,
        run_status=run.status,
    )
