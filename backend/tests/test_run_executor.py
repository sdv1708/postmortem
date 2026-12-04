from __future__ import annotations

import pytest

from postmortem.db import make_session_factory
from postmortem.models import AnalysisRun, Artifact, RunStageEvent
from postmortem.pipeline import RUN_STAGES
from postmortem.schemas import AnalysisRunCreate, ArtifactCreate, IncidentCreate
from postmortem.services import (
    AnalysisService,
    ArtifactService,
    IncidentService,
    StageFailedError,
    StagedRunExecutor,
    StageRecorder,
)


def _incident_with_artifact(session):
    incident = IncidentService(session).create(IncidentCreate(title="Deploy ambiguity"))
    ArtifactService(session).create(
        incident.id, ArtifactCreate(source_type="logs", source_name="api.log", body="a\nb")
    )
    session.commit()
    return incident


def _events(session, run_id):
    return list(
        session.query(RunStageEvent)
        .filter(RunStageEvent.run_id == run_id)
        .order_by(RunStageEvent.sequence)
    )


def test_default_run_records_six_stages_in_order(fresh_session):
    incident = _incident_with_artifact(fresh_session)
    run = AnalysisService(fresh_session).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    events = _events(fresh_session, run.id)
    assert [e.stage for e in events] == list(RUN_STAGES)
    assert all(e.status == "succeeded" for e in events)
    assert [e.sequence for e in events] == [1, 2, 3, 4, 5, 6]
    assert all(e.attempt == 1 for e in events)
    assert run.status == "succeeded"


def test_each_stage_persisted_before_the_next_starts(fresh_session):
    incident = _incident_with_artifact(fresh_session)
    snapshots: list[list[str]] = []

    def runner(stage, attempt, run):
        # Inspect the durable state before the next stage can write to it.
        prior = _events(fresh_session, run.id)
        snapshots.append([f"{e.stage}:{e.status}" for e in prior])
        return None

    executor = StagedRunExecutor(stage_runner=runner)
    run = AnalysisService(fresh_session, executor=executor).start_run(
        incident.id, AnalysisRunCreate()
    )
    fresh_session.commit()

    # When stage N begins, stages 1..N-1 are persisted as succeeded and stage N
    # is persisted as running.
    assert snapshots[0] == ["normalizing_evidence:running"]
    assert snapshots[1] == [
        "normalizing_evidence:succeeded",
        "extracting_incident_facts:running",
    ]
    assert snapshots[5][0] == "normalizing_evidence:succeeded"
    assert snapshots[5][-1] == "flagging_unsupported_claims:running"
    assert run.status == "succeeded"


def test_commit_progress_makes_stage_transitions_visible_to_other_sessions(fresh_session):
    incident = _incident_with_artifact(fresh_session)
    run = AnalysisService(fresh_session).start_run(
        incident.id, AnalysisRunCreate(), execute_inline=False
    )
    fresh_session.commit()
    observer_factory = make_session_factory(fresh_session.get_bind())
    snapshots: list[tuple[str, list[str]]] = []

    def runner(stage, attempt, run):
        observer = observer_factory()
        try:
            observed_run = observer.get(AnalysisRun, run.id)
            events = _events(observer, run.id)
            snapshots.append(
                (
                    observed_run.status,
                    [f"{event.stage}:{event.status}" for event in events],
                )
            )
        finally:
            observer.close()
        return None

    executor = StagedRunExecutor(stage_runner=runner)
    AnalysisService(fresh_session, executor=executor).execute_run(
        run.id, commit_progress=True
    )
    fresh_session.commit()

    assert snapshots[0] == ("running", ["normalizing_evidence:running"])
    assert snapshots[1] == (
        "running",
        [
            "normalizing_evidence:succeeded",
            "extracting_incident_facts:running",
        ],
    )
    assert snapshots[-1][1][-1] == "flagging_unsupported_claims:running"


def test_stage_retried_once_then_succeeds(fresh_session):
    incident = _incident_with_artifact(fresh_session)

    def runner(stage, attempt, run):
        if stage == "verifying_citations" and attempt == 1:
            raise RuntimeError("flaky verifier")
        return None

    executor = StagedRunExecutor(stage_runner=runner)
    run = AnalysisService(fresh_session, executor=executor).start_run(
        incident.id, AnalysisRunCreate()
    )
    fresh_session.commit()

    events = _events(fresh_session, run.id)
    verifying = [e for e in events if e.stage == "verifying_citations"]
    assert [e.status for e in verifying] == ["failed", "succeeded"]
    assert [e.attempt for e in verifying] == [1, 2]
    # The run completes all six stages despite the one retry.
    assert run.status == "succeeded"
    assert [e.stage for e in events if e.status == "succeeded"] == list(RUN_STAGES)


def test_stage_failing_twice_fails_run_and_preserves_prior_outputs(fresh_session):
    incident = _incident_with_artifact(fresh_session)

    def runner(stage, attempt, run):
        if stage == "analyzing_causal_hypotheses":
            raise RuntimeError("model unavailable")
        return None

    executor = StagedRunExecutor(stage_runner=runner)
    service = AnalysisService(fresh_session, executor=executor)
    run = service.start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    events = _events(fresh_session, run.id)
    stages_seen = [e.stage for e in events]

    # Stages 1-2 succeeded and remain inspectable.
    assert events[0].stage == "normalizing_evidence" and events[0].status == "succeeded"
    assert events[1].stage == "extracting_incident_facts" and events[1].status == "succeeded"
    # The failing stage produced exactly two failed attempts (original + retry).
    rca = [e for e in events if e.stage == "analyzing_causal_hypotheses"]
    assert [e.status for e in rca] == ["failed", "failed"]
    assert [e.attempt for e in rca] == [1, 2]
    assert "verifying_citations" not in stages_seen
    assert "drafting_postmortem" not in stages_seen
    assert "flagging_unsupported_claims" not in stages_seen

    assert run.status == "failed"
    assert "analyzing_causal_hypotheses" in run.error
    artifact = fresh_session.query(Artifact).filter_by(incident_id=incident.id).first()
    assert artifact.included_in_analysis_run is True


def test_stage_warning_codes_and_duration_are_recorded(fresh_session):
    incident = _incident_with_artifact(fresh_session)

    def runner(stage, attempt, run):
        if stage == "flagging_unsupported_claims":
            return {"warning_codes": ["uncited_claim"]}
        return None

    executor = StagedRunExecutor(stage_runner=runner)
    run = AnalysisService(fresh_session, executor=executor).start_run(
        incident.id, AnalysisRunCreate()
    )
    fresh_session.commit()

    events = _events(fresh_session, run.id)
    flagging = next(e for e in events if e.stage == "flagging_unsupported_claims")
    assert flagging.warning_codes == ["uncited_claim"]
    assert all(e.duration_ms is not None and e.duration_ms >= 0 for e in events)
    assert run.status == "succeeded"


def test_stage_recorder_continues_sequence_from_existing_events(fresh_session):
    incident = _incident_with_artifact(fresh_session)
    service = AnalysisService(fresh_session)
    run = service.start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    # A fresh recorder for the same run must not restart numbering at 1.
    recorder = StageRecorder(fresh_session, run)
    event = recorder.begin("normalizing_evidence", attempt=1)
    fresh_session.commit()
    assert event.sequence == len(RUN_STAGES) + 1


def test_stage_runner_returning_non_dict_fails_the_stage(fresh_session):
    # A misbehaving stage runner that returns a non-dict is treated as a stage
    # failure (recorded + retried), not an uncaught crash.
    incident = _incident_with_artifact(fresh_session)

    def runner(stage, attempt, run):
        if stage == "verifying_citations":
            return "not a dict"
        return None

    executor = StagedRunExecutor(stage_runner=runner)
    run = AnalysisService(fresh_session, executor=executor).start_run(
        incident.id, AnalysisRunCreate()
    )
    fresh_session.commit()

    events = _events(fresh_session, run.id)
    verifying = [e for e in events if e.stage == "verifying_citations"]
    assert [e.status for e in verifying] == ["failed", "failed"]
    assert run.status == "failed"
    assert "verifying_citations" in run.error


def test_placeholder_executor_records_no_stages(fresh_session):
    from postmortem.services import PlaceholderRunExecutor

    incident = _incident_with_artifact(fresh_session)
    run = AnalysisService(fresh_session, executor=PlaceholderRunExecutor()).start_run(
        incident.id, AnalysisRunCreate()
    )
    fresh_session.commit()

    assert _events(fresh_session, run.id) == []
    assert run.status == "succeeded"


def test_staged_executor_raises_typed_stage_failed_error(fresh_session):
    incident = _incident_with_artifact(fresh_session)
    run = AnalysisService(fresh_session).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    def runner(stage, attempt, run):
        raise RuntimeError("always down")

    recorder = StageRecorder(fresh_session, run)
    with pytest.raises(StageFailedError) as excinfo:
        StagedRunExecutor(stage_runner=runner).execute(run, recorder)
    assert excinfo.value.stage == "normalizing_evidence"
    assert "always down" in excinfo.value.error


def test_restart_immediately_after_admission_reconciles_queued_run_without_duplicating_work(
    tmp_path,
):
    from postmortem.app import create_app
    from postmortem.config import Settings
    from postmortem.models import RunArtifact
    from postmortem.pipeline import FAILURE_SERVER_RESTARTED

    database_url = f"sqlite:///{tmp_path}/restart-admission.db"
    settings = Settings(
        database_url=database_url, api_token=None, dev_bypass=True, cors_origins=()
    )

    app1 = create_app(settings)
    try:
        with app1.state.session_factory() as session:
            incident = _incident_with_artifact(session)
            run = AnalysisService(session).start_run(
                incident.id, AnalysisRunCreate(), execute_inline=False
            )
            session.commit()
            run_id = run.id
            incident_id = incident.id
            assert run.status == "queued"
    finally:
        app1.state.engine.dispose()

    # Simulate a server restart immediately after admission before background execution starts.
    app2 = create_app(settings)
    try:
        with app2.state.session_factory() as session:
            reconciled = session.get(AnalysisRun, run_id)
            assert reconciled is not None
            assert reconciled.status == "failed"
            assert reconciled.failure_code == FAILURE_SERVER_RESTARTED
            assert reconciled.failed_substep is None
            assert reconciled.completed_at is not None
            assert "server restart" in (reconciled.error or "").lower()

            # Evidence locks committed at admission are preserved.
            locks = session.query(RunArtifact).filter_by(run_id=run_id).all()
            assert len(locks) == 1
            artifact = session.query(Artifact).filter_by(incident_id=incident_id).first()
            assert artifact is not None and artifact.included_in_analysis_run is True

            # Late or duplicate execution attempts must not run any stage work.
            calls: list[str] = []

            def counting_runner(stage, attempt, run):
                calls.append(f"{stage}:{attempt}")
                return None

            AnalysisService(
                session, executor=StagedRunExecutor(stage_runner=counting_runner)
            ).execute_run(run_id, commit_progress=True)
            assert calls == []
            first_completed_at = reconciled.completed_at
            first_error = reconciled.error
    finally:
        app2.state.engine.dispose()

    # A second restart is idempotent and leaves the reconciled run untouched.
    app3 = create_app(settings)
    try:
        with app3.state.session_factory() as session:
            still_failed = session.get(AnalysisRun, run_id)
            assert still_failed is not None
            assert still_failed.status == "failed"
            assert still_failed.failure_code == FAILURE_SERVER_RESTARTED
            assert still_failed.completed_at == first_completed_at
            assert still_failed.error == first_error
    finally:
        app3.state.engine.dispose()


def test_restart_after_stage_commit_preserves_completed_evidence_and_stops_without_replaying(
    tmp_path,
):
    from postmortem.app import create_app
    from postmortem.config import Settings
    from postmortem.models import EvidenceChunk, EvidenceRef, TimelineEvent
    from postmortem.pipeline import FAILURE_SERVER_RESTARTED
    from postmortem.services import PipelineStageRunner

    database_url = f"sqlite:///{tmp_path}/restart-mid-stage.db"
    settings = Settings(
        database_url=database_url, api_token=None, dev_bypass=True, cors_origins=()
    )

    class _SimulatedProcessKill(BaseException):
        pass

    app1 = create_app(settings)
    try:
        with app1.state.session_factory() as session:
            incident = IncidentService(session).create(IncidentCreate(title="Restart mid-run"))
            ArtifactService(session).create(
                incident.id,
                ArtifactCreate(
                    source_type="logs",
                    source_name="api.log",
                    body="2026-06-01T14:30:00Z ERROR connection pool exhausted\n2026-06-01T14:31:00Z WARN retry spike",
                ),
            )
            session.commit()
            run = AnalysisService(session).start_run(
                incident.id, AnalysisRunCreate(), execute_inline=False
            )
            session.commit()
            run_id = run.id
            incident_id = incident.id

            real_runner = PipelineStageRunner(session)

            def crash_during_causal(stage, attempt, current_run):
                if stage == "analyzing_causal_hypotheses":
                    # Stage 3 has already committed its 'running' event via StageRecorder.
                    raise _SimulatedProcessKill("SIGKILL")
                return real_runner(stage, attempt, current_run)

            with pytest.raises(_SimulatedProcessKill):
                AnalysisService(
                    session, executor=StagedRunExecutor(stage_runner=crash_during_causal)
                ).execute_run(run_id, commit_progress=True)
    finally:
        app1.state.engine.dispose()

    # Simulate server restart after stages 1-2 committed and stage 3 was in flight.
    app2 = create_app(settings)
    try:
        with app2.state.session_factory() as session:
            reconciled = session.get(AnalysisRun, run_id)
            assert reconciled is not None
            assert reconciled.status == "failed"
            assert reconciled.failure_code == FAILURE_SERVER_RESTARTED
            assert reconciled.failed_substep == "analyzing_causal_hypotheses"
            assert reconciled.completed_at is not None
            assert "normalizing_evidence" in (reconciled.error or "")
            assert "extracting_incident_facts" in (reconciled.error or "")

            events = _events(session, run_id)
            assert [(e.stage, e.status) for e in events] == [
                ("normalizing_evidence", "succeeded"),
                ("extracting_incident_facts", "succeeded"),
                ("analyzing_causal_hypotheses", "failed"),
            ]
            interrupted = events[-1]
            assert interrupted.completed_at is not None
            assert interrupted.duration_ms is not None and interrupted.duration_ms >= 0
            assert "server restart" in (interrupted.error or "").lower()

            # All outputs committed by completed stages survive intact.
            chunks = session.query(EvidenceChunk).filter_by(run_id=run_id).all()
            timeline = session.query(TimelineEvent).filter_by(run_id=run_id).all()
            assert len(chunks) >= 1
            assert len(timeline) >= 1
            refs = (
                session.query(EvidenceRef)
                .filter(EvidenceRef.timeline_event_id.in_([t.id for t in timeline]))
                .all()
            )
            assert len(refs) >= 1

            # Attempting to re-execute the reconciled run performs zero work.
            calls: list[str] = []

            def counting_runner(stage, attempt, current_run):
                calls.append(f"{stage}:{attempt}")
                return None

            AnalysisService(
                session, executor=StagedRunExecutor(stage_runner=counting_runner)
            ).execute_run(run_id, commit_progress=True)
            assert calls == []

            # A new run on the same incident still succeeds cleanly.
            fresh_run = AnalysisService(session).start_run(incident_id, AnalysisRunCreate())
            session.commit()
            assert fresh_run.status == "succeeded"
    finally:
        app2.state.engine.dispose()


def test_restart_between_committed_stages_records_next_pending_stage(tmp_path):
    from postmortem.app import create_app
    from postmortem.config import Settings
    from postmortem.pipeline import FAILURE_SERVER_RESTARTED

    database_url = f"sqlite:///{tmp_path}/restart-between-stages.db"
    settings = Settings(
        database_url=database_url, api_token=None, dev_bypass=True, cors_origins=()
    )

    app1 = create_app(settings)
    try:
        with app1.state.session_factory() as session:
            incident = _incident_with_artifact(session)
            run = AnalysisService(session).start_run(
                incident.id, AnalysisRunCreate(), execute_inline=False
            )
            run.status = "running"
            recorder = StageRecorder(session, run, commit_on_change=True)
            event = recorder.begin("normalizing_evidence", attempt=1)
            recorder.succeed(event)
            session.commit()
            run_id = run.id
    finally:
        app1.state.engine.dispose()

    app2 = create_app(settings)
    try:
        with app2.state.session_factory() as session:
            reconciled = session.get(AnalysisRun, run_id)
            assert reconciled is not None
            assert reconciled.status == "failed"
            assert reconciled.failure_code == FAILURE_SERVER_RESTARTED
            assert reconciled.failed_substep == "extracting_incident_facts"
            events = _events(session, run_id)
            assert [(e.stage, e.status) for e in events] == [
                ("normalizing_evidence", "succeeded")
            ]
    finally:
        app2.state.engine.dispose()


def test_execute_run_atomic_claim_prevents_duplicate_execution(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Lock

    from postmortem.app import create_app
    from postmortem.config import Settings

    database_url = f"sqlite:///{tmp_path}/atomic-claim.db"
    app = create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )
    try:
        with app.state.session_factory() as session:
            incident = _incident_with_artifact(session)
            run = AnalysisService(session).start_run(
                incident.id, AnalysisRunCreate(), execute_inline=False
            )
            session.commit()
            run_id = run.id

        barrier = Barrier(2)
        calls: list[str] = []
        calls_lock = Lock()

        def worker():
            session = app.state.session_factory()
            try:
                def counting_runner(stage, attempt, current_run):
                    with calls_lock:
                        calls.append(f"{stage}:{attempt}")
                    return None

                barrier.wait()
                AnalysisService(
                    session, executor=StagedRunExecutor(stage_runner=counting_runner)
                ).execute_run(run_id, commit_progress=True)
                session.commit()
            finally:
                session.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker) for _ in range(2)]
            for future in futures:
                future.result()

        # Exactly one worker claimed and executed the six stages.
        assert calls == [f"{stage}:1" for stage in RUN_STAGES]
    finally:
        app.state.engine.dispose()


def test_second_instance_startup_does_not_fail_active_runs_from_live_instance(tmp_path):
    from datetime import datetime, timedelta, timezone

    from postmortem.app import create_app
    from postmortem.config import Settings

    database_url = f"sqlite:///{tmp_path}/multi-instance.db"
    settings = Settings(
        database_url=database_url, api_token=None, dev_bypass=True, cors_origins=()
    )

    app1 = create_app(settings)
    app2 = None
    try:
        with app1.state.session_factory() as session:
            incident = _incident_with_artifact(session)
            queued_run = AnalysisService(
                session, owner_id=app1.state.instance_id
            ).start_run(incident.id, AnalysisRunCreate(), execute_inline=False)
            running_run = AnalysisService(
                session, owner_id=app1.state.instance_id
            ).start_run(incident.id, AnalysisRunCreate(), execute_inline=False)
            running_run.status = "running"
            running_run.lease_expires_at = datetime.now(timezone.utc) + timedelta(seconds=60)
            session.commit()
            queued_id = queued_run.id
            running_id = running_run.id

        # Second instance boots against the same DB while app1 is still alive.
        app2 = create_app(settings)

        with app1.state.session_factory() as session:
            q = session.get(AnalysisRun, queued_id)
            r = session.get(AnalysisRun, running_id)
            assert q is not None and q.status == "queued" and q.failure_code is None
            assert r is not None and r.status == "running" and r.failure_code is None

            # Instance 1 executes its queued run to completion without failure_code contamination.
            AnalysisService(
                session, owner_id=app1.state.instance_id
            ).execute_run(queued_id, commit_progress=True)
            session.commit()
            session.refresh(q)
            assert q.status == "succeeded"
            assert q.failure_code is None
            assert q.lease_expires_at is None
    finally:
        if app2 is not None:
            app2.state.engine.dispose()
        app1.state.engine.dispose()


def test_reconcile_immediately_reclaims_dead_local_pid_even_before_lease_expiry(fresh_session):
    import socket
    from datetime import datetime, timedelta, timezone

    from postmortem.pipeline import FAILURE_SERVER_RESTARTED
    from postmortem.services import reconcile_interrupted_runs

    incident = _incident_with_artifact(fresh_session)
    host = socket.gethostname()
    dead_owner = f"{host}:999999:deadtoken"
    live_owner = f"{host}:123456:livetoken"

    dead_run = AnalysisService(fresh_session, owner_id=dead_owner).start_run(
        incident.id, AnalysisRunCreate(), execute_inline=False
    )
    live_run = AnalysisService(fresh_session, owner_id=live_owner).start_run(
        incident.id, AnalysisRunCreate(), execute_inline=False
    )
    now = datetime.now(timezone.utc)
    dead_run.lease_expires_at = now + timedelta(seconds=60)
    live_run.lease_expires_at = now + timedelta(seconds=60)
    fresh_session.flush()

    reconciled = reconcile_interrupted_runs(
        fresh_session,
        now=now,
        current_host=host,
        is_pid_alive=lambda pid: pid == 123456,
    )
    assert [r.id for r in reconciled] == [dead_run.id]
    assert dead_run.status == "failed"
    assert dead_run.failure_code == FAILURE_SERVER_RESTARTED
    assert dead_run.lease_expires_at is None
    assert live_run.status == "queued"
    assert live_run.failure_code is None


def test_reconcile_reclaims_remote_host_only_after_lease_expires(fresh_session):
    from datetime import datetime, timedelta, timezone

    from postmortem.pipeline import FAILURE_SERVER_RESTARTED
    from postmortem.services import reconcile_interrupted_runs

    incident = _incident_with_artifact(fresh_session)
    remote_owner = "other-host:4242:remotetok"
    run = AnalysisService(fresh_session, owner_id=remote_owner).start_run(
        incident.id, AnalysisRunCreate(), execute_inline=False
    )
    run.status = "running"
    base_time = datetime.now(timezone.utc)
    run.lease_expires_at = base_time + timedelta(seconds=30)
    fresh_session.flush()

    # Before lease expiry, remote-owned run is untouched even if local PID check returns False.
    reconciled_early = reconcile_interrupted_runs(
        fresh_session,
        now=base_time,
        current_host="local-host",
        is_pid_alive=lambda _pid: False,
    )
    assert reconciled_early == []
    assert run.status == "running"

    # Once lease expires, remote-owned run is reconciled.
    reconciled_expired = reconcile_interrupted_runs(
        fresh_session,
        now=base_time + timedelta(seconds=31),
        current_host="local-host",
        is_pid_alive=lambda _pid: False,
    )
    assert [r.id for r in reconciled_expired] == [run.id]
    assert run.status == "failed"
    assert run.failure_code == FAILURE_SERVER_RESTARTED


def test_execute_does_not_overwrite_externally_reconciled_run_to_succeeded(tmp_path):
    from datetime import datetime, timedelta, timezone

    from postmortem.app import create_app
    from postmortem.config import Settings
    from postmortem.pipeline import FAILURE_SERVER_RESTARTED
    from postmortem.services import reconcile_interrupted_runs

    database_url = f"sqlite:///{tmp_path}/ownership-guard.db"
    app = create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )
    try:
        with app.state.session_factory() as session:
            incident = _incident_with_artifact(session)
            run = AnalysisService(
                session, owner_id=app.state.instance_id
            ).start_run(incident.id, AnalysisRunCreate(), execute_inline=False)
            session.commit()
            run_id = run.id

            def runner_with_external_reconcile(stage, attempt, current_run):
                if stage == "normalizing_evidence":
                    # Simulate lease expiry + another instance reconciling while stage runs.
                    with app.state.session_factory() as other_session:
                        target = other_session.get(AnalysisRun, run_id)
                        assert target is not None
                        target.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
                        other_session.flush()
                        reconciled = reconcile_interrupted_runs(other_session)
                        assert len(reconciled) == 1
                        other_session.commit()
                return None

            AnalysisService(
                session,
                owner_id=app.state.instance_id,
                executor=StagedRunExecutor(stage_runner=runner_with_external_reconcile),
            ).execute_run(run_id, commit_progress=True)
            session.commit()

            final = session.get(AnalysisRun, run_id)
            assert final is not None
            assert final.status == "failed"
            assert final.failure_code == FAILURE_SERVER_RESTARTED
    finally:
        app.state.engine.dispose()
