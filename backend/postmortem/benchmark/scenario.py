"""The benchmark scenario: gold fields that a score needs and the Investigator never sees."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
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
    # The number of log lines and the checksum of the logs, if a generator made them.
    line_count: int | None = None
    evidence_sha256: str | None = None
    provenance: Provenance

    @model_validator(mode="after")
    def _check_component(self) -> Scenario:
        if self.root_cause_component not in self.components:
            raise ValueError(
                f"The Root-Cause Component {self.root_cause_component!r} is not in the components."
            )
        return self

    @property
    def checksum(self) -> str:
        """The SHA-256 of the ground truth, which also covers the checksum of the logs."""
        # Without the null fields, a new optional field does not change a checksum.
        return hashlib.sha256(self.model_dump_json(exclude_none=True).encode()).hexdigest()

    def check_evidence(self, logs: Iterable[Path]) -> None:
        """Raise if the logs are not the generated ones."""
        if self.evidence_sha256 and logs_sha256(logs) != self.evidence_sha256:
            raise ValueError(f"The logs of {self.id} do not match its evidence checksum.")


class ScenarioSet(FileRecord):
    name: str
    description: str
    # A Sweep of the set prints no result of one case, so that tuning cannot fit to it.
    held_out: bool = False
    scenario_ids: tuple[str, ...] = Field(min_length=1)
    # The checksum of each scenario, if a generator makes them and Git does not hold them.
    checksums: dict[str, str] = {}

    @model_validator(mode="after")
    def _check_ids(self) -> ScenarioSet:
        if len(set(self.scenario_ids)) < len(self.scenario_ids):
            raise ValueError("The set names a scenario more than one time.")
        if self.checksums and self.checksums.keys() != set(self.scenario_ids):
            raise ValueError("The checksums are not for the same scenarios as the ids.")
        return self

    def check(self, scenario: Scenario) -> None:
        """Raise if the set has another checksum for the scenario."""
        if self.checksums and self.checksums[scenario.id] != scenario.checksum:
            raise ValueError(
                f"{scenario.id} has the checksum {scenario.checksum}, but the set {self.name}"
                f" has {self.checksums[scenario.id]}."
            )


def logs_sha256(logs: Iterable[Path]) -> str:
    """Return one checksum for the names and the content of the logs."""
    digest = hashlib.sha256()
    for log in sorted(logs):
        with open(log, "rb") as file:
            digest.update(hashlib.file_digest(file, "sha256").digest() + log.name.encode() + b"\0")
    return digest.hexdigest()
