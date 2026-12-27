"""The benchmark scenario: gold fields that a score needs and the Investigator never sees."""

from __future__ import annotations

from enum import StrEnum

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
    # No command prints the result of one held-out case, so that tuning cannot fit to it.
    held_out: bool = False
    scenario_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_ids(self) -> ScenarioSet:
        if len(set(self.scenario_ids)) < len(self.scenario_ids):
            raise ValueError("The set names a scenario more than one time.")
        return self
