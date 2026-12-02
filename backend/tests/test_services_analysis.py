from __future__ import annotations

import pytest

from postmortem.chunking import Chunk, SourceAwareLineWindowChunker
from postmortem.models import AnalysisRun, Artifact, RunArtifact
from postmortem.reasoning import ReasoningBudget
from postmortem.retrieval import RETRIEVAL_STRATEGY_VERSION, RetrievalResult, RetrievedChunk
from postmortem.schemas import AnalysisRunCreate, ArtifactCreate, IncidentCreate
from postmortem.services import (
    AnalysisService,
    ArtifactLockedError,
    ArtifactService,
    IncidentService,
    NoArtifactsError,
    RetrievalBudgetExceededError,
    run_artifact_ids,
)
from postmortem.services.artifacts import ArtifactNotFoundError


def _incident_with_artifact(session, body: str = "14:28 deploy\n14:32 500s spike"):
    incident = IncidentService(session).create(IncidentCreate(title="Deploy ambiguity"))
    artifact = ArtifactService(session).create(
        incident.id, ArtifactCreate(source_type="logs", source_name="api.log", body=body)
    )
    session.commit()
    return incident, artifact


def test_start_run_locks_included_artifacts(fresh_session):
    incident, artifact = _incident_with_artifact(fresh_session)

    run = AnalysisService(fresh_session).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "succeeded"
    assert run_artifact_ids(run) == [artifact.id]
    assert fresh_session.get(Artifact, artifact.id).included_in_analysis_run is True


def test_start_run_persists_experiment_metadata_defaults(fresh_session):
    incident, _ = _incident_with_artifact(fresh_session)

    run = AnalysisService(fresh_session).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.pipeline_version == "mvp-0"
    assert run.retrieval_strategy == RETRIEVAL_STRATEGY_VERSION
    assert run.chunking_strategy == "source-aware-1"


def test_locked_artifact_cannot_be_deleted_or_replaced(fresh_session):
    incident, artifact = _incident_with_artifact(fresh_session)
    AnalysisService(fresh_session).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    artifacts = ArtifactService(fresh_session)
    with pytest.raises(ArtifactLockedError):
        artifacts.delete(incident.id, artifact.id)
    from postmortem.schemas import ArtifactReplace

    with pytest.raises(ArtifactLockedError):
        artifacts.replace(incident.id, artifact.id, ArtifactReplace(body="tampered"))


def test_locked_artifact_body_is_unchanged_source_of_truth(fresh_session):
    original = "14:28 deploy\n14:32 500s spike"
    incident, artifact = _incident_with_artifact(fresh_session, body=original)
    AnalysisService(fresh_session).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    correction = ArtifactService(fresh_session).create(
        incident.id,
        ArtifactCreate(source_type="logs", source_name="api.log", body="corrected line"),
    )
    fresh_session.commit()

    assert fresh_session.get(Artifact, artifact.id).body == original
    assert correction.id != artifact.id
    assert correction.included_in_analysis_run is False


def test_start_run_with_explicit_subset(fresh_session):
    incident = IncidentService(fresh_session).create(IncidentCreate(title="Subset"))
    a = ArtifactService(fresh_session).create(
        incident.id, ArtifactCreate(source_type="logs", source_name="a.log", body="a")
    )
    b = ArtifactService(fresh_session).create(
        incident.id, ArtifactCreate(source_type="logs", source_name="b.log", body="b")
    )
    fresh_session.commit()

    run = AnalysisService(fresh_session).start_run(
        incident.id, AnalysisRunCreate(artifact_ids=[a.id])
    )
    fresh_session.commit()

    assert run_artifact_ids(run) == [a.id]
    assert fresh_session.get(Artifact, a.id).included_in_analysis_run is True
    assert fresh_session.get(Artifact, b.id).included_in_analysis_run is False


def test_start_run_without_artifacts_raises(fresh_session):
    incident = IncidentService(fresh_session).create(IncidentCreate(title="No evidence"))
    fresh_session.commit()

    with pytest.raises(NoArtifactsError):
        AnalysisService(fresh_session).start_run(incident.id, AnalysisRunCreate())


def test_start_run_with_foreign_artifact_raises(fresh_session):
    incident, _ = _incident_with_artifact(fresh_session)
    other = IncidentService(fresh_session).create(IncidentCreate(title="Other"))
    foreign = ArtifactService(fresh_session).create(
        other.id, ArtifactCreate(source_type="logs", source_name="x.log", body="x")
    )
    fresh_session.commit()

    with pytest.raises(ArtifactNotFoundError):
        AnalysisService(fresh_session).start_run(
            incident.id, AnalysisRunCreate(artifact_ids=[foreign.id])
        )


def test_failed_executor_marks_run_failed_but_keeps_lock(fresh_session):
    incident, artifact = _incident_with_artifact(fresh_session)

    class BoomExecutor:
        def execute(self, run, recorder):
            raise RuntimeError("stage exploded")

    run = AnalysisService(fresh_session, executor=BoomExecutor()).start_run(
        incident.id, AnalysisRunCreate()
    )
    fresh_session.commit()

    assert run.status == "failed"
    assert run.error == "stage exploded"
    assert run.completed_at is not None
    assert fresh_session.get(Artifact, artifact.id).included_in_analysis_run is True
    assert run_artifact_ids(run) == [artifact.id]


def test_fake_executor_runs_and_can_inspect_locked_run(fresh_session):
    incident, _ = _incident_with_artifact(fresh_session)
    seen = {}

    class RecordingExecutor:
        def execute(self, run, recorder):
            seen["status_during"] = run.status
            seen["artifact_count"] = len(run.run_artifacts)

    run = AnalysisService(fresh_session, executor=RecordingExecutor()).start_run(
        incident.id, AnalysisRunCreate()
    )
    fresh_session.commit()

    assert seen == {"status_during": "running", "artifact_count": 1}
    assert run.status == "succeeded"


def test_list_runs_orders_newest_first(fresh_session):
    incident, _ = _incident_with_artifact(fresh_session)
    service = AnalysisService(fresh_session)
    first = service.start_run(incident.id, AnalysisRunCreate())
    second = service.start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    runs = service.list_runs(incident.id)
    assert [r.id for r in runs][:2] == [second.id, first.id]


def test_start_run_deduplicates_artifact_ids_preserving_order(fresh_session):
    incident = IncidentService(fresh_session).create(IncidentCreate(title="Dedup"))
    a = ArtifactService(fresh_session).create(
        incident.id, ArtifactCreate(source_type="logs", source_name="a.log", body="line a")
    )
    b = ArtifactService(fresh_session).create(
        incident.id, ArtifactCreate(source_type="logs", source_name="b.log", body="line b")
    )
    fresh_session.commit()

    run = AnalysisService(fresh_session).start_run(
        incident.id, AnalysisRunCreate(artifact_ids=[b.id, a.id, b.id, a.id])
    )
    fresh_session.commit()

    assert run_artifact_ids(run) == [b.id, a.id]
    assert fresh_session.query(RunArtifact).filter_by(run_id=run.id).count() == 2


def test_start_run_rejects_empty_artifact_ids_without_creating_run(fresh_session):
    incident, artifact = _incident_with_artifact(fresh_session)

    with pytest.raises(NoArtifactsError):
        AnalysisService(fresh_session).start_run(incident.id, AnalysisRunCreate(artifact_ids=[]))

    assert fresh_session.query(AnalysisRun).filter_by(incident_id=incident.id).count() == 0
    assert fresh_session.get(Artifact, artifact.id).included_in_analysis_run is False


def test_preflight_rejects_oversized_log_before_creating_run_or_locking_artifacts(fresh_session):
    incident = IncidentService(fresh_session).create(IncidentCreate(title="Oversized log"))
    # ~216 KiB / 6,900-line log exceeds the 200-chunk retrieval budget under source-aware-1.
    oversized_body = "\n".join(
        f"2026-05-09T14:00:00Z info request_id=req-{i:04d} status=200"
        for i in range(6900)
    )
    assert 200_000 <= len(oversized_body.encode("utf-8")) <= 500_000
    oversized = ArtifactService(fresh_session).create(
        incident.id,
        ArtifactCreate(source_type="logs", source_name="huge-api.log", body=oversized_body),
    )
    small = ArtifactService(fresh_session).create(
        incident.id,
        ArtifactCreate(source_type="incident_notes", source_name="notes.md", body="brief note"),
    )
    fresh_session.commit()

    with pytest.raises(RetrievalBudgetExceededError) as excinfo:
        AnalysisService(fresh_session).start_run(incident.id, AnalysisRunCreate())

    detail = excinfo.value.to_detail()
    assert detail["code"] == "retrieval_budget_exceeded"
    assert detail["budget"] == "max_retrieval_chunks_per_role"
    assert detail["limit"] == 200
    assert detail["actual_chunks"] > 200
    assert detail["chunking_strategy"] == "source-aware-1"
    assert [a["source_name"] for a in detail["artifacts"]] == ["huge-api.log", "notes.md"]
    assert detail["artifacts"][0]["exceeds_limit"] is True
    assert detail["artifacts"][1]["exceeds_limit"] is False
    assert "req-0001" not in detail["message"]

    # No run, no RunArtifact rows, and neither artifact was locked.
    assert fresh_session.query(AnalysisRun).filter_by(incident_id=incident.id).count() == 0
    assert fresh_session.query(RunArtifact).count() == 0
    assert fresh_session.get(Artifact, oversized.id).included_in_analysis_run is False
    assert fresh_session.get(Artifact, small.id).included_in_analysis_run is False

    # Selecting only the small artifact succeeds cleanly.
    run = AnalysisService(fresh_session).start_run(
        incident.id, AnalysisRunCreate(artifact_ids=[small.id])
    )
    fresh_session.commit()
    assert run.status == "succeeded"
    assert run_artifact_ids(run) == [small.id]
    assert fresh_session.get(Artifact, small.id).included_in_analysis_run is True
    assert fresh_session.get(Artifact, oversized.id).included_in_analysis_run is False


def test_preflight_exact_200_vs_201_chunk_boundary(fresh_session):
    chunker = SourceAwareLineWindowChunker()
    body_200 = "\n".join(f"plain log line {i}" for i in range(6806))
    body_201 = "\n".join(f"plain log line {i}" for i in range(6807))
    assert len(chunker.chunk("logs", "boundary-200.log", body_200)) == 200
    assert len(chunker.chunk("logs", "boundary-201.log", body_201)) == 201

    incident = IncidentService(fresh_session).create(IncidentCreate(title="Boundary"))
    ok_artifact = ArtifactService(fresh_session).create(
        incident.id, ArtifactCreate(source_type="logs", source_name="ok-200.log", body=body_200)
    )
    over_artifact = ArtifactService(fresh_session).create(
        incident.id, ArtifactCreate(source_type="logs", source_name="over-201.log", body=body_201)
    )
    fresh_session.commit()

    with pytest.raises(RetrievalBudgetExceededError) as excinfo:
        AnalysisService(fresh_session).start_run(
            incident.id, AnalysisRunCreate(artifact_ids=[over_artifact.id])
        )
    assert excinfo.value.actual_chunks == 201
    assert excinfo.value.limit == 200

    ok_run = AnalysisService(fresh_session).start_run(
        incident.id, AnalysisRunCreate(artifact_ids=[ok_artifact.id])
    )
    fresh_session.commit()
    assert ok_run.status == "succeeded"


def test_preflight_uses_same_custom_chunker_instance_as_stage_runner(fresh_session):
    class FixedThreeChunker:
        version = "fixed-three-1"

        def __init__(self) -> None:
            self.calls = 0

        def chunk(self, source_type: str, source_name: str, body: str) -> list[Chunk]:
            self.calls += 1
            return [
                Chunk(source_type=source_type, source_name=source_name, line_start=1, line_end=1, text=body)
                for _ in range(3)
            ]

    incident, artifact = _incident_with_artifact(fresh_session, body="one line")
    chunker = FixedThreeChunker()
    # 1 artifact -> 3 chunks > budget 2 -> rejected by preflight using custom chunker.
    with pytest.raises(RetrievalBudgetExceededError) as excinfo:
        AnalysisService(
            fresh_session,
            chunker=chunker,
            reasoning_budget=ReasoningBudget(max_retrieval_chunks_per_role=2),
        ).start_run(incident.id, AnalysisRunCreate(artifact_ids=[artifact.id]))

    assert excinfo.value.chunking_strategy == "fixed-three-1"
    assert excinfo.value.actual_chunks == 3
    assert chunker.calls == 1


def test_custom_retrieval_strategy_skips_preflight_and_enforces_runtime_budget(fresh_session):
    class FilteringRetrievalStrategy:
        version = "custom-filter-1"

        def __init__(self, chunk_limit: int | None) -> None:
            self.chunk_limit = chunk_limit

        def select_for_rca(self, *, session, run, artifacts, timeline_events):
            chunks = [
                RetrievedChunk(
                    chunk_id=f"c-{i}",
                    artifact_id=artifacts[0].id,
                    sequence=i + 1,
                    line_start=1,
                    line_end=1,
                )
                for i in range(self.chunk_limit or 0)
            ]
            return RetrievalResult(artifacts=tuple(artifacts), chunks=tuple(chunks), query="custom")

    incident = IncidentService(fresh_session).create(IncidentCreate(title="Custom retrieval"))
    # 6 lines, chunked normally to 1 chunk, but custom strategy emits 5 chunks (> budget 4).
    artifact = ArtifactService(fresh_session).create(
        incident.id,
        ArtifactCreate(source_type="logs", source_name="custom.log", body="secret line\nsecond"),
    )
    fresh_session.commit()

    run = AnalysisService(
        fresh_session,
        retrieval_strategy=FilteringRetrievalStrategy(chunk_limit=5),
        reasoning_budget=ReasoningBudget(max_retrieval_chunks_per_role=4),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "failed"
    assert run.completed_at is not None
    assert run.failure_code == "budget_exhausted"
    assert run.failed_substep == "builder:generate"
    assert "5 chunks" in run.error
    assert "4 chunks" in run.error
    assert "custom.log" in run.error
    assert "secret line" not in run.error
    # Historical lock and RunArtifact remain preserved on failed runtime run.
    assert fresh_session.get(Artifact, artifact.id).included_in_analysis_run is True
    assert run_artifact_ids(run) == [artifact.id]


def test_execute_persists_terminal_failed_state_even_when_session_needs_rollback(fresh_session):
    incident, artifact = _incident_with_artifact(fresh_session)

    class DirtyTransactionExecutor:
        def execute(self, run, recorder):
            # Force a SQLAlchemy constraint violation mid-execution so the session enters
            # PendingRollbackError before AnalysisService._execute catches it.
            fresh_session.add(RunArtifact(run_id=None, artifact_id=artifact.id))
            fresh_session.flush()

    service = AnalysisService(fresh_session, executor=DirtyTransactionExecutor())
    run = service.start_run(incident.id, AnalysisRunCreate(), execute_inline=False)
    fresh_session.commit()

    service.execute_run(run.id, commit_progress=True)

    persisted = fresh_session.get(AnalysisRun, run.id)
    assert persisted is not None
    assert persisted.status == "failed"
    assert persisted.completed_at is not None
    assert persisted.error
    assert fresh_session.get(Artifact, artifact.id).included_in_analysis_run is True
