from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy.orm import Session

from ..falsification import MAX_PROPOSED_HYPOTHESES
from ..logging import log_event
from ..models import AnalysisRun, Incident
from ..rca import MAX_INITIAL_HYPOTHESES
from ..reasoning import ReasoningBudget
from ..scenarios import (
    LoadedScenario,
    ScenarioNotFoundError,
    ScenarioReplayClaimSupportVerifier,
    ScenarioReplayFalsifier,
    ScenarioReplayIncidentFactExtractor,
    ScenarioReplayLLMClient,
    list_scenarios,
    load_scenario,
    resolve_replay_rca,
)
from ..schemas import AnalysisRunCreate, ArtifactCreate, IncidentCreate
from .analysis import AnalysisService
from .artifacts import ArtifactService
from .incidents import IncidentService


logger = logging.getLogger("postmortem.scenarios")


# Allow bounded expansion during fixture replay so recorded alternatives receive the same
# checks as initial hypotheses.
_SCENARIO_REPLAY_BUDGET = ReasoningBudget(
    max_initial_hypotheses=MAX_INITIAL_HYPOTHESES,
    max_proposed_hypotheses=MAX_PROPOSED_HYPOTHESES,
    max_final_hypotheses=MAX_INITIAL_HYPOTHESES + MAX_PROPOSED_HYPOTHESES,
)


class ScenarioSeedService:
    """Materialize a bundled scenario as incident data and analyze it with its recorded
    role outputs.
    """

    def __init__(self, session: Session, base_dir: Path | None = None) -> None:
        self._session = session
        self._base_dir = base_dir

    def list_available(self) -> list[LoadedScenario]:
        return list_scenarios(self._base_dir)

    def get(self, scenario_id: str) -> LoadedScenario:
        return load_scenario(scenario_id, self._base_dir)

    def seed_and_run(
        self,
        scenario_id: str,
        *,
        execute_inline: bool = True,
        falsification_enabled: bool = True,
        workspace_id: str | None = None,
    ) -> tuple[Incident, AnalysisRun]:
        """Validate the fixture before writing any rows, then start the run in the
        requested workspace. Baseline evaluations can disable falsification.
        """
        scenario = self.get(scenario_id)
        log_event(
            logger,
            logging.INFO,
            "scenario_seed_started",
            scenario_id=scenario.id,
            evidence_count=len(scenario.evidence),
            execute_inline=execute_inline,
        )

        incident = IncidentService(self._session, workspace_id).create(
            IncidentCreate(
                title=scenario.title,
                summary=scenario.summary,
                severity=scenario.severity,
                status=scenario.status,
                started_at=scenario.started_at,
                detected_at=scenario.detected_at,
                resolved_at=scenario.resolved_at,
            )
        )

        artifacts = ArtifactService(self._session)
        source_name_to_id: dict[str, str] = {}
        for evidence in scenario.evidence:
            artifact = artifacts.create(
                incident.id,
                ArtifactCreate(
                    source_type=evidence.source_type,
                    source_name=evidence.source_name,
                    body=evidence.body,
                ),
            )
            source_name_to_id[evidence.source_name] = artifact.id

        # Resolve fixture evidence names to the artifact IDs created for this incident.
        rca_json = json.dumps(resolve_replay_rca(scenario.rca_replay, source_name_to_id))
        incident_facts = resolve_replay_rca(scenario.incident_facts_replay, source_name_to_id)
        # Match replayed challenges to hypotheses by title.
        falsification = resolve_replay_rca(scenario.falsification_replay, source_name_to_id)
        run = AnalysisService(
            self._session,
            llm_client=ScenarioReplayLLMClient(scenario.id, rca_json),
            claim_support_verifier=ScenarioReplayClaimSupportVerifier(
                scenario.claim_support_overrides
            ),
            incident_fact_extractor=ScenarioReplayIncidentFactExtractor(
                scenario.id, incident_facts
            ),
            falsifier=ScenarioReplayFalsifier(scenario.id, falsification),
            falsification_enabled=falsification_enabled,
            reasoning_budget=_SCENARIO_REPLAY_BUDGET,
        ).start_run(incident.id, AnalysisRunCreate(), execute_inline=execute_inline)
        log_event(
            logger,
            logging.INFO,
            "scenario_seed_completed",
            scenario_id=scenario.id,
            incident_id=incident.id,
            run_id=run.id,
            run_status=run.status,
            artifact_count=len(source_name_to_id),
        )
        return incident, run


__all__ = ["ScenarioSeedService", "ScenarioNotFoundError"]
