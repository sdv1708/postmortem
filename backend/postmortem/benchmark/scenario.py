"""The benchmark scenario: gold fields that a score needs and the Investigator never sees."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path

from pydantic import AwareDatetime, Field, model_validator

from ..investigation import CitedLine, FaultCategory, FileRecord, Record


class Tier(StrEnum):
    REAL_TELEMETRY = "real_telemetry"
    LONG_EVIDENCE = "long_evidence"
    ADVERSARIAL = "adversarial"


class Provenance(Record):
    """Where the evidence comes from. It names the original case, so it holds the answer."""

    dataset: str
    url: str
    license: str
    archive: str
    case: str
    fault_type: str


class Scenario(FileRecord):
    id: str
    tier: Tier
    components: tuple[str, ...]
    root_cause_component: str
    fault_category: FaultCategory
    onset_time: AwareDatetime
    onset_tolerance_s: int = Field(gt=0)
    # None means that no person selected gold lines. An empty list means that there are none.
    gold_lines: tuple[CitedLine, ...] | None = None
    # The size, if the set has the same incident at more than one size.
    line_count: int | None = None
    provenance: Provenance

    @model_validator(mode="after")
    def _check_component(self) -> Scenario:
        if self.root_cause_component not in self.components:
            raise ValueError(
                f"The Root-Cause Component {self.root_cause_component!r} is not in the components."
            )
        return self


class ScenarioSet(FileRecord):
    name: str
    description: str
    # A Sweep of the set prints no result of one case, so that tuning cannot fit to it.
    held_out: bool = False
    scenario_ids: tuple[str, ...] = Field(min_length=1)
    # The checksum of each scenario, if its evidence is generated and not committed.
    evidence_sha256: dict[str, str] = {}

    @model_validator(mode="after")
    def _check_ids(self) -> ScenarioSet:
        if len(set(self.scenario_ids)) < len(self.scenario_ids):
            raise ValueError("The set names a scenario more than one time.")
        if self.evidence_sha256 and self.evidence_sha256.keys() != set(self.scenario_ids):
            raise ValueError("The checksums are not for the same scenarios as the ids.")
        return self

    def check_evidence(self, scenario_id: str, logs: Sequence[Path]) -> None:
        """Raise if the set has a checksum of the scenario and the logs do not match it."""
        expected = self.evidence_sha256.get(scenario_id)
        if expected and evidence_sha256(logs) != expected:
            raise ValueError(
                f"The evidence of {scenario_id} does not match the checksum of the set {self.name}."
            )


def evidence_sha256(logs: Sequence[Path]) -> str:
    """Return one checksum for the names and the content of the logs."""
    digest = hashlib.sha256()
    for log in sorted(logs):
        with open(log, "rb") as file:
            digest.update(hashlib.file_digest(file, "sha256").digest() + log.name.encode() + b"\0")
    return digest.hexdigest()
