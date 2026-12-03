"""Check persisted model-call records, retrieval traces and sensitive-text exclusion across
reasoning roles.
"""

from __future__ import annotations

import json

from postmortem.models import EvidenceChunk, ModelCallRecord, RetrievalTrace, RunStageEvent
from postmortem.llm import FakeLLMClient
from postmortem.rca import RcaEvidenceRef
from postmortem.retrieval import (
    DeterministicChunkArtifactRetrievalStrategy,
    RetrievalResult,
    RetrievedChunk,
)
from postmortem.schemas import AnalysisRunCreate, ArtifactCreate, IncidentCreate
from postmortem.services import AnalysisService, ArtifactService, IncidentService
from postmortem.verification import ClaimSupportJudgment, ClaimSupportStatus

from tests._fakes import (
    FakeClaimSupportVerifier,
    FakeFalsifier,
    FakeIncidentFactExtractor,
)
from postmortem.falsification import FalsificationCounterclaim


BODY = "alpha line\nbeta line\ngamma line\ndelta line"


def _incident(session):
    return IncidentService(session).create(IncidentCreate(title="Provenance incident"))


def _add(session, incident_id, body=BODY, source_type="logs", source_name="api.log"):
    return ArtifactService(session).create(
        incident_id,
        ArtifactCreate(source_type=source_type, source_name=source_name, body=body),
    )


def _two_hypotheses(artifact_id: str) -> str:
    return json.dumps(
        {
            "hypotheses": [
                {
                    "title": "Alpha",
                    "summary": "Cause alpha.",
                    "supporting_evidence": [
                        {"artifact_id": artifact_id, "line_start": 1, "line_end": 2}
                    ],
                },
                {
                    "title": "Beta",
                    "summary": "Cause beta.",
                    "supporting_evidence": [
                        {"artifact_id": artifact_id, "line_start": 3, "line_end": 4}
                    ],
                },
            ]
        }
    )


def _run(
    session,
    incident_id,
    builder_json,
    *,
    falsifier,
    support_verifier=None,
    retrieval_strategy=None,
    usage=None,
):
    return AnalysisService(
        session,
        llm_client=FakeLLMClient([builder_json], label="fake-model", usage=usage),
        claim_support_verifier=support_verifier or FakeClaimSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=falsifier,
        retrieval_strategy=retrieval_strategy,
    ).start_run(incident_id, AnalysisRunCreate())


def _records(session, run_id, role=None):
    stmt = session.query(ModelCallRecord).filter(ModelCallRecord.run_id == run_id)
    if role is not None:
        stmt = stmt.filter(ModelCallRecord.role == role)
    return list(stmt.order_by(ModelCallRecord.sequence))


def _traces(session, run_id, role=None):
    stmt = session.query(RetrievalTrace).filter(RetrievalTrace.run_id == run_id)
    if role is not None:
        stmt = stmt.filter(RetrievalTrace.role == role)
    return list(stmt.order_by(RetrievalTrace.sequence))


def test_model_call_records_persisted_for_every_reasoning_role(fresh_session):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    run = _run(
        fresh_session,
        incident.id,
        _two_hypotheses(artifact.id),
        falsifier=FakeFalsifier(),
        usage={"total_tokens": 11},
    )
    fresh_session.commit()
    assert run.status == "succeeded"

    roles = {r.role for r in _records(fresh_session, run.id)}
    # The four causal roles named in the AC, plus the stage-2 extractor.
    assert {"incident_facts", "builder", "falsifier", "support_verifier", "ranker"} <= roles

    # The model-call record links usage and content hashes to the retrieval trace.
    (builder,) = _records(fresh_session, run.id, "builder")
    assert builder.model_identity == "fake-model"
    assert builder.prompt_version == "rca-5"
    assert builder.schema_version == "rca-output-1"
    assert builder.input_hash and builder.output_hash
    assert builder.usage == {"total_tokens": 11}
    assert "hypotheses" in builder.structured_output
    assert builder.retrieval_trace_id is not None

    # The fake falsifier produces one record per challenge with no provider usage.
    falsifier = _records(fresh_session, run.id, "falsifier")
    assert len(falsifier) == 2
    assert all(r.model_identity == "fake-falsifier-0" for r in falsifier)
    assert all(r.usage is None and r.input_hash is None for r in falsifier)
    assert all(r.retrieval_trace_id is not None for r in falsifier)

    # Each support verdict links to the evidence the verifier received.
    support = _records(fresh_session, run.id, "support_verifier")
    assert len(support) == 2
    assert all(r.retrieval_trace_id is not None for r in support)
    assert all(r.structured_output == {"status": "supported"} for r in support)

    # The deterministic ranker consumes ordered candidate IDs directly and performs no retrieval.
    (ranker,) = _records(fresh_session, run.id, "ranker")
    assert ranker.model_identity == "deterministic-advisory-ranker-1"
    assert ranker.usage is None
    assert ranker.retrieval_trace_id is None
    assert "rankings" in ranker.structured_output


def test_support_record_only_when_verifier_consulted(fresh_session):
    """Without a verified citation, the pipeline marks the claim unsupported without invoking
    the model.
    """
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    # Alpha cites a valid line; Beta cites a line that does not exist, so its
    # citation never verifies and support short-circuits with no model call.
    builder = json.dumps(
        {
            "hypotheses": [
                {
                    "title": "Alpha",
                    "summary": "Cause alpha.",
                    "supporting_evidence": [
                        {"artifact_id": artifact.id, "line_start": 1, "line_end": 1}
                    ],
                },
                {
                    "title": "Beta",
                    "summary": "Cause beta.",
                    "supporting_evidence": [
                        {"artifact_id": artifact.id, "line_start": 999, "line_end": 999}
                    ],
                },
            ]
        }
    )
    run = _run(fresh_session, incident.id, builder, falsifier=FakeFalsifier())
    fresh_session.commit()
    assert run.status == "succeeded"
    # Only Alpha's support was consulted; Beta short-circuited.
    assert len(_records(fresh_session, run.id, "support_verifier")) == 1


def test_retrieval_traces_record_ordered_uncited_chunks(fresh_session):
    """The falsifier receives all chunks but cites none when it returns no counterclaims."""
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    run = _run(
        fresh_session,
        incident.id,
        _two_hypotheses(artifact.id),
        falsifier=FakeFalsifier(),  # default: no counterclaims, cites nothing
    )
    fresh_session.commit()
    assert run.status == "succeeded"

    run_chunk_ids = {
        c.id
        for c in fresh_session.query(EvidenceChunk).filter(EvidenceChunk.run_id == run.id)
    }
    assert run_chunk_ids  # stage 1 produced chunks

    falsifier_traces = _traces(fresh_session, run.id, "falsifier")
    assert len(falsifier_traces) == 2
    for trace in falsifier_traces:
        # Falsification Retrieval spans all run chunks, ordered by sequence.
        traced_ids = [c["chunk_id"] for c in trace.chunk_refs]
        assert set(traced_ids) == run_chunk_ids
        seqs = [c["sequence"] for c in trace.chunk_refs]
        assert seqs == sorted(seqs)
        # The falsifier cited nothing, so every retrieved chunk is uncited.
        assert all(c["cited"] is False for c in trace.chunk_refs)


def test_builder_trace_marks_cited_chunks(fresh_session):
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    run = _run(
        fresh_session,
        incident.id,
        _two_hypotheses(artifact.id),
        falsifier=FakeFalsifier(),
    )
    fresh_session.commit()
    assert run.status == "succeeded"

    (builder_trace,) = _traces(fresh_session, run.id, "builder")
    assert builder_trace.strategy_version == DeterministicChunkArtifactRetrievalStrategy.version
    assert builder_trace.chunk_refs
    # The builder cited lines spanning the whole 4-line artifact, so its single
    # chunk is marked cited.
    assert any(c["cited"] for c in builder_trace.chunk_refs)


def test_provenance_does_not_duplicate_sensitive_evidence(fresh_session):
    """Repeat a marker from the artifact in model output to detect sensitive text leaking into
    provenance.
    """
    marker = "ZZSENSITIVEMARKERZZ"
    incident = _incident(fresh_session)
    body = f"alpha {marker} line\nbeta line\ngamma line\ndelta line"
    artifact = _add(fresh_session, incident.id, body=body)
    fresh_session.commit()

    # The model quotes the marker into the hypothesis summary (free text)...
    builder = json.dumps(
        {
            "hypotheses": [
                {
                    "title": "Alpha",
                    "summary": f"Cause alpha, quoting {marker} from the log.",
                    "supporting_evidence": [
                        {"artifact_id": artifact.id, "line_start": 1, "line_end": 1}
                    ],
                }
            ]
        }
    )
    run = _run(
        fresh_session,
        incident.id,
        builder,
        # ...and into a counterclaim statement, and the support rationale.
        falsifier=FakeFalsifier(
            counterclaims=[
                FalsificationCounterclaim(
                    statement=f"Weakness quoting {marker} verbatim.",
                    evidence=[RcaEvidenceRef(artifact_id=artifact.id, line_start=1, line_end=1)],
                )
            ]
        ),
        support_verifier=FakeClaimSupportVerifier(
            status=ClaimSupportStatus.SUPPORTED,
            rationale=f"Supported because the log says {marker}.",
        ),
    )
    fresh_session.commit()
    assert run.status == "succeeded"

    from postmortem.models import EvidenceRef, Hypothesis

    # The marker legitimately lives in the product tables and the cited snippet...
    assert any(
        marker in h.summary
        for h in fresh_session.query(Hypothesis).filter(Hypothesis.run_id == run.id)
    )
    assert any(
        marker in ref.snippet for ref in fresh_session.query(EvidenceRef).all()
    )

    # ...but never in any provenance row (records or traces).
    blob = json.dumps(
        [
            {
                "model_identity": r.model_identity,
                "structured_output": r.structured_output,
                "input_hash": r.input_hash,
                "output_hash": r.output_hash,
                "usage": r.usage,
            }
            for r in _records(fresh_session, run.id)
        ]
        + [
            {"query": t.query, "chunk_refs": t.chunk_refs, "strategy": t.strategy_version}
            for t in _traces(fresh_session, run.id)
        ]
    )
    assert marker not in blob


class _SubsetRetrieval:
    """Hide the last chunk from the builder while leaving it available to the falsifier."""

    version = "subset-retrieval-test-0"

    def select_for_rca(self, *, session, run, artifacts, timeline_events):
        full = DeterministicChunkArtifactRetrievalStrategy().select_for_rca(
            session=session, run=run, artifacts=artifacts, timeline_events=timeline_events
        )
        return RetrievalResult(
            artifacts=full.artifacts, chunks=full.chunks[:-1], query=full.query
        )


def test_retrieval_omission_distinguishable_from_model_omission(fresh_session):
    incident = _incident(fresh_session)
    # A long log so chunking yields multiple windows (logs window = 40 lines).
    body = "\n".join(f"2026-05-09T14:{n % 60:02d}:00Z log line {n}" for n in range(1, 91))
    artifact = _add(fresh_session, incident.id, body=body)
    fresh_session.commit()

    # The builder cites only line 1 (in the first chunk); later chunks are uncited.
    builder = json.dumps(
        {
            "hypotheses": [
                {
                    "title": "Solo",
                    "summary": "Single cause.",
                    "supporting_evidence": [
                        {"artifact_id": artifact.id, "line_start": 1, "line_end": 1}
                    ],
                }
            ]
        }
    )
    run = _run(
        fresh_session,
        incident.id,
        builder,
        falsifier=FakeFalsifier(),
        retrieval_strategy=_SubsetRetrieval(),
    )
    fresh_session.commit()
    assert run.status == "succeeded"

    run_chunk_ids = {
        c.id
        for c in fresh_session.query(EvidenceChunk).filter(EvidenceChunk.run_id == run.id)
    }
    assert len(run_chunk_ids) >= 2  # the body chunked into multiple windows

    (builder_trace,) = _traces(fresh_session, run.id, "builder")
    builder_ids = {c["chunk_id"] for c in builder_trace.chunk_refs}
    # Retrieval omission: at least one run chunk was never handed to the builder.
    omitted_from_retrieval = run_chunk_ids - builder_ids
    assert omitted_from_retrieval

    # The traces distinguish evidence the builder never saw from evidence the falsifier saw and
    # left uncited.
    falsifier_trace = _traces(fresh_session, run.id, "falsifier")[0]
    falsifier_by_id = {c["chunk_id"]: c for c in falsifier_trace.chunk_refs}
    for chunk_id in omitted_from_retrieval:
        assert chunk_id in falsifier_by_id  # retrieved by the falsifier
        assert falsifier_by_id[chunk_id]["cited"] is False  # but ignored by the model


def test_provenance_cleared_and_regenerated_on_stage_retry(fresh_session):
    """A stage-3 retry clears its own provenance so records never duplicate."""
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    class _FailFirstSupportVerifier(FakeClaimSupportVerifier):
        def __init__(self) -> None:
            super().__init__()
            self._failed_once = False

        def verify(self, claim):
            if not self._failed_once:
                self._failed_once = True
                raise RuntimeError("transient verifier failure")
            return super().verify(claim)

    good = _two_hypotheses(artifact.id)
    run = AnalysisService(
        fresh_session,
        # Stage 3 attempt 1 produces builder/falsifier provenance, then fails in
        # support verification; attempt 2 clears Stage 3 provenance and succeeds.
        llm_client=FakeLLMClient([good, good], label="fake-model"),
        claim_support_verifier=_FailFirstSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "succeeded"
    assert len(_records(fresh_session, run.id, "builder")) == 1
    assert len(_traces(fresh_session, run.id, "builder")) == 1


def test_partial_retrieval_aligns_builder_prompt_with_trace_and_budget(fresh_session):
    """A custom RetrievalStrategy selecting partial line ranges must render only those
    lines in the builder prompt, exclude unretrieved artifacts/lines, and match the
    recorded RetrievalTrace and budget count.
    """
    incident = _incident(fresh_session)
    main_body = "\n".join(f"evt-{n:03d}" for n in range(1, 101))
    main_art = _add(fresh_session, incident.id, body=main_body, source_name="main.log")
    unselected_art = _add(
        fresh_session,
        incident.id,
        body="unselected-secret-line",
        source_name="unselected.log",
    )
    fresh_session.commit()

    class DisjointPartialRetrieval:
        version = "disjoint-partial-1"

        def select_for_rca(self, *, session, run, artifacts, timeline_events):
            return RetrievalResult(
                # Intentionally offer both artifacts here even though only main_art has chunks,
                # plus an unoffered chunk ID to verify effective_chunks filtering.
                artifacts=(main_art, unselected_art),
                chunks=(
                    RetrievedChunk("c-head", main_art.id, 1, 1, 10),
                    RetrievedChunk("c-mid", main_art.id, 2, 60, 74),
                    RetrievedChunk("c-unoffered", "not-in-retrieval-artifacts", 3, 1, 5),
                ),
                query="disjoint 1..10 and 60..74",
            )

    builder_payload = json.dumps(
        {
            "hypotheses": [
                {
                    "title": "Partial evidence cause",
                    "summary": "Observed in lines 60..62.",
                    "supporting_evidence": [
                        {"artifact_id": main_art.id, "line_start": 60, "line_end": 62},
                        # Citing an unselected artifact excluded from the prompt must be flagged.
                        {"artifact_id": unselected_art.id, "line_start": 1, "line_end": 1},
                    ],
                }
            ]
        }
    )
    fake = FakeLLMClient([builder_payload], label="spy-model")
    run = AnalysisService(
        fresh_session,
        llm_client=fake,
        claim_support_verifier=FakeClaimSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
        retrieval_strategy=DisjointPartialRetrieval(),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "succeeded"
    assert len(fake.calls) == 1
    _, builder_user_prompt = fake.calls[0]

    # Included lines appear with their exact original 1-based line numbers.
    evidence_block = builder_user_prompt.split("TIMELINE CANDIDATES:")[0]
    assert f"### Artifact {main_art.id} — main.log (logs)" in evidence_block
    assert "1: evt-001" in evidence_block
    assert "10: evt-010" in evidence_block
    assert "\n...\n" in evidence_block
    assert "60: evt-060" in evidence_block
    assert "74: evt-074" in evidence_block

    # Excluded lines and unselected artifact text must not leak into the builder prompt.
    assert "evt-011" not in evidence_block
    assert "evt-059" not in evidence_block
    assert "evt-075" not in evidence_block
    assert "evt-090" not in evidence_block
    assert "unselected.log" not in builder_user_prompt
    assert "unselected-secret-line" not in builder_user_prompt

    # RetrievalTrace and budget count record the exact same effective_chunks.
    (builder_trace,) = _traces(fresh_session, run.id, "builder")
    assert [(c["chunk_id"], c["line_start"], c["line_end"], c["cited"]) for c in builder_trace.chunk_refs] == [
        ("c-head", 1, 10, False),
        ("c-mid", 60, 74, True),
    ]

    rca_event = (
        fresh_session.query(RunStageEvent)
        .filter(
            RunStageEvent.run_id == run.id,
            RunStageEvent.stage == "analyzing_causal_hypotheses",
        )
        .order_by(RunStageEvent.sequence.desc())
        .first()
    )
    assert rca_event.usage["reasoning_budget"]["roles"]["builder"]["retrieval_chunks"] == 2
    assert "invalid_citation" in rca_event.warning_codes


def test_default_full_retrieval_and_legacy_empty_chunks_render_full_artifact(fresh_session):
    incident = _incident(fresh_session)
    body = "\n".join(f"2026-05-09T14:00:{n % 60:02d}Z full-{n:03d}" for n in range(1, 101))
    artifact = _add(fresh_session, incident.id, body=body, source_name="full.log")
    fresh_session.commit()

    payload = json.dumps(
        {
            "hypotheses": [
                {
                    "title": "Full evidence",
                    "summary": "Spans the whole log.",
                    "supporting_evidence": [
                        {"artifact_id": artifact.id, "line_start": 1, "line_end": 2}
                    ],
                }
            ]
        }
    )

    # 1) Default full-artifact retrieval merges overlapping windows into lines 1..100.
    fake_default = FakeLLMClient([payload], label="spy-model")
    default_run = AnalysisService(
        fresh_session,
        llm_client=fake_default,
        claim_support_verifier=FakeClaimSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert default_run.status == "succeeded"
    _, default_prompt = fake_default.calls[0]
    assert "1: 2026-05-09T14:00:01Z full-001" in default_prompt
    assert "100: 2026-05-09T14:00:40Z full-100" in default_prompt
    assert "\n...\n" not in default_prompt
    (default_trace,) = _traces(fresh_session, default_run.id, "builder")
    assert len(default_trace.chunk_refs) >= 2
    assert default_trace.chunk_refs[0]["line_start"] == 1
    assert default_trace.chunk_refs[-1]["line_end"] == 100

    # 2) Legacy empty-chunks fallback renders full artifact body when chunks == ().
    class LegacyEmptyChunksStrategy:
        version = "legacy-empty-chunks-1"

        def select_for_rca(self, *, session, run, artifacts, timeline_events):
            return RetrievalResult(artifacts=tuple(artifacts), chunks=(), query="legacy")

    fake_legacy = FakeLLMClient([payload], label="spy-model")
    legacy_run = AnalysisService(
        fresh_session,
        llm_client=fake_legacy,
        claim_support_verifier=FakeClaimSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
        retrieval_strategy=LegacyEmptyChunksStrategy(),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert legacy_run.status == "succeeded"
    _, legacy_prompt = fake_legacy.calls[0]
    assert "1: 2026-05-09T14:00:01Z full-001" in legacy_prompt
    assert "100: 2026-05-09T14:00:40Z full-100" in legacy_prompt
    (legacy_trace,) = _traces(fresh_session, legacy_run.id, "builder")
    assert legacy_trace.chunk_refs == []


def test_repaired_builder_persists_failed_and_succeeded_records(fresh_session):
    """A repaired builder call persists both the failed attempt and the valid repair."""
    incident = _incident(fresh_session)
    artifact = _add(fresh_session, incident.id)
    fresh_session.commit()

    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    run = AnalysisService(
        fresh_session,
        llm_client=FakeLLMClient(
            ["{ not valid json", _two_hypotheses(artifact.id)],
            label="fake-model",
            usage=usage,
        ),
        claim_support_verifier=FakeClaimSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "succeeded"
    builder_records = _records(fresh_session, run.id, "builder")
    assert len(builder_records) == 2
    (builder_trace,) = _traces(fresh_session, run.id, "builder")

    failed, succeeded = builder_records
    assert failed.sequence < succeeded.sequence
    assert failed.outcome == "failed"
    assert failed.usage == usage
    assert failed.structured_output is None
    assert failed.input_hash and failed.output_hash
    assert failed.retrieval_trace_id == builder_trace.id

    assert succeeded.outcome == "succeeded"
    assert succeeded.usage == usage
    assert succeeded.structured_output is not None
    assert "hypotheses" in succeeded.structured_output
    assert succeeded.input_hash and succeeded.output_hash
    assert succeeded.retrieval_trace_id == builder_trace.id

    rca_event = (
        fresh_session.query(RunStageEvent)
        .filter(
            RunStageEvent.run_id == run.id,
            RunStageEvent.stage == "analyzing_causal_hypotheses",
        )
        .one()
    )
    assert rca_event.usage["prompt_tokens"] == 20
    assert rca_event.usage["completion_tokens"] == 10
    assert rca_event.usage["total_tokens"] == 30
    assert rca_event.usage["reasoning_budget"]["roles"]["builder"]["calls"] == 1
    assert rca_event.usage["reasoning_budget"]["roles"]["builder"]["repair_calls"] == 1
    assert rca_event.usage["reasoning_budget"]["roles"]["builder"]["input_tokens"] == 20
    assert rca_event.usage["reasoning_budget"]["roles"]["builder"]["output_tokens"] == 10


def test_repair_exhausted_persists_failed_builder_records(fresh_session):
    """Exhausting targeted repair still persists every attempted provider call."""
    from postmortem.services.evaluation import EvaluationRunner

    incident = _incident(fresh_session)
    _add(fresh_session, incident.id)
    fresh_session.commit()

    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    run = AnalysisService(
        fresh_session,
        llm_client=FakeLLMClient(
            ["{ bad first attempt", "{ bad second attempt"],
            label="fake-model",
            usage=usage,
        ),
        claim_support_verifier=FakeClaimSupportVerifier(),
        incident_fact_extractor=FakeIncidentFactExtractor(),
        falsifier=FakeFalsifier(),
    ).start_run(incident.id, AnalysisRunCreate())
    fresh_session.commit()

    assert run.status == "failed"
    assert run.failure_code == "repair_exhausted"

    builder_records = _records(fresh_session, run.id, "builder")
    assert len(builder_records) == 2
    assert all(r.outcome == "failed" for r in builder_records)
    assert all(r.usage == usage for r in builder_records)
    assert all(r.structured_output is None for r in builder_records)
    assert all(r.input_hash and r.output_hash for r in builder_records)

    model_calls, total_tokens, _ = EvaluationRunner._cost_metrics(fresh_session, run)
    assert model_calls == 3  # 1 deterministic incident_facts + 2 failed builder attempts
    assert total_tokens == 30
