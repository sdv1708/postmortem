from __future__ import annotations

from fastapi import BackgroundTasks
from fastapi.testclient import TestClient

from postmortem.api.analysis_runs import execute_analysis_run_background, schedule_analysis_run
from tests._fakes import FakeIncidentJudge


def create_incident(client: TestClient, auth_headers) -> str:
    resp = client.post("/api/incidents", json={"title": "Run test incident"}, headers=auth_headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def add_artifact(client: TestClient, auth_headers, incident_id: str, body: str = "line one\nline two") -> str:
    resp = client.post(
        f"/api/incidents/{incident_id}/artifacts",
        json={"source_type": "logs", "source_name": "api.log", "body": body},
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_start_run_returns_pollable_status(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    artifact_id = add_artifact(client, auth_headers, incident_id)

    start = client.post(
        f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers
    )
    assert start.status_code == 201, start.text
    run = start.json()
    assert run["status"] in {"queued", "running", "succeeded"}
    assert run["artifact_ids"] == [artifact_id]
    assert run["experiment_metadata"]["pipeline_version"] == "mvp-0"

    status_resp = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{run['id']}", headers=auth_headers
    )
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "succeeded"
    assert status_resp.json()["completed_at"] is not None


def test_started_run_locks_artifact_against_delete_and_replace(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    artifact_id = add_artifact(client, auth_headers, incident_id)

    client.post(f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers)

    locked = client.get(
        f"/api/incidents/{incident_id}/artifacts/{artifact_id}", headers=auth_headers
    )
    assert locked.json()["included_in_analysis_run"] is True

    delete_resp = client.delete(
        f"/api/incidents/{incident_id}/artifacts/{artifact_id}", headers=auth_headers
    )
    assert delete_resp.status_code == 409

    replace_resp = client.put(
        f"/api/incidents/{incident_id}/artifacts/{artifact_id}",
        json={"source_type": "logs", "source_name": "api.log", "body": "tampered"},
        headers=auth_headers,
    )
    assert replace_resp.status_code == 409


def test_locked_artifact_body_remains_citation_source_of_truth(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    original = "14:28 deploy started\n14:32 api 500s spike"
    artifact_id = add_artifact(client, auth_headers, incident_id, body=original)

    client.post(f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers)

    fetched = client.get(
        f"/api/incidents/{incident_id}/artifacts/{artifact_id}", headers=auth_headers
    )
    assert fetched.json()["body"] == original
    assert fetched.json()["lines"][1] == {"number": 2, "text": "14:32 api 500s spike"}


def test_start_run_without_artifacts_is_rejected(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    resp = client.post(
        f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers
    )
    assert resp.status_code == 422
    assert resp.json()["detail"] == "cannot start an analysis run without artifacts"


def test_start_run_with_unknown_artifact_returns_404(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    add_artifact(client, auth_headers, incident_id)
    resp = client.post(
        f"/api/incidents/{incident_id}/analysis-runs",
        json={"artifact_ids": ["does-not-exist"]},
        headers=auth_headers,
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == "artifact not found"


def test_start_run_for_unknown_incident_returns_404(client: TestClient, auth_headers):
    resp = client.post(
        "/api/incidents/does-not-exist/analysis-runs", json={}, headers=auth_headers
    )
    assert resp.status_code == 404


def test_list_runs_returns_started_runs_newest_first(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    add_artifact(client, auth_headers, incident_id)

    first = client.post(
        f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers
    ).json()
    second = client.post(
        f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers
    ).json()

    resp = client.get(f"/api/incidents/{incident_id}/analysis-runs", headers=auth_headers)
    assert resp.status_code == 200
    ids = [run["id"] for run in resp.json()]
    assert ids[:2] == [second["id"], first["id"]]


def test_unknown_run_returns_404(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    resp = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/nope", headers=auth_headers
    )
    assert resp.status_code == 404


def test_analysis_runs_require_auth(client: TestClient):
    resp = client.get("/api/incidents/whatever/analysis-runs")
    assert resp.status_code == 401


def test_run_status_exposes_six_ordered_stage_events(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    add_artifact(client, auth_headers, incident_id)

    run = client.post(
        f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers
    ).json()

    status_resp = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{run['id']}", headers=auth_headers
    )
    assert status_resp.status_code == 200
    body = status_resp.json()
    stages = [event["stage"] for event in body["stage_events"]]
    assert stages == [
        "normalizing_evidence",
        "extracting_incident_facts",
        "analyzing_causal_hypotheses",
        "verifying_citations",
        "drafting_postmortem",
        "flagging_unsupported_claims",
    ]
    assert all(event["status"] == "succeeded" for event in body["stage_events"])
    assert all(event["duration_ms"] is not None for event in body["stage_events"])
    # Causal analysis records its reasoning budget even when no model is called.
    for event in body["stage_events"]:
        if event["stage"] == "analyzing_causal_hypotheses":
            assert "reasoning_budget" in (event["usage"] or {})
        else:
            assert event["usage"] is None


def test_run_status_is_terminal_and_pollable_after_start(client: TestClient, auth_headers):
    # TestClient completes background work before the first poll.
    incident_id = create_incident(client, auth_headers)
    add_artifact(client, auth_headers, incident_id)
    run = client.post(
        f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers
    ).json()

    first_poll = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{run['id']}", headers=auth_headers
    ).json()
    second_poll = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{run['id']}", headers=auth_headers
    ).json()

    assert first_poll["status"] == "succeeded"
    assert len(first_poll["stage_events"]) == 6
    # Polling is idempotent: repeated reads return stable terminal state.
    assert second_poll["status"] == "succeeded"
    assert second_poll["stage_events"] == first_poll["stage_events"]


def test_start_run_returns_queued_state_before_background_execution(
    app, client: TestClient, auth_headers
):
    scheduled: list[tuple[object, str]] = []

    def capture_background_task(background_tasks, session_factory, run_id):
        scheduled.append((session_factory, run_id))

    app.state.run_scheduler = capture_background_task

    incident_id = create_incident(client, auth_headers)
    artifact_id = add_artifact(client, auth_headers, incident_id)

    start = client.post(
        f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers
    )

    assert start.status_code == 201, start.text
    queued = start.json()
    assert queued["status"] == "queued"
    assert queued["artifact_ids"] == [artifact_id]
    assert queued["stage_events"] == []
    assert len(scheduled) == 1

    first_poll = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{queued['id']}", headers=auth_headers
    ).json()
    assert first_poll["status"] == "queued"
    assert first_poll["stage_events"] == []

    session_factory, run_id = scheduled[0]
    execute_analysis_run_background(session_factory, run_id)

    terminal = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{queued['id']}", headers=auth_headers
    ).json()
    assert terminal["status"] == "succeeded"
    assert [event["stage"] for event in terminal["stage_events"]] == [
        "normalizing_evidence",
        "extracting_incident_facts",
        "analyzing_causal_hypotheses",
        "verifying_citations",
        "drafting_postmortem",
        "flagging_unsupported_claims",
    ]


def test_default_scheduler_threads_app_settings_into_background_execution(settings):
    background_tasks = BackgroundTasks()
    session_factory = object()

    schedule_analysis_run(background_tasks, session_factory, "run-id", settings)

    task = background_tasks.tasks[0]
    assert task.args == (session_factory, "run-id", settings)


def test_run_records_chunking_strategy_version(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    add_artifact(client, auth_headers, incident_id)
    run = client.post(
        f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers
    ).json()
    assert run["experiment_metadata"]["chunking_strategy"] == "source-aware-1"


def test_timeline_endpoint_returns_sorted_cited_events(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    add_artifact(
        client,
        auth_headers,
        incident_id,
        body=(
            "2026-05-09T14:32:02Z api 500 rate climbing\n"
            "2026-05-09T14:28:31Z deploy v184 rolled out"
        ),
    )
    run = client.post(
        f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers
    ).json()

    resp = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{run['id']}/timeline",
        headers=auth_headers,
    )
    assert resp.status_code == 200
    events = resp.json()
    assert [e["sequence"] for e in events] == [1, 2]
    # Chronological: the 14:28 event sorts before the 14:32 event.
    assert events[0]["normalized_ts"] < events[1]["normalized_ts"]
    first_ref = events[0]["evidence_refs"][0]
    assert first_ref["line_start"] == 2  # the 14:28 line is line 2 of the body
    assert first_ref["snippet"] == "2026-05-09T14:28:31Z deploy v184 rolled out"
    assert first_ref["confidence_score"] == 1.0
    assert first_ref["verifier_status"] == "verified"


def test_timeline_endpoint_marks_inferred_timestamps_uncertain(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    add_artifact(client, auth_headers, incident_id, body="14:40 dashboards went red")
    run = client.post(
        f"/api/incidents/{incident_id}/analysis-runs", json={}, headers=auth_headers
    ).json()

    events = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{run['id']}/timeline",
        headers=auth_headers,
    ).json()
    assert len(events) == 1
    assert events[0]["uncertain"] is True
    assert events[0]["normalized_ts"] is None
    assert events[0]["original_ts_text"] == "14:40"


def test_timeline_endpoint_unknown_run_returns_404(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    resp = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/nope/timeline", headers=auth_headers
    )
    assert resp.status_code == 404


def test_timeline_endpoint_requires_auth(client: TestClient):
    resp = client.get("/api/incidents/x/analysis-runs/y/timeline")
    assert resp.status_code == 401


def seed_scenario_incident(client: TestClient, auth_headers, scenario_id: str = "config-drift"):
    """Seed a real product incident + succeeded run from a demo scenario fixture."""
    resp = client.post(f"/api/scenarios/{scenario_id}/seed", headers=auth_headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["run_status"] == "succeeded"
    return body["incident_id"], body["run_id"]


def test_incident_evaluation_runs_floor_only(client: TestClient, auth_headers):
    incident_id, run_id = seed_scenario_incident(client, auth_headers)

    resp = client.post(
        f"/api/incidents/{incident_id}/analysis-runs/{run_id}/evaluation",
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()

    # A real incident is graded on the ground-truth-free floor only: no judge, and
    # the incident/run links are populated.
    assert body["evaluation_kind"] == "incident"
    assert body["incident_id"] == incident_id
    assert body["analysis_run_id"] == run_id
    assert body["judge_scores"] is None
    assert body["passed"] is True

    names = {check["name"] for check in body["checks"]}
    assert "citation_integrity" in names
    assert "causal_challenge_coverage" in names
    # Expectation-driven checks need a scenario reference, so they are not run.
    assert "counterevidence_coverage" not in names
    assert "unacceptable_overclaims" not in names

    # The latest evaluation is now retrievable.
    latest = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{run_id}/evaluation",
        headers=auth_headers,
    )
    assert latest.status_code == 200
    assert latest.json()["id"] == body["id"]


def test_incident_evaluation_runs_reference_free_judge_when_configured(
    client: TestClient, app, auth_headers
):
    # The reference-free judge receives the incident's own citations.
    app.state.incident_evaluation_judge = FakeIncidentJudge()
    incident_id, run_id = seed_scenario_incident(client, auth_headers)

    resp = client.post(
        f"/api/incidents/{incident_id}/analysis-runs/{run_id}/evaluation",
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()

    assert body["evaluation_kind"] == "incident"
    assert body["judge_version"] == "fake-incident-judge-0"
    scores = body["judge_scores"]["scores"]
    # The reference-free rubric, none of which needs a gold answer.
    assert set(scores) == {
        "evidence_grounding",
        "internal_consistency",
        "uncertainty_honesty",
        "explanatory_coverage",
    }
    # The ground-truth-only dimensions are deliberately absent.
    assert "timeline_accuracy" not in scores
    assert "root_cause_quality" not in scores
    assert body["judge_scores"]["overall"] > 0

    # The judge was grounded in the incident's own cited evidence, never a reference.
    judge = app.state.incident_evaluation_judge
    assert judge.calls and judge.calls[0].cited_evidence


def test_incident_evaluation_is_null_before_first_run(client: TestClient, auth_headers):
    incident_id, run_id = seed_scenario_incident(client, auth_headers)
    resp = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{run_id}/evaluation",
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.json() is None


def test_incident_evaluation_unknown_run_returns_404(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    resp = client.post(
        f"/api/incidents/{incident_id}/analysis-runs/nope/evaluation", headers=auth_headers
    )
    assert resp.status_code == 404


def test_incident_evaluation_appears_in_aggregate_list(client: TestClient, auth_headers):
    incident_id, run_id = seed_scenario_incident(client, auth_headers)
    client.post(
        f"/api/incidents/{incident_id}/analysis-runs/{run_id}/evaluation",
        headers=auth_headers,
    )
    rows = client.get("/api/evaluations", headers=auth_headers).json()
    incident_rows = [r for r in rows if r["evaluation_kind"] == "incident"]
    assert any(r["incident_id"] == incident_id for r in incident_rows)


def test_incident_evaluation_requires_auth(client: TestClient):
    resp = client.post("/api/incidents/x/analysis-runs/y/evaluation")
    assert resp.status_code == 401


def test_start_run_with_empty_artifact_ids_returns_422_string_detail(
    client: TestClient, auth_headers
):
    incident_id = create_incident(client, auth_headers)
    artifact_id = add_artifact(client, auth_headers, incident_id)

    resp = client.post(
        f"/api/incidents/{incident_id}/analysis-runs",
        json={"artifact_ids": []},
        headers=auth_headers,
    )
    assert resp.status_code == 422
    assert resp.json()["detail"] == "cannot start an analysis run without artifacts"
    assert client.get(
        f"/api/incidents/{incident_id}/analysis-runs", headers=auth_headers
    ).json() == []
    assert (
        client.get(
            f"/api/incidents/{incident_id}/artifacts/{artifact_id}", headers=auth_headers
        ).json()["included_in_analysis_run"]
        is False
    )


def test_start_run_deduplicates_artifact_ids_preserving_order(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    first_id = add_artifact(client, auth_headers, incident_id, body="first")
    second_id = add_artifact(client, auth_headers, incident_id, body="second")

    resp = client.post(
        f"/api/incidents/{incident_id}/analysis-runs",
        json={"artifact_ids": [second_id, first_id, second_id]},
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["artifact_ids"] == [second_id, first_id]


def test_oversized_log_returns_actionable_422_without_creating_run_or_locking(
    client: TestClient, auth_headers
):
    incident_id = create_incident(client, auth_headers)
    # ~216 KiB / 6,900 lines triggers deterministic preflight rejection (> 200 chunks).
    oversized_body = "\n".join(
        f"2026-05-09T14:00:00Z ERROR worker=api secret_payload_marker_{i:04d}"
        for i in range(6900)
    )
    assert 200_000 <= len(oversized_body.encode("utf-8")) <= 500_000
    oversized_resp = client.post(
        f"/api/incidents/{incident_id}/artifacts",
        json={"source_type": "logs", "source_name": "huge-api.log", "body": oversized_body},
        headers=auth_headers,
    )
    assert oversized_resp.status_code == 201, oversized_resp.text
    oversized_id = oversized_resp.json()["id"]

    small_resp = client.post(
        f"/api/incidents/{incident_id}/artifacts",
        json={"source_type": "incident_notes", "source_name": "triage.md", "body": "14:01 spike"},
        headers=auth_headers,
    )
    assert small_resp.status_code == 201, small_resp.text
    small_id = small_resp.json()["id"]

    rejected = client.post(
        f"/api/incidents/{incident_id}/analysis-runs",
        json={},
        headers=auth_headers,
    )
    assert rejected.status_code == 422, rejected.text
    detail = rejected.json()["detail"]
    assert detail["code"] == "retrieval_budget_exceeded"
    assert detail["budget"] == "max_retrieval_chunks_per_role"
    assert detail["limit"] == 200
    assert detail["actual_chunks"] > 200
    assert detail["chunking_strategy"] == "source-aware-1"
    assert [item["source_name"] for item in detail["artifacts"]] == ["huge-api.log", "triage.md"]
    assert detail["artifacts"][0]["artifact_id"] == oversized_id
    assert detail["artifacts"][0]["exceeds_limit"] is True
    assert detail["artifacts"][0]["chunk_count"] > 200
    assert detail["artifacts"][1]["artifact_id"] == small_id
    assert detail["artifacts"][1]["exceeds_limit"] is False
    assert detail["artifacts"][1]["chunk_count"] == 1
    assert "secret_payload_marker" not in detail["message"]

    # No run was created and neither artifact was locked.
    assert (
        client.get(f"/api/incidents/{incident_id}/analysis-runs", headers=auth_headers).json()
        == []
    )
    assert (
        client.get(
            f"/api/incidents/{incident_id}/artifacts/{oversized_id}", headers=auth_headers
        ).json()["included_in_analysis_run"]
        is False
    )
    assert (
        client.get(
            f"/api/incidents/{incident_id}/artifacts/{small_id}", headers=auth_headers
        ).json()["included_in_analysis_run"]
        is False
    )

    # Retrying with only the smaller artifact succeeds without recreating the incident.
    retry = client.post(
        f"/api/incidents/{incident_id}/analysis-runs",
        json={"artifact_ids": [small_id]},
        headers=auth_headers,
    )
    assert retry.status_code == 201, retry.text
    run_id = retry.json()["id"]
    polled = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{run_id}", headers=auth_headers
    ).json()
    assert polled["status"] == "succeeded"
    assert polled["artifact_ids"] == [small_id]
    assert (
        client.get(
            f"/api/incidents/{incident_id}/artifacts/{small_id}", headers=auth_headers
        ).json()["included_in_analysis_run"]
        is True
    )
    assert (
        client.get(
            f"/api/incidents/{incident_id}/artifacts/{oversized_id}", headers=auth_headers
        ).json()["included_in_analysis_run"]
        is False
    )


def test_combined_artifacts_exceeding_200_chunks_reject_and_recover_via_subset(
    client: TestClient, auth_headers
):
    incident_id = create_incident(client, auth_headers)
    # 3,750 lines each -> ~111 chunks each (<= 200 individually, > 200 combined).
    body_a = "\n".join(f"plain log A line {i}" for i in range(3750))
    body_b = "\n".join(f"plain log B line {i}" for i in range(3800))
    a_id = add_artifact(client, auth_headers, incident_id, body=body_a)
    b_id = add_artifact(client, auth_headers, incident_id, body=body_b)

    rejected = client.post(
        f"/api/incidents/{incident_id}/analysis-runs",
        json={"artifact_ids": [a_id, b_id]},
        headers=auth_headers,
    )
    assert rejected.status_code == 422
    detail = rejected.json()["detail"]
    assert detail["limit"] == 200
    assert detail["actual_chunks"] > 200
    assert all(item["exceeds_limit"] is False for item in detail["artifacts"])
    assert detail["artifacts"][0]["artifact_id"] == b_id  # sorted desc by chunk_count

    ok = client.post(
        f"/api/incidents/{incident_id}/analysis-runs",
        json={"artifact_ids": [a_id]},
        headers=auth_headers,
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["status"] in {"queued", "running", "succeeded"}


def test_api_retrieval_budget_exact_200_passes_and_201_fails(client: TestClient, auth_headers):
    incident_id = create_incident(client, auth_headers)
    ok_id = add_artifact(
        client,
        auth_headers,
        incident_id,
        body="\n".join(f"plain line {i}" for i in range(6806)),
    )
    over_id = add_artifact(
        client,
        auth_headers,
        incident_id,
        body="\n".join(f"plain line {i}" for i in range(6807)),
    )

    fail_resp = client.post(
        f"/api/incidents/{incident_id}/analysis-runs",
        json={"artifact_ids": [over_id]},
        headers=auth_headers,
    )
    assert fail_resp.status_code == 422
    assert fail_resp.json()["detail"]["actual_chunks"] == 201
    assert fail_resp.json()["detail"]["limit"] == 200

    pass_resp = client.post(
        f"/api/incidents/{incident_id}/analysis-runs",
        json={"artifact_ids": [ok_id]},
        headers=auth_headers,
    )
    assert pass_resp.status_code == 201, pass_resp.text
    run = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{pass_resp.json()['id']}",
        headers=auth_headers,
    ).json()
    assert run["status"] == "succeeded"
    assert run["completed_at"] is not None


def test_background_runtime_budget_failure_terminates_cleanly_and_preserves_auditability(
    app, client: TestClient, auth_headers, monkeypatch
):
    from postmortem.reasoning import ReasoningBudget

    scheduled: list[tuple[object, str]] = []
    app.state.run_scheduler = lambda bg, sf, run_id: scheduled.append((sf, run_id))

    incident_id = create_incident(client, auth_headers)
    # 90 lines -> 3 chunks; runtime background worker runs with a tighter budget (2)
    # simulating an environment where runtime budget fails after run creation.
    big_id = client.post(
        f"/api/incidents/{incident_id}/artifacts",
        json={
            "source_type": "logs",
            "source_name": "big-worker.log",
            "body": "\n".join(f"log entry {i}" for i in range(90)),
        },
        headers=auth_headers,
    ).json()["id"]
    small_id = client.post(
        f"/api/incidents/{incident_id}/artifacts",
        json={
            "source_type": "incident_notes",
            "source_name": "triage-notes.md",
            "body": "short note",
        },
        headers=auth_headers,
    ).json()["id"]

    queued = client.post(
        f"/api/incidents/{incident_id}/analysis-runs",
        json={"artifact_ids": [big_id, small_id]},
        headers=auth_headers,
    )
    assert queued.status_code == 201, queued.text
    failed_run_id = queued.json()["id"]

    # Force a tighter runtime budget in the background worker to exercise runtime failure
    # persistence without modifying preflight.
    from postmortem import reasoning as reasoning_mod

    monkeypatch.setattr(
        reasoning_mod,
        "DEFAULT_REASONING_BUDGET",
        ReasoningBudget(max_retrieval_chunks_per_role=2),
    )
    import postmortem.services.analysis as analysis_mod
    import postmortem.services.stages as stages_mod

    monkeypatch.setattr(
        analysis_mod,
        "DEFAULT_REASONING_BUDGET",
        ReasoningBudget(max_retrieval_chunks_per_role=2),
    )
    monkeypatch.setattr(
        stages_mod,
        "DEFAULT_REASONING_BUDGET",
        ReasoningBudget(max_retrieval_chunks_per_role=2),
    )

    session_factory, run_id = scheduled[0]
    execute_analysis_run_background(session_factory, run_id)

    failed_run = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{failed_run_id}",
        headers=auth_headers,
    ).json()
    assert failed_run["status"] == "failed"
    assert failed_run["completed_at"] is not None
    assert failed_run["failure_code"] == "budget_exhausted"
    assert failed_run["failed_substep"] == "builder:generate"
    assert "4 chunks" in failed_run["error"]
    assert "2 chunks" in failed_run["error"]
    assert "big-worker.log" in failed_run["error"]
    assert "log entry 0" not in failed_run["error"]

    # Both artifacts remain locked on the historical failed run.
    assert (
        client.get(
            f"/api/incidents/{incident_id}/artifacts/{big_id}", headers=auth_headers
        ).json()["included_in_analysis_run"]
        is True
    )

    # Now start a smaller valid subset run (1 chunk <= 2); it succeeds and historical
    # run + evidence remain intact.
    small_queued = client.post(
        f"/api/incidents/{incident_id}/analysis-runs",
        json={"artifact_ids": [small_id]},
        headers=auth_headers,
    )
    assert small_queued.status_code == 201, small_queued.text
    small_run_id = small_queued.json()["id"]
    execute_analysis_run_background(scheduled[1][0], small_run_id)

    small_run = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{small_run_id}",
        headers=auth_headers,
    ).json()
    assert small_run["status"] == "succeeded"
    assert small_run["completed_at"] is not None
    assert small_run["artifact_ids"] == [small_id]

    historical = client.get(
        f"/api/incidents/{incident_id}/analysis-runs/{failed_run_id}",
        headers=auth_headers,
    ).json()
    assert historical["status"] == "failed"
    assert historical["artifact_ids"] == [big_id, small_id]
