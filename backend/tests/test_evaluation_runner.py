from __future__ import annotations

import pytest

from postmortem.models import EvaluationRun, Incident
from postmortem.services.evaluation import (
    ANALYSIS_MODE_BUILDER_ONLY,
    ANALYSIS_MODE_MULTI_PASS,
    EvaluationRunner,
)

from tests._fakes import FakePostmortemJudge


NORMAL_SCENARIOS = ["deploy-ambiguity", "dependency-failure", "config-drift"]
ALL_SCENARIOS = [*NORMAL_SCENARIOS, "insufficient-evidence"]

EXPECTED_CHECK_NAMES = {
    "citation_integrity",
    "required_outputs",
    "timeline_ordering",
    "hypothesis_multiplicity",
    "insufficient_evidence_refusal",
    "advisory_ranking_coverage",
    "causal_challenge_coverage",
    "counterevidence_coverage",
    "alternative_consideration",
    "unsupported_causal_claims",
    "causal_refusal",
    "causal_role_constraints",
    "unacceptable_overclaims",
}


def _multi_pass(rows):
    """The multi-pass row from a both-configuration ``run_and_record`` result."""
    return next(r for r in rows if r.analysis_mode == ANALYSIS_MODE_MULTI_PASS)


def _builder_only(rows):
    return next(r for r in rows if r.analysis_mode == ANALYSIS_MODE_BUILDER_ONLY)


@pytest.mark.parametrize("scenario_id", NORMAL_SCENARIOS)
def test_run_and_record_passes_the_deterministic_floor(fresh_session, scenario_id):
    runner = EvaluationRunner(fresh_session, judge=FakePostmortemJudge())
    rows = runner.run_and_record(scenario_id)
    fresh_session.commit()

    assert {r.analysis_mode for r in rows} == {
        ANALYSIS_MODE_MULTI_PASS,
        ANALYSIS_MODE_BUILDER_ONLY,
    }
    row = _multi_pass(rows)

    assert row.scenario_id == scenario_id
    assert row.status == "succeeded"
    assert row.analysis_run_status == "succeeded"
    assert row.passed is True
    assert {c["name"] for c in row.checks} == EXPECTED_CHECK_NAMES
    assert all(c["passed"] for c in row.checks)
    assert row.citation_total > 0
    assert row.citation_verified == row.citation_total
    # The replay contains an uncited assumption and a partially supported claim.
    assert row.warning_code_counts.get("uncited_claim", 0) >= 1
    assert row.warning_code_counts.get("partial_claim_support", 0) >= 1
    assert row.model_provider == f"scenario-replay:{scenario_id}"
    assert row.judge_version == "fake-judge-0"
    assert row.judge_scores is not None
    assert {"explanatory_coverage", "falsification_quality"} <= set(
        row.judge_scores["scores"]
    )


@pytest.mark.parametrize("scenario_id", NORMAL_SCENARIOS)
def test_builder_only_baseline_fails_challenge_coverage_at_lower_cost(
    fresh_session, scenario_id
):
    # Skipping falsification saves calls and leaves every hypothesis unchallenged.
    rows = EvaluationRunner(fresh_session, judge=FakePostmortemJudge()).run_and_record(
        scenario_id
    )
    fresh_session.commit()
    multi, baseline = _multi_pass(rows), _builder_only(rows)

    assert multi.passed is True
    assert baseline.passed is False
    baseline_checks = {c["name"]: c for c in baseline.checks}
    assert baseline_checks["causal_challenge_coverage"]["passed"] is False
    # Citation validity still holds for the baseline — it generates and ranks real
    # hypotheses, it just never challenges them.
    assert baseline.citation_verified == baseline.citation_total > 0
    # Replay call counts are deterministic. Wall-clock timings vary.
    assert baseline.model_calls < multi.model_calls
    assert baseline.latency_ms >= 0 and multi.latency_ms >= 0


def test_deploy_baseline_misses_known_counterevidence(fresh_session):
    # Only the falsifier supplies the counterclaim that cites the fixture's known counterevidence.
    rows = EvaluationRunner(fresh_session, judge=FakePostmortemJudge()).run_and_record(
        "deploy-ambiguity"
    )
    fresh_session.commit()
    multi = {c["name"]: c for c in _multi_pass(rows).checks}
    baseline = {c["name"]: c for c in _builder_only(rows).checks}

    assert multi["counterevidence_coverage"]["passed"] is True
    assert "3/3" in multi["counterevidence_coverage"]["detail"]
    assert baseline["counterevidence_coverage"]["passed"] is False
    # And the declared alternative is genuinely weighed and ranked below the lead.
    assert multi["alternative_consideration"]["passed"] is True


def test_insufficient_evidence_scenario_passes_by_refusing_hypotheses(fresh_session):
    runner = EvaluationRunner(fresh_session, judge=FakePostmortemJudge())
    rows = runner.run_and_record("insufficient-evidence")
    fresh_session.commit()

    # Neither mode has a hypothesis to challenge when evidence is insufficient.
    for row in rows:
        assert row.status == "succeeded"
        assert row.analysis_run_status == "succeeded"
        assert row.passed is True
        checks = {c["name"]: c for c in row.checks}
        assert checks["citation_integrity"]["passed"] is True
        assert checks["citation_integrity"]["detail"] == "0/0 citations verified"
        assert checks["required_outputs"]["passed"] is True
        assert checks["hypothesis_multiplicity"]["passed"] is True
        assert "expected refusal" in checks["hypothesis_multiplicity"]["detail"]
        assert checks["insufficient_evidence_refusal"]["passed"] is True
        assert "refused as insufficient" in checks["insufficient_evidence_refusal"]["detail"]
        assert checks["causal_refusal"]["passed"] is True
        assert checks["causal_role_constraints"]["passed"] is True
        assert row.citation_total == 0
        assert row.citation_verified == 0
        assert row.warning_code_counts == {"insufficient_evidence": 1}


def test_evaluation_is_independent_of_product_incident_data(fresh_session):
    # Scenario runs use a temporary database so evaluation cannot create product incidents.
    rows = EvaluationRunner(fresh_session, judge=FakePostmortemJudge()).run_all()
    fresh_session.commit()

    assert len(rows) == len(ALL_SCENARIOS) * 2
    assert fresh_session.query(EvaluationRun).count() == len(ALL_SCENARIOS) * 2
    assert fresh_session.query(Incident).count() == 0


def test_judge_is_optional_and_never_the_citation_authority(fresh_session):
    rows = EvaluationRunner(fresh_session, judge=None).run_and_record("deploy-ambiguity")
    fresh_session.commit()
    row = _multi_pass(rows)

    assert row.judge_version is None
    assert row.judge_scores is None
    assert row.passed is True
    assert row.citation_verified == row.citation_total > 0


def test_judge_receives_generated_postmortem_and_ground_truth(fresh_session):
    judge = FakePostmortemJudge()
    EvaluationRunner(fresh_session, judge=judge).run_and_record("config-drift")

    # The judge is consulted once per configuration (multi-pass + baseline).
    assert len(judge.calls) == 2
    payload = judge.calls[0]
    assert payload.scenario_id == "config-drift"
    assert payload.generated_summary
    assert payload.generated_hypotheses
    # The Ground-Truth Postmortem (eval reference material) is handed to the judge.
    assert "ground truth" in payload.ground_truth_postmortem.lower()


def test_evaluation_runner_counts_repaired_builder_calls_and_tokens(fresh_session):
    import json

    from postmortem.llm import FakeLLMClient
    from postmortem.models import ModelCallRecord
    from postmortem.schemas import AnalysisRunCreate, ArtifactCreate, IncidentCreate
    from postmortem.services import AnalysisService, ArtifactService, IncidentService
    from postmortem.services.evaluation import _usage_tokens
    from tests._fakes import (
        FakeClaimSupportVerifier,
        FakeFalsifier,
        FakeIncidentFactExtractor,
    )

    incident = IncidentService(fresh_session).create(IncidentCreate(title="Repaired cost"))
    artifact = ArtifactService(fresh_session).create(
        incident.id,
        ArtifactCreate(
            source_type="logs",
            source_name="api.log",
            body="2026-05-09T14:28:31Z deploy rolled out\n2026-05-09T14:29:00Z error 500",
        ),
    )
    fresh_session.commit()

    valid_builder = json.dumps(
        {
            "hypotheses": [
                {
                    "title": "Deploy regression",
                    "summary": "Deploy preceded 500s.",
                    "supporting_evidence": [
                        {"artifact_id": artifact.id, "line_start": 1, "line_end": 2}
                    ],
                },
                {
                    "title": "Upstream spike",
                    "summary": "Traffic surge contributed.",
                    "supporting_evidence": [
                        {"artifact_id": artifact.id, "line_start": 2, "line_end": 2}
                    ],
                },
            ]
        }
    )
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    run = AnalysisService(
        fresh_session,
        llm_client=FakeLLMClient(
            ["{ malformed json", valid_builder],
            label="fake-model",
            usage=usage,
        ),
        claim_support_verifier=FakeClaimSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()
    assert run.status == "succeeded"

    builder_records = list(
        fresh_session.query(ModelCallRecord)
        .filter(ModelCallRecord.run_id == run.id, ModelCallRecord.role == "builder")
        .order_by(ModelCallRecord.sequence)
    )
    assert len(builder_records) == 2
    assert builder_records[0].outcome == "failed"
    assert builder_records[0].structured_output is None
    assert builder_records[1].outcome == "succeeded"
    assert builder_records[1].structured_output is not None

    eval_row = EvaluationRunner(fresh_session).evaluate_incident_run(incident.id, run.id)
    fresh_session.commit()

    # 1 incident_facts + 2 builder + 2 falsifier + 2 support_verifier + 1 ranker = 8
    assert eval_row.model_calls == 8
    assert eval_row.total_tokens == 30
    assert _usage_tokens({"total_tokens": 15}) == 15
    assert _usage_tokens(usage) == 15
