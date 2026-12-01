from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Mapping

import yaml
from pydantic import ValidationError

from .falsification import (
    FALSIFIER_VERSION,
    MAX_PROPOSED_HYPOTHESES,
    HypothesisChallengeOutput,
)
from .incident_facts import INCIDENT_FACT_EXTRACTOR_VERSION, IncidentFactsOutput
from .llm import LLMResponse
from .rca import RcaGenerationOutput
from .verification import ClaimSupportJudgment, ClaimSupportStatus, ClaimToVerify

# Scenario fixtures bundle evidence and a reference postmortem for repeatable demos
# and evaluation.
SCENARIOS_DIR: Final[Path] = Path(__file__).resolve().parent.parent / "scenarios"

# Record replay judgments separately from live model judgments.
SCENARIO_CLAIM_SUPPORT_VERSION: Final[str] = "scenario-replay-claim-support-1"


class ScenarioValidationError(ValueError):
    """A scenario fixture is malformed or references missing files/content."""


class ScenarioNotFoundError(LookupError):
    """No scenario fixture with the requested id exists under the scenarios dir."""


@dataclass(frozen=True)
class ScenarioEvidence:
    """One evidence Artifact described by the manifest, with its loaded body."""

    source_type: str
    source_name: str
    body: str


@dataclass(frozen=True)
class ClaimSupportOverride:
    """A scenario-declared claim-support verdict for claims matching ``match``."""

    match: str
    status: ClaimSupportStatus
    rationale: str


VALID_CAUSAL_ROLES: Final[frozenset[str]] = frozenset(
    {"failure_mechanism", "trigger", "amplifying_condition"}
)


@dataclass(frozen=True)
class ExpectedCausalFactor:
    """A causal factor family + role the scenario expects a sound run to support."""

    family: str
    role: str


@dataclass(frozen=True)
class CausalCounterevidence:
    """Known counterevidence a falsifier should surface, cited to real evidence."""

    description: str
    source_name: str
    line_start: int
    line_end: int


@dataclass(frozen=True)
class CausalEvaluationExpectations:
    """Structured Causal Evaluation Expectations for a scenario."""

    expected_factors: tuple[ExpectedCausalFactor, ...]
    known_counterevidence: tuple[CausalCounterevidence, ...]
    plausible_rejected_alternatives: tuple[str, ...]
    critical_evidence_gaps: tuple[str, ...]
    expected_refusal: bool
    unacceptable_overclaims: tuple[str, ...]


@dataclass(frozen=True)
class LoadedScenario:
    """A validated fixture. Seeding resolves replay source names to stored artifact IDs."""

    id: str
    title: str
    severity: str | None
    status: str
    summary: str | None
    started_at: str | None
    detected_at: str | None
    resolved_at: str | None
    ambiguity_notes: str | None
    evaluation_tags: tuple[str, ...]
    expected_hypothesis_families: tuple[str, ...]
    # Scenarios without this block omit the causal expectations used by
    # scenario-specific checks.
    causal_evaluation: CausalEvaluationExpectations | None
    ground_truth_postmortem: str
    evidence: tuple[ScenarioEvidence, ...]
    rca_replay: dict
    # Replay citations use source names until seeding assigns artifact IDs.
    incident_facts_replay: dict
    # Every replayed hypothesis requires a challenge keyed by its exact title.
    falsification_replay: dict
    claim_support_overrides: tuple[ClaimSupportOverride, ...]


_VALID_SOURCE_TYPES = {
    "incident_notes",
    "logs",
    "stack_trace",
    "deployment_notes",
    "other",
}


def _require(manifest: Mapping, key: str, scenario_dir: Path) -> object:
    if key not in manifest:
        raise ScenarioValidationError(f"{scenario_dir.name}/scenario.yaml is missing required key {key!r}")
    return manifest[key]


def _read_text(path: Path, scenario_dir: Path, label: str) -> str:
    if not path.is_file():
        raise ScenarioValidationError(
            f"{scenario_dir.name}: {label} references missing file {path.name!r}"
        )
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    # Drop a single trailing newline so the artifact's last line is real content
    # and 1-based line numbers match what the replay and evidence panel show.
    if text.endswith("\n"):
        text = text[:-1]
    if not text.strip():
        raise ScenarioValidationError(f"{scenario_dir.name}: {label} file {path.name!r} is empty")
    return text


def load_scenario(scenario_id: str, base_dir: Path | None = None) -> LoadedScenario:
    """Load and validate a scenario fixture from its directory."""
    base = base_dir or SCENARIOS_DIR
    scenario_dir = base / scenario_id
    manifest_path = scenario_dir / "scenario.yaml"
    if not manifest_path.is_file():
        raise ScenarioNotFoundError(scenario_id)

    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, Mapping):
        raise ScenarioValidationError(f"{scenario_id}/scenario.yaml is not a mapping")

    declared_id = _require(manifest, "id", scenario_dir)
    if declared_id != scenario_id:
        raise ScenarioValidationError(
            f"scenario id {declared_id!r} does not match its directory {scenario_id!r}"
        )

    evidence_entries = _require(manifest, "evidence", scenario_dir)
    if not isinstance(evidence_entries, list) or not evidence_entries:
        raise ScenarioValidationError(f"{scenario_id}: 'evidence' must be a non-empty list")

    evidence: list[ScenarioEvidence] = []
    bodies_by_name: dict[str, str] = {}
    for entry in evidence_entries:
        source_type = entry.get("source_type")
        source_name = entry.get("source_name")
        rel_path = entry.get("path")
        if not (source_type and source_name and rel_path):
            raise ScenarioValidationError(
                f"{scenario_id}: each evidence entry needs source_type, source_name, and path"
            )
        if source_type not in _VALID_SOURCE_TYPES:
            raise ScenarioValidationError(
                f"{scenario_id}: evidence {source_name!r} has unknown source_type {source_type!r}"
            )
        if source_name in bodies_by_name:
            raise ScenarioValidationError(
                f"{scenario_id}: duplicate evidence source_name {source_name!r}"
            )
        body = _read_text(scenario_dir / rel_path, scenario_dir, f"evidence {source_name!r}")
        evidence.append(ScenarioEvidence(source_type=source_type, source_name=source_name, body=body))
        bodies_by_name[source_name] = body

    ground_truth_name = str(_require(manifest, "ground_truth_postmortem", scenario_dir))
    ground_truth = _read_text(
        scenario_dir / ground_truth_name, scenario_dir, "ground_truth_postmortem"
    )

    replay = _require(manifest, "replay", scenario_dir)
    if not isinstance(replay, Mapping) or "rca" not in replay:
        raise ScenarioValidationError(f"{scenario_id}: 'replay' must include an 'rca' file path")
    rca_path = scenario_dir / str(replay["rca"])
    if not rca_path.is_file():
        raise ScenarioValidationError(f"{scenario_id}: replay rca references missing file {replay['rca']!r}")
    try:
        rca_replay = json.loads(rca_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ScenarioValidationError(f"{scenario_id}: replay rca is not valid JSON: {exc}") from exc

    _validate_replay_refs(scenario_id, rca_replay, bodies_by_name)
    _validate_replay_schema(scenario_id, rca_replay, bodies_by_name.keys())

    # Impact replay is optional when no impact was observed.
    incident_facts_replay: dict = {"impact_claims": []}
    if "incident_facts" in replay:
        facts_path = scenario_dir / str(replay["incident_facts"])
        if not facts_path.is_file():
            raise ScenarioValidationError(
                f"{scenario_id}: replay incident_facts references missing file {replay['incident_facts']!r}"
            )
        try:
            incident_facts_replay = json.loads(facts_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ScenarioValidationError(
                f"{scenario_id}: replay incident_facts is not valid JSON: {exc}"
            ) from exc
        _validate_replay_refs(scenario_id, incident_facts_replay, bodies_by_name)
        _validate_incident_facts_schema(scenario_id, incident_facts_replay, bodies_by_name.keys())

    # Require a challenge for each replayed hypothesis so demos exercise the same
    # coverage gate as live runs.
    hypothesis_titles = [
        str(hyp.get("title", "")) for hyp in (rca_replay.get("hypotheses") or [])
    ]
    falsification_replay = _load_falsification_replay(
        scenario_id, scenario_dir, replay, hypothesis_titles, bodies_by_name
    )

    overrides = tuple(
        ClaimSupportOverride(
            match=str(item["match"]),
            status=ClaimSupportStatus(item["status"]),
            rationale=str(item.get("rationale", "")),
        )
        for item in (replay.get("claim_support_overrides") or [])
    )

    expected_families = tuple(
        str(fam) for fam in manifest.get("expected_hypothesis_families", [])
    )
    causal_evaluation = _load_causal_evaluation(
        scenario_id, manifest.get("causal_evaluation"), expected_families, bodies_by_name
    )

    return LoadedScenario(
        id=scenario_id,
        title=str(_require(manifest, "title", scenario_dir)),
        severity=_opt_str(manifest.get("severity")),
        status=str(manifest.get("status", "open")),
        summary=_opt_str(manifest.get("summary")),
        started_at=_opt_str(manifest.get("started_at")),
        detected_at=_opt_str(manifest.get("detected_at")),
        resolved_at=_opt_str(manifest.get("resolved_at")),
        ambiguity_notes=_opt_str(manifest.get("ambiguity_notes")),
        evaluation_tags=tuple(str(tag) for tag in manifest.get("evaluation_tags", [])),
        expected_hypothesis_families=expected_families,
        causal_evaluation=causal_evaluation,
        ground_truth_postmortem=ground_truth,
        evidence=tuple(evidence),
        rca_replay=rca_replay,
        incident_facts_replay=incident_facts_replay,
        falsification_replay=falsification_replay,
        claim_support_overrides=overrides,
    )


def _load_falsification_replay(
    scenario_id: str,
    scenario_dir: Path,
    replay: Mapping,
    hypothesis_titles: list[str],
    bodies_by_name: Mapping[str, str],
) -> dict:
    """Validate challenge coverage for initial and proposed hypotheses, including the
    single expansion limit.
    """
    has_falsification = "falsification" in replay
    if not hypothesis_titles:
        if has_falsification:
            raise ScenarioValidationError(
                f"{scenario_id}: replay declares falsification but no hypotheses to challenge"
            )
        return {}
    if not has_falsification:
        raise ScenarioValidationError(
            f"{scenario_id}: replay has hypotheses but no 'falsification' challenge file"
        )

    falsification_path = scenario_dir / str(replay["falsification"])
    if not falsification_path.is_file():
        raise ScenarioValidationError(
            f"{scenario_id}: replay falsification references missing file {replay['falsification']!r}"
        )
    try:
        falsification_replay = json.loads(falsification_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ScenarioValidationError(
            f"{scenario_id}: replay falsification is not valid JSON: {exc}"
        ) from exc
    if not isinstance(falsification_replay, Mapping):
        raise ScenarioValidationError(
            f"{scenario_id}: replay falsification must be a mapping of hypothesis title to challenge"
        )

    # Alternatives also need a keyed challenge and cannot propose another round.
    proposed_titles: list[str] = []
    for title in hypothesis_titles:
        challenge = falsification_replay.get(title)
        if isinstance(challenge, Mapping):
            for proposal in challenge.get("proposed_hypotheses") or []:
                if isinstance(proposal, Mapping) and proposal.get("title"):
                    proposed_titles.append(str(proposal["title"]))
    if len(proposed_titles) > MAX_PROPOSED_HYPOTHESES:
        raise ScenarioValidationError(
            f"{scenario_id}: falsification proposes {len(proposed_titles)} alternatives, "
            f"exceeding the bounded maximum of {MAX_PROPOSED_HYPOTHESES}"
        )
    for proposed_title in proposed_titles:
        proposed_challenge = falsification_replay.get(proposed_title)
        if isinstance(proposed_challenge, Mapping) and (
            proposed_challenge.get("proposed_hypotheses")
        ):
            raise ScenarioValidationError(
                f"{scenario_id}: proposed alternative {proposed_title!r} may not itself "
                "propose further hypotheses (no recursive expansion)"
            )

    covered = set(falsification_replay.keys())
    expected = set(hypothesis_titles) | set(proposed_titles)
    if covered != expected:
        raise ScenarioValidationError(
            f"{scenario_id}: falsification must challenge exactly the replay hypotheses and "
            f"their proposed alternatives; missing {sorted(expected - covered)}, "
            f"unexpected {sorted(covered - expected)}"
        )

    _validate_replay_refs(scenario_id, falsification_replay, bodies_by_name)
    _validate_falsification_schema(scenario_id, falsification_replay, bodies_by_name.keys())
    return dict(falsification_replay)


def _load_causal_evaluation(
    scenario_id: str,
    block: object,
    expected_families: tuple[str, ...],
    bodies_by_name: Mapping[str, str],
) -> CausalEvaluationExpectations | None:
    """Load + validate the Causal Evaluation Expectations block."""
    if block is None:
        return None
    if not isinstance(block, Mapping):
        raise ScenarioValidationError(
            f"{scenario_id}: 'causal_evaluation' must be a mapping"
        )

    family_set = set(expected_families)
    expected_factors: list[ExpectedCausalFactor] = []
    failure_mechanisms = 0
    for entry in block.get("expected_factors") or []:
        if not isinstance(entry, Mapping):
            raise ScenarioValidationError(
                f"{scenario_id}: each expected causal factor must be a mapping with family + role"
            )
        family = str(entry.get("family", "")).strip()
        role = str(entry.get("role", "")).strip()
        if family not in family_set:
            raise ScenarioValidationError(
                f"{scenario_id}: expected causal factor references unknown family {family!r} "
                f"(not in expected_hypothesis_families {sorted(family_set)})"
            )
        if role not in VALID_CAUSAL_ROLES:
            raise ScenarioValidationError(
                f"{scenario_id}: expected causal factor {family!r} has invalid role {role!r} "
                f"(must be one of {sorted(VALID_CAUSAL_ROLES)})"
            )
        if role == "failure_mechanism":
            failure_mechanisms += 1
        expected_factors.append(ExpectedCausalFactor(family=family, role=role))

    expected_refusal = bool(block.get("expected_refusal", False))

    if expected_refusal and expected_factors:
        raise ScenarioValidationError(
            f"{scenario_id}: a refusal scenario cannot also expect causal factors"
        )
    if not expected_refusal:
        if not expected_factors:
            raise ScenarioValidationError(
                f"{scenario_id}: a non-refusal scenario must expect at least one causal factor"
            )
        if failure_mechanisms != 1:
            raise ScenarioValidationError(
                f"{scenario_id}: a Root Cause Conclusion has exactly one Failure Mechanism, "
                f"but the expectations declare {failure_mechanisms}"
            )

    rejected = tuple(
        str(item).strip() for item in (block.get("plausible_rejected_alternatives") or [])
    )
    if any(not item for item in rejected):
        raise ScenarioValidationError(
            f"{scenario_id}: plausible_rejected_alternatives entries must be non-empty"
        )
    # Reject unknown families here so the alternative-consideration check can be
    # satisfied.
    unknown_rejected = [family for family in rejected if family not in family_set]
    if unknown_rejected:
        raise ScenarioValidationError(
            f"{scenario_id}: plausible rejected alternatives {sorted(unknown_rejected)} are not "
            f"in expected_hypothesis_families {sorted(family_set)}"
        )
    overlap = {factor.family for factor in expected_factors} & set(rejected)
    if overlap:
        raise ScenarioValidationError(
            f"{scenario_id}: families {sorted(overlap)} are listed as both expected causal "
            "factors and plausible rejected alternatives"
        )

    counterevidence: list[CausalCounterevidence] = []
    for entry in block.get("known_counterevidence") or []:
        if not isinstance(entry, Mapping):
            raise ScenarioValidationError(
                f"{scenario_id}: each known_counterevidence entry must be a mapping "
                "with description + source_name + line_start/line_end"
            )
        description = str(entry.get("description", "")).strip()
        if not description:
            raise ScenarioValidationError(
                f"{scenario_id}: a known_counterevidence entry is missing its description"
            )
        # Reuse the replay reference validator so a counterevidence citation that
        # names a missing evidence file or an out-of-range line fails fast here.
        _validate_replay_refs(scenario_id, dict(entry), bodies_by_name)
        counterevidence.append(
            CausalCounterevidence(
                description=description,
                source_name=str(entry["source_name"]),
                line_start=int(entry["line_start"]),
                line_end=int(entry["line_end"]),
            )
        )

    gaps = tuple(str(item).strip() for item in (block.get("critical_evidence_gaps") or []))
    if any(not item for item in gaps):
        raise ScenarioValidationError(
            f"{scenario_id}: critical_evidence_gaps entries must be non-empty"
        )
    overclaims = tuple(
        str(item).strip() for item in (block.get("unacceptable_overclaims") or [])
    )
    if any(not item for item in overclaims):
        raise ScenarioValidationError(
            f"{scenario_id}: unacceptable_overclaims entries must be non-empty"
        )

    return CausalEvaluationExpectations(
        expected_factors=tuple(expected_factors),
        known_counterevidence=tuple(counterevidence),
        plausible_rejected_alternatives=rejected,
        critical_evidence_gaps=gaps,
        expected_refusal=expected_refusal,
        unacceptable_overclaims=overclaims,
    )


def list_scenarios(base_dir: Path | None = None) -> list[LoadedScenario]:
    """Load every valid scenario fixture under ``base_dir`` (sorted by id)."""
    base = base_dir or SCENARIOS_DIR
    if not base.is_dir():
        return []
    scenarios: list[LoadedScenario] = []
    for child in sorted(base.iterdir()):
        if (child / "scenario.yaml").is_file():
            scenarios.append(load_scenario(child.name, base))
    return scenarios


def _opt_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _validate_replay_refs(
    scenario_id: str, rca_replay: object, bodies_by_name: Mapping[str, str]
) -> None:
    """Validate source names and inclusive line ranges against the fixture's evidence files."""

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "source_name" in node:
                source_name = node["source_name"]
                if source_name not in bodies_by_name:
                    raise ScenarioValidationError(
                        f"{scenario_id}: replay cites unknown evidence source {source_name!r}"
                    )
                line_count = len(bodies_by_name[source_name].split("\n"))
                start = node.get("line_start")
                end = node.get("line_end")
                if not (isinstance(start, int) and isinstance(end, int)):
                    raise ScenarioValidationError(
                        f"{scenario_id}: replay citation to {source_name!r} needs integer line_start/line_end"
                    )
                if start < 1 or end < start or end > line_count:
                    raise ScenarioValidationError(
                        f"{scenario_id}: replay cites {source_name!r} lines {start}-{end} "
                        f"outside its {line_count} lines"
                    )
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(rca_replay)


def _validate_replay_schema(
    scenario_id: str, rca_replay: object, source_names: object
) -> None:
    """Validate replay shape against the strict RCA output contract."""
    placeholders = {str(name): str(name) for name in source_names}
    try:
        RcaGenerationOutput.model_validate(resolve_replay_rca(rca_replay, placeholders))
    except (ScenarioValidationError, ValidationError) as exc:
        raise ScenarioValidationError(
            f"{scenario_id}: replay rca violates the strict RCA schema: {exc}"
        ) from exc


def _validate_incident_facts_schema(
    scenario_id: str, facts_replay: object, source_names: object
) -> None:
    """Validate the incident-facts replay against the strict contract."""
    placeholders = {str(name): str(name) for name in source_names}
    try:
        IncidentFactsOutput.model_validate(resolve_replay_rca(facts_replay, placeholders))
    except (ScenarioValidationError, ValidationError) as exc:
        raise ScenarioValidationError(
            f"{scenario_id}: replay incident_facts violates the strict schema: {exc}"
        ) from exc


def _validate_falsification_schema(
    scenario_id: str, falsification_replay: Mapping, source_names: object
) -> None:
    """Validate each bundled challenge against the strict falsifier contract."""
    placeholders = {str(name): str(name) for name in source_names}
    resolved = resolve_replay_rca(dict(falsification_replay), placeholders)
    for title, challenge in resolved.items():
        try:
            HypothesisChallengeOutput.model_validate(challenge)
        except (ScenarioValidationError, ValidationError) as exc:
            raise ScenarioValidationError(
                f"{scenario_id}: falsification for {title!r} violates the strict schema: {exc}"
            ) from exc


def resolve_replay_rca(rca_replay: object, source_name_to_id: Mapping[str, str]) -> object:
    """Replace fixture source names with the artifact IDs assigned during seeding."""
    if isinstance(rca_replay, dict):
        resolved: dict = {}
        for key, value in rca_replay.items():
            if key == "source_name":
                if value not in source_name_to_id:
                    raise ScenarioValidationError(f"replay references unseeded evidence source {value!r}")
                resolved["artifact_id"] = source_name_to_id[value]
            else:
                resolved[key] = resolve_replay_rca(value, source_name_to_id)
        return resolved
    if isinstance(rca_replay, list):
        return [resolve_replay_rca(item, source_name_to_id) for item in rca_replay]
    return rca_replay


class ScenarioReplayLLMClient:
    """Replays a scenario's bundled RCA output instead of calling a model."""

    def __init__(self, scenario_id: str, rca_json: str) -> None:
        self._scenario_id = scenario_id
        self._rca_json = rca_json
        self.calls: list[tuple[str, str]] = []

    @property
    def label(self) -> str:
        return f"scenario-replay:{self._scenario_id}"

    def complete(
        self, *, system: str, user: str, max_output_tokens: int | None = None
    ) -> LLMResponse:
        # Replay is offline and deterministic, so the live-provider output cap is
        # accepted for interface parity and ignored.
        self.calls.append((system, user))
        return LLMResponse(text=self._rca_json, usage={"replay": True})


class ScenarioReplayIncidentFactExtractor:
    """Replays a scenario's bundled run-level incident facts."""

    version: Final[str] = INCIDENT_FACT_EXTRACTOR_VERSION

    def __init__(self, scenario_id: str, facts_replay: dict) -> None:
        self._scenario_id = scenario_id
        self._output = IncidentFactsOutput.model_validate(facts_replay)
        self.calls = 0

    def extract(self, *, artifacts, timeline_events) -> IncidentFactsOutput:
        self.calls += 1
        return self._output


class ScenarioReplayFalsifier:
    """Replay a challenge by hypothesis title without a provider call."""

    version: Final[str] = FALSIFIER_VERSION

    def __init__(self, scenario_id: str, falsification_replay: dict) -> None:
        self._scenario_id = scenario_id
        self._by_title = {
            title: HypothesisChallengeOutput.model_validate(challenge)
            for title, challenge in falsification_replay.items()
        }
        self.calls = 0

    def challenge(
        self,
        *,
        hypothesis,
        artifacts,
        timeline_events,
        allow_proposals: bool = True,
        repair_feedback: tuple[str, ...] = (),
    ) -> HypothesisChallengeOutput:
        # A deterministic replay returns the same challenge on repair.
        self.calls += 1
        output = self._by_title.get(hypothesis.title)
        if output is None:
            raise ValueError(
                f"scenario {self._scenario_id!r} has no bundled challenge for hypothesis "
                f"{hypothesis.title!r}"
            )
        return output


class ScenarioReplayClaimSupportVerifier:
    """Replay scenario-defined support judgments and record the replay version."""

    version: Final[str] = SCENARIO_CLAIM_SUPPORT_VERSION

    def __init__(self, overrides: tuple[ClaimSupportOverride, ...] = ()) -> None:
        self._overrides = overrides
        self.calls: list[ClaimToVerify] = []

    def verify(self, claim: ClaimToVerify) -> ClaimSupportJudgment:
        self.calls.append(claim)
        lowered = claim.claim_text.lower()
        for override in self._overrides:
            if override.match.lower() in lowered:
                return ClaimSupportJudgment(status=override.status, rationale=override.rationale)
        return ClaimSupportJudgment(
            status=ClaimSupportStatus.SUPPORTED,
            rationale="The cited evidence supports the claim.",
        )
