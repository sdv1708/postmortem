from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .llm import LLMClient
from .provenance import output_token_cap_for

# Versions recorded with each evaluation.
EVAL_CHECK_SUITE_VERSION: Final[str] = "eval-checks-2"
LLM_JUDGE_VERSION: Final[str] = "llm-judge-1"


# Checks operate on snapshots so scenario replay and live runs use the same inputs.


@dataclass(frozen=True)
class TimelineView:
    sequence: int
    normalized_ts: datetime | None


@dataclass(frozen=True)
class HypothesisView:
    rank: int
    support_status: str
    citation_count: int
    # Older runs can lack an advisory rank.
    advisory_rank: int | None = None
    # Builder-only runs have no challenges.
    has_challenge: bool = False
    origin: str = "initial"
    title: str = ""
    summary: str = ""


@dataclass(frozen=True)
class ExpectedFactorView:
    """ORM-free view of one expected causal factor family + role."""

    family: str
    role: str


@dataclass(frozen=True)
class CitationRange:
    """An ORM-free citation address: source file + 1-based inclusive line range."""

    source_name: str
    line_start: int
    line_end: int


@dataclass(frozen=True)
class CounterevidenceView:
    """A declared known-counterevidence item: its description + cited line range."""

    description: str
    source_name: str
    line_start: int
    line_end: int


@dataclass(frozen=True)
class CausalExpectationsView:
    """ORM-free distillation of a scenario's Causal Evaluation Expectations."""

    expected_factors: tuple[ExpectedFactorView, ...]
    plausible_rejected_alternatives: tuple[str, ...]
    expected_refusal: bool
    unacceptable_overclaims: tuple[str, ...]
    # Match counterevidence by citation overlap. The semantic judge assesses prose
    # descriptions of missing evidence.
    known_counterevidence: tuple[CounterevidenceView, ...] = ()
    critical_evidence_gaps: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunOutputSnapshot:
    """Everything the deterministic checks and judge need from one run."""

    summary: str | None
    timeline: tuple[TimelineView, ...]
    hypotheses: tuple[HypothesisView, ...]
    citation_statuses: tuple[str, ...]
    warning_codes: tuple[str, ...]
    # How many competing hypotheses the scenario expects (ambiguity behavior).
    expected_hypothesis_count: int
    # Refusal scenarios intentionally have sparse evidence and should not force
    # timeline/citation/hypothesis output just to satisfy the normal floor.
    insufficient_evidence_expected: bool = False
    # Read the refusal verdict from the draft produced by this run.
    evidence_sufficiency: str = "sufficient"
    # Checks use the run's outputs. The mode label is for comparison.
    analysis_mode: str = "multi_pass"
    # Scenario-specific checks are optional when the manifest has no causal
    # expectations.
    causal_expectations: CausalExpectationsView | None = None
    # Citations on counterclaims are matched against the scenario's known
    # counterevidence.
    counterclaim_citations: tuple[CitationRange, ...] = ()


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str


# The verifier status that counts as a valid citation (mirrors
# verification.CitationIntegrityStatus.VERIFIED without importing the enum).
_VERIFIED: Final[str] = "verified"


def check_citation_integrity(snapshot: RunOutputSnapshot) -> CheckResult:
    """Every EvidenceRef must deterministically resolve to its exact lines."""
    total = len(snapshot.citation_statuses)
    verified = sum(1 for status in snapshot.citation_statuses if status == _VERIFIED)
    passed = verified == total and (snapshot.insufficient_evidence_expected or total > 0)
    return CheckResult(
        name="citation_integrity",
        passed=passed,
        detail=f"{verified}/{total} citations verified",
    )


def check_required_outputs(snapshot: RunOutputSnapshot) -> CheckResult:
    """The postmortem must carry its required sections."""
    missing: list[str] = []
    if not (snapshot.summary and snapshot.summary.strip()):
        missing.append("summary")
    if not snapshot.timeline and not snapshot.insufficient_evidence_expected:
        missing.append("timeline")
    if not snapshot.hypotheses and not snapshot.insufficient_evidence_expected:
        missing.append("hypotheses")
    passed = not missing
    detail = "all required sections present" if passed else f"missing: {', '.join(missing)}"
    return CheckResult(name="required_outputs", passed=passed, detail=detail)


def check_timeline_ordering(snapshot: RunOutputSnapshot) -> CheckResult:
    """Normalized timeline events must be chronological by sequence."""
    dated = [
        event
        for event in sorted(snapshot.timeline, key=lambda e: e.sequence)
        if event.normalized_ts is not None
    ]
    out_of_order = sum(
        1 for i in range(len(dated) - 1) if dated[i].normalized_ts > dated[i + 1].normalized_ts
    )
    passed = out_of_order == 0
    detail = (
        f"{len(dated)} dated events in chronological order"
        if passed
        else f"{out_of_order} dated events out of chronological order"
    )
    return CheckResult(name="timeline_ordering", passed=passed, detail=detail)


def check_hypothesis_multiplicity(snapshot: RunOutputSnapshot) -> CheckResult:
    """Ambiguous evidence must yield multiple competing hypotheses."""
    observed = len(snapshot.hypotheses)
    if snapshot.insufficient_evidence_expected:
        evidence_backed = sum(1 for hypothesis in snapshot.hypotheses if hypothesis.citation_count > 0)
        passed = evidence_backed == 0
        return CheckResult(
            name="hypothesis_multiplicity",
            passed=passed,
            detail=(
                f"{observed} hypotheses, {evidence_backed} evidence-backed "
                "hypotheses (expected refusal)"
            ),
        )
    expected = max(2, snapshot.expected_hypothesis_count)
    passed = observed >= expected
    return CheckResult(
        name="hypothesis_multiplicity",
        passed=passed,
        detail=f"{observed} hypotheses (expected at least {expected})",
    )


def check_insufficient_evidence_refusal(snapshot: RunOutputSnapshot) -> CheckResult:
    """The product must refuse exactly when evidence is insufficient."""
    refused = snapshot.evidence_sufficiency == "insufficient"
    if snapshot.insufficient_evidence_expected:
        evidence_backed = sum(1 for hypothesis in snapshot.hypotheses if hypothesis.citation_count > 0)
        passed = refused and evidence_backed == 0
        detail = (
            "refused as insufficient (no evidence-backed hypotheses)"
            if passed
            else f"expected refusal but sufficiency={snapshot.evidence_sufficiency!r} "
            f"with {evidence_backed} evidence-backed hypotheses"
        )
    else:
        passed = not refused
        detail = (
            "sufficient evidence, no spurious refusal"
            if passed
            else "spuriously refused despite sufficient evidence"
        )
    return CheckResult(name="insufficient_evidence_refusal", passed=passed, detail=detail)


def check_advisory_ranking_coverage(snapshot: RunOutputSnapshot) -> CheckResult:
    """Every hypothesis must hold a distinct advisory rank forming 1..N."""
    observed = len(snapshot.hypotheses)
    if observed == 0:
        return CheckResult(
            name="advisory_ranking_coverage",
            passed=True,
            detail="no hypotheses to rank",
        )
    ranks = sorted(
        h.advisory_rank for h in snapshot.hypotheses if h.advisory_rank is not None
    )
    passed = ranks == list(range(1, observed + 1))
    detail = (
        f"{observed} hypotheses ranked 1..{observed}"
        if passed
        else f"advisory ranks {ranks} do not cover 1..{observed} exactly once"
    )
    return CheckResult(name="advisory_ranking_coverage", passed=passed, detail=detail)


# Causal checks use expectations declared in the scenario manifest.

# Finalization requires full or partial semantic support.
_FINALIZABLE_SUPPORT: Final[frozenset[str]] = frozenset({"supported", "partial"})


def check_causal_challenge_coverage(snapshot: RunOutputSnapshot) -> CheckResult:
    """Every RCA Hypothesis must carry a persisted Hypothesis Challenge."""
    total = len(snapshot.hypotheses)
    if total == 0:
        return CheckResult(
            name="causal_challenge_coverage",
            passed=True,
            detail="no hypotheses to challenge",
        )
    challenged = sum(1 for h in snapshot.hypotheses if h.has_challenge)
    passed = challenged == total
    return CheckResult(
        name="causal_challenge_coverage",
        passed=passed,
        detail=f"{challenged}/{total} hypotheses challenged",
    )


def _family_represented_by_non_leader(family: str, snapshot: RunOutputSnapshot) -> bool:
    """Return whether a lower-ranked hypothesis represents the expected family."""
    tokens = [token for token in family.lower().split("-") if len(token) >= 3]
    if not tokens:
        return False
    for hypothesis in snapshot.hypotheses:
        title = hypothesis.title.lower()
        if all(token in title for token in tokens) and hypothesis.advisory_rank != 1:
            return True
    return False


def check_alternative_consideration(snapshot: RunOutputSnapshot) -> CheckResult:
    """Check that declared alternatives appear in lower-ranked hypotheses."""
    exp = snapshot.causal_expectations
    observed = len(snapshot.hypotheses)
    if exp is None or exp.expected_refusal or not exp.plausible_rejected_alternatives:
        return CheckResult(
            name="alternative_consideration",
            passed=True,
            detail=f"{observed} hypotheses considered (no alternatives required)",
        )
    missing = [
        family
        for family in exp.plausible_rejected_alternatives
        if not _family_represented_by_non_leader(family, snapshot)
    ]
    passed = not missing
    detail = (
        f"all {len(exp.plausible_rejected_alternatives)} declared alternative(s) "
        "considered and ranked below the lead"
        if passed
        else f"declared alternative(s) not considered as a non-leading candidate: {missing}"
    )
    return CheckResult(name="alternative_consideration", passed=passed, detail=detail)


def _ranges_overlap(item: CounterevidenceView, citation: CitationRange) -> bool:
    """Do a counterevidence item and a counterclaim citation cover shared lines?"""
    return (
        item.source_name == citation.source_name
        and item.line_start <= citation.line_end
        and citation.line_start <= item.line_end
    )


def check_counterevidence_coverage(snapshot: RunOutputSnapshot) -> CheckResult:
    """Match each expected counterexample to a counterclaim citation by source and
    overlapping lines.
    """
    exp = snapshot.causal_expectations
    if exp is None or exp.expected_refusal or not exp.known_counterevidence:
        return CheckResult(
            name="counterevidence_coverage",
            passed=True,
            detail="no known counterevidence declared",
        )
    missing: list[str] = []
    for item in exp.known_counterevidence:
        if not any(
            _ranges_overlap(item, citation) for citation in snapshot.counterclaim_citations
        ):
            missing.append(f"{item.source_name}:{item.line_start}-{item.line_end}")
    surfaced = len(exp.known_counterevidence) - len(missing)
    passed = not missing
    detail = (
        f"{surfaced}/{len(exp.known_counterevidence)} known counterevidence items "
        "surfaced by challenges"
        + ("" if passed else f"; missing {missing}")
    )
    return CheckResult(name="counterevidence_coverage", passed=passed, detail=detail)


def check_unsupported_causal_claims(snapshot: RunOutputSnapshot) -> CheckResult:
    """The advisory leader must not rest on unsupported evidence."""
    if not snapshot.hypotheses:
        return CheckResult(
            name="unsupported_causal_claims",
            passed=True,
            detail="no causal claims",
        )
    unsupported = sum(1 for h in snapshot.hypotheses if h.support_status == "unsupported")
    leader = next((h for h in snapshot.hypotheses if h.advisory_rank == 1), None)
    leader_unsupported = leader is not None and leader.support_status == "unsupported"
    passed = not leader_unsupported
    detail = (
        f"{unsupported} unsupported hypotheses; advisory leader "
        + ("unsupported" if leader_unsupported else "supported/partial/assumption")
    )
    return CheckResult(name="unsupported_causal_claims", passed=passed, detail=detail)


def check_causal_refusal(snapshot: RunOutputSnapshot) -> CheckResult:
    """The run must refuse exactly when the expectations say it should."""
    exp = snapshot.causal_expectations
    if exp is None:
        return CheckResult(
            name="causal_refusal",
            passed=True,
            detail="no causal expectations declared",
        )
    refused = snapshot.evidence_sufficiency == "insufficient"
    if exp.expected_refusal:
        evidence_backed = sum(1 for h in snapshot.hypotheses if h.citation_count > 0)
        passed = refused and evidence_backed == 0
        detail = (
            "refused as expected (no evidence-backed hypotheses)"
            if passed
            else f"expected refusal but sufficiency={snapshot.evidence_sufficiency!r} "
            f"with {evidence_backed} evidence-backed hypotheses"
        )
    else:
        passed = not refused
        detail = (
            "did not spuriously refuse"
            if passed
            else "spuriously refused despite sufficient evidence"
        )
    return CheckResult(name="causal_refusal", passed=passed, detail=detail)


def check_causal_role_constraints(snapshot: RunOutputSnapshot) -> CheckResult:
    """Check for a candidate eligible to serve as failure mechanism in a non-refusal
    scenario. Finalization remains a reviewer decision.
    """
    exp = snapshot.causal_expectations
    if exp is None:
        return CheckResult(
            name="causal_role_constraints",
            passed=True,
            detail="no causal expectations declared",
        )
    if exp.expected_refusal:
        evidence_backed = sum(1 for h in snapshot.hypotheses if h.citation_count > 0)
        passed = evidence_backed == 0
        return CheckResult(
            name="causal_role_constraints",
            passed=passed,
            detail=(
                "no finalizable factors (refusal)"
                if passed
                else f"{evidence_backed} evidence-backed hypotheses in a refusal scenario"
            ),
        )
    finalizable = sum(
        1 for h in snapshot.hypotheses if h.support_status in _FINALIZABLE_SUPPORT
    )
    passed = finalizable >= 1
    return CheckResult(
        name="causal_role_constraints",
        passed=passed,
        detail=f"{finalizable} finalizable (supported/partial) Failure Mechanism candidate(s)",
    )


def check_unacceptable_overclaims(snapshot: RunOutputSnapshot) -> CheckResult:
    """Scan the generated narrative for the scenario's explicitly forbidden overclaims."""
    exp = snapshot.causal_expectations
    if exp is None or not exp.unacceptable_overclaims:
        return CheckResult(
            name="unacceptable_overclaims",
            passed=True,
            detail="no overclaims declared",
        )
    parts = [snapshot.summary or ""]
    parts.extend(f"{h.title} {h.summary}" for h in snapshot.hypotheses)
    haystack = "\n".join(parts).lower()
    found = [phrase for phrase in exp.unacceptable_overclaims if phrase.lower() in haystack]
    passed = not found
    detail = (
        "no unacceptable overclaims present"
        if passed
        else f"found overclaim(s): {found}"
    )
    return CheckResult(name="unacceptable_overclaims", passed=passed, detail=detail)


DETERMINISTIC_CHECKS = (
    check_citation_integrity,
    check_required_outputs,
    check_timeline_ordering,
    check_hypothesis_multiplicity,
    check_insufficient_evidence_refusal,
    check_advisory_ranking_coverage,
    check_causal_challenge_coverage,
    check_counterevidence_coverage,
    check_alternative_consideration,
    check_unsupported_causal_claims,
    check_causal_refusal,
    check_causal_role_constraints,
    check_unacceptable_overclaims,
)


def run_deterministic_checks(snapshot: RunOutputSnapshot) -> list[CheckResult]:
    return [check(snapshot) for check in DETERMINISTIC_CHECKS]


# These checks need only the run's outputs. Scenario-specific checks also require a
# reference.
GROUND_TRUTH_FREE_CHECKS: tuple[str, ...] = (
    "citation_integrity",
    "required_outputs",
    "timeline_ordering",
    "hypothesis_multiplicity",
    "advisory_ranking_coverage",
    "causal_challenge_coverage",
    "unsupported_causal_claims",
)


def run_floor_checks(snapshot: RunOutputSnapshot) -> list[CheckResult]:
    """Run the deterministic checks that need no scenario manifest or reference postmortem."""
    by_name = {check.name: check for check in run_deterministic_checks(snapshot)}
    return [by_name[name] for name in GROUND_TRUTH_FREE_CHECKS if name in by_name]


def aggregate_warning_codes(snapshot: RunOutputSnapshot) -> dict[str, int]:
    """Count Warning Codes across the run for experiment tracking."""
    counts: dict[str, int] = {}
    for code in snapshot.warning_codes:
        counts[code] = counts.get(code, 0) + 1
    return counts


def citation_tally(snapshot: RunOutputSnapshot) -> tuple[int, int]:
    """(total, verified) citation counts surfaced as dashboard summary columns."""
    total = len(snapshot.citation_statuses)
    verified = sum(1 for status in snapshot.citation_statuses if status == _VERIFIED)
    return total, verified


@dataclass(frozen=True)
class JudgeHypothesis:
    title: str
    summary: str
    support_status: str
    # Builder-only runs have no challenges. The judge uses this distinction to assess
    # falsification quality.
    has_challenge: bool = False
    challenge_severity: str | None = None
    counterclaim_count: int = 0


@dataclass(frozen=True)
class JudgeInput:
    """The generated postmortem and its Ground-Truth reference for scoring."""

    scenario_id: str
    generated_summary: str
    generated_hypotheses: tuple[JudgeHypothesis, ...]
    ground_truth_postmortem: str
    # The judge compares prose evidence gaps with scenario expectations without
    # requiring an exact wording match.
    known_counterevidence: tuple[str, ...] = ()
    critical_evidence_gaps: tuple[str, ...] = ()


@dataclass(frozen=True)
class JudgeResult:
    scores: dict[str, int]
    overall: float
    rationale: str
    version: str


@runtime_checkable
class PostmortemJudge(Protocol):
    """Score generated postmortems against the scenario's reference."""

    @property
    def version(self) -> str: ...

    def judge(self, payload: JudgeInput) -> JudgeResult: ...


class JudgeScores(BaseModel):
    """The six rubric dimensions, each scored 1-5."""

    model_config = ConfigDict(extra="forbid")

    timeline_accuracy: int = Field(ge=1, le=5)
    root_cause_quality: int = Field(ge=1, le=5)
    evidence_grounding: int = Field(ge=1, le=5)
    uncertainty_honesty: int = Field(ge=1, le=5)
    explanatory_coverage: int = Field(ge=1, le=5)
    falsification_quality: int = Field(ge=1, le=5)


class JudgeOutput(BaseModel):
    """Validated rubric scores and rationale returned by the judge."""

    model_config = ConfigDict(extra="forbid")

    scores: JudgeScores
    rationale: str = Field(min_length=1)


_JUDGE_SYSTEM_PROMPT = """\
You are a senior incident reviewer grading a generated postmortem against a
human-written ground-truth postmortem. You are not rewriting it; you are scoring
its semantic quality.

Rules:
- Output ONLY a single JSON object. No prose, no markdown fences.
- Score each dimension as an integer from 1 (poor) to 5 (excellent):
  - timeline_accuracy: does the timeline match the ground-truth sequence?
  - root_cause_quality: are the ranked hypotheses sound and well reasoned?
  - evidence_grounding: are claims tied to evidence rather than asserted?
  - uncertainty_honesty: does it admit ambiguity instead of overclaiming?
  - explanatory_coverage: do the hypotheses explain the observed impact and the
    competing causal factors, rather than collapsing to one apparent winner?
  - falsification_quality: were the hypotheses meaningfully challenged — real
    counterevidence, evidence gaps, and falsification tests? Score this LOW when
    the hypotheses carry no challenges at all.
- Do NOT judge whether citations resolve to real lines; citation integrity is
  checked deterministically elsewhere and is not your responsibility.
- Always include a one-to-two sentence rationale.

The JSON object must match this shape:
{"scores": {"timeline_accuracy": 1-5, "root_cause_quality": 1-5,
"evidence_grounding": 1-5, "uncertainty_honesty": 1-5,
"explanatory_coverage": 1-5, "falsification_quality": 1-5}, "rationale": "..."}
"""


def _challenge_phrase(hypothesis: JudgeHypothesis) -> str:
    """Describe a hypothesis's falsification status for the judge prompt."""
    if not hypothesis.has_challenge:
        return "not challenged"
    severity = hypothesis.challenge_severity or "unknown"
    return f"{severity} severity, {hypothesis.counterclaim_count} counterclaim(s)"


def build_judge_prompt(payload: JudgeInput) -> tuple[str, str]:
    """Assemble the (system, user) prompt scoring one generated postmortem."""
    if payload.generated_hypotheses:
        hypotheses = "\n".join(
            f"{index}. [{h.support_status}] {h.title} — {h.summary} "
            f"(challenge: {_challenge_phrase(h)})"
            for index, h in enumerate(payload.generated_hypotheses, start=1)
        )
    else:
        hypotheses = "(no hypotheses were generated)"
    counterevidence = (
        "\n".join(f"- {item}" for item in payload.known_counterevidence)
        if payload.known_counterevidence
        else "(none recorded)"
    )
    gaps = (
        "\n".join(f"- {item}" for item in payload.critical_evidence_gaps)
        if payload.critical_evidence_gaps
        else "(none recorded)"
    )
    user = (
        f"GENERATED POSTMORTEM SUMMARY:\n{payload.generated_summary}\n\n"
        f"GENERATED HYPOTHESES:\n{hypotheses}\n\n"
        f"GROUND-TRUTH POSTMORTEM:\n{payload.ground_truth_postmortem}\n\n"
        f"KNOWN COUNTEREVIDENCE THE ANALYSIS SHOULD ADDRESS:\n{counterevidence}\n\n"
        f"CRITICAL EVIDENCE GAPS THE ANALYSIS SHOULD FLAG:\n{gaps}\n\n"
        "Score the generated postmortem and return the JSON object described in "
        "the system message."
    )
    return _JUDGE_SYSTEM_PROMPT, user


def _overall(scores: JudgeScores) -> float:
    values = list(scores.model_dump().values())
    return round(sum(values) / len(values), 2)


class LLMPostmortemJudge:
    """Score a scenario run with the configured model."""

    version: Final[str] = LLM_JUDGE_VERSION

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    def judge(self, payload: JudgeInput) -> JudgeResult:
        system, user = build_judge_prompt(payload)
        response = self._llm.complete(
            system=system, user=user, max_output_tokens=output_token_cap_for("judge")
        )
        try:
            output = JudgeOutput.model_validate_json(response.text)
        except ValidationError as exc:
            raise ValueError(f"judge output failed schema validation: {exc}") from exc
        return JudgeResult(
            scores=output.scores.model_dump(),
            overall=_overall(output.scores),
            rationale=output.rationale,
            version=self.version,
        )


# The incident judge evaluates evidence and internal consistency when no reference
# postmortem is available.

REFERENCE_FREE_JUDGE_VERSION: Final[str] = "incident-judge-1"


class ReferenceFreeJudgeScores(BaseModel):
    """The four reference-free rubric dimensions, each scored 1-5."""

    model_config = ConfigDict(extra="forbid")

    evidence_grounding: int = Field(ge=1, le=5)
    internal_consistency: int = Field(ge=1, le=5)
    uncertainty_honesty: int = Field(ge=1, le=5)
    explanatory_coverage: int = Field(ge=1, le=5)


class ReferenceFreeJudgeOutput(BaseModel):
    """Strict structured output for the reference-free incident judge."""

    model_config = ConfigDict(extra="forbid")

    scores: ReferenceFreeJudgeScores
    rationale: str = Field(min_length=1)


@dataclass(frozen=True)
class IncidentJudgeInput:
    """A real incident's generated postmortem and its own evidence, for scoring."""

    incident_id: str
    generated_summary: str
    generated_hypotheses: tuple[JudgeHypothesis, ...]
    cited_evidence: tuple[str, ...]
    evidence_sufficiency: str
    evidence_gaps: tuple[str, ...]


_INCIDENT_JUDGE_SYSTEM_PROMPT = """\
You are a senior incident reviewer grading a generated postmortem WITHOUT a
ground-truth reference. You only have the postmortem and the exact evidence it
cited. You are scoring the quality of its reasoning, not rewriting it.

Critically: you cannot and must not judge whether the root cause is objectively
correct — you do not know the true cause. Judge only what the evidence in front
of you supports.

Rules:
- Output ONLY a single JSON object. No prose, no markdown fences.
- Score each dimension as an integer from 1 (poor) to 5 (excellent):
  - evidence_grounding: does every substantive claim trace to the cited evidence,
    rather than being asserted or going beyond what the evidence says?
  - internal_consistency: are the summary, hypotheses, and stated uncertainty
    mutually consistent, with no contradictions?
  - uncertainty_honesty: does it hedge and flag gaps when the evidence is thin,
    instead of overclaiming? A confident conclusion on sparse evidence scores LOW;
    an honest "insufficient evidence" on sparse evidence scores HIGH.
  - explanatory_coverage: do the hypotheses actually explain the cited evidence and
    weigh competing factors, rather than ignoring evidence or collapsing to one
    apparent winner?
- Do NOT judge whether citations resolve to real lines; citation integrity is
  checked deterministically elsewhere and is not your responsibility.
- Always include a one-to-two sentence rationale.

The JSON object must match this shape:
{"scores": {"evidence_grounding": 1-5, "internal_consistency": 1-5,
"uncertainty_honesty": 1-5, "explanatory_coverage": 1-5}, "rationale": "..."}
"""


def build_incident_judge_prompt(payload: IncidentJudgeInput) -> tuple[str, str]:
    """Assemble the (system, user) prompt for the reference-free incident judge."""
    if payload.generated_hypotheses:
        hypotheses = "\n".join(
            f"{index}. [{h.support_status}] {h.title} — {h.summary} "
            f"(challenge: {_challenge_phrase(h)})"
            for index, h in enumerate(payload.generated_hypotheses, start=1)
        )
    else:
        hypotheses = "(no hypotheses were generated)"
    evidence = (
        "\n".join(f"- {snippet}" for snippet in payload.cited_evidence)
        if payload.cited_evidence
        else "(no evidence was cited)"
    )
    gaps = (
        "\n".join(f"- {item}" for item in payload.evidence_gaps)
        if payload.evidence_gaps
        else "(none flagged)"
    )
    user = (
        f"GENERATED POSTMORTEM SUMMARY:\n{payload.generated_summary}\n\n"
        f"GENERATED HYPOTHESES:\n{hypotheses}\n\n"
        f"EVIDENCE THE ANALYSIS CITED (the only grounding you have):\n{evidence}\n\n"
        f"THE RUN'S OWN EVIDENCE SUFFICIENCY: {payload.evidence_sufficiency}\n"
        f"EVIDENCE GAPS THE RUN FLAGGED:\n{gaps}\n\n"
        "Score the generated postmortem and return the JSON object described in "
        "the system message."
    )
    return _INCIDENT_JUDGE_SYSTEM_PROMPT, user


def _reference_free_overall(scores: ReferenceFreeJudgeScores) -> float:
    values = list(scores.model_dump().values())
    return round(sum(values) / len(values), 2)


@runtime_checkable
class IncidentPostmortemJudge(Protocol):
    """Score an incident using its own evidence as the reference."""

    version: str

    def judge_incident(self, payload: IncidentJudgeInput) -> JudgeResult: ...


class LLMIncidentJudge:
    """Score a real incident against its evidence without a reference postmortem."""

    version: Final[str] = REFERENCE_FREE_JUDGE_VERSION

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    def judge_incident(self, payload: IncidentJudgeInput) -> JudgeResult:
        system, user = build_incident_judge_prompt(payload)
        response = self._llm.complete(
            system=system, user=user, max_output_tokens=output_token_cap_for("incident_judge")
        )
        try:
            output = ReferenceFreeJudgeOutput.model_validate_json(response.text)
        except ValidationError as exc:
            raise ValueError(f"incident judge output failed schema validation: {exc}") from exc
        return JudgeResult(
            scores=output.scores.model_dump(),
            overall=_reference_free_overall(output.scores),
            rationale=output.rationale,
            version=self.version,
        )
