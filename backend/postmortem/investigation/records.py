"""The typed records of an Investigation. Together they are the Trajectory file format."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)
from pydantic_core import from_json, to_json


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class FileRecord(Record):
    """A record that one JSON file holds."""

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Another program can read the folder at any time, so it must not see half a file.
        partial = path.with_name(f"{path.name}.partial")
        partial.write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
        partial.replace(path)

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.model_validate_json(path.read_bytes())


def validation_problems(error: ValidationError) -> str:
    """One line for each field that is wrong."""
    return "\n".join(
        f"{'.'.join(map(str, problem['loc'])) or 'input'}:"
        f" {problem['msg'].removeprefix('Value error, ')}"
        for problem in error.errors()
    )


class FaultCategory(StrEnum):
    CODE_DEFECT = "code_defect"
    CONFIGURATION_ERROR = "configuration_error"
    RESOURCE_EXHAUSTION = "resource_exhaustion"
    NETWORK_FAULT = "network_fault"
    DEPENDENCY_FAILURE = "dependency_failure"


class CitedLine(Record):
    source: str
    line: int


class Finding(Record):
    """A cited observation that passed the code checks of the Finding Gate."""

    id: str
    statement: str
    # The times of the first and the last cited line. None if no cited line has a time.
    start: AwareDatetime | None
    end: AwareDatetime | None
    cited_lines: tuple[CitedLine, ...]


class CausalFactor(Record):
    """A part of the cause, with the ids of the Findings that show it."""

    statement: str
    findings: tuple[str, ...]


class CausalChain(Record):
    mechanism: CausalFactor
    trigger: CausalFactor | None
    amplifying_conditions: tuple[CausalFactor, ...]
    # The ids of the Findings that show the effect.
    symptoms: tuple[str, ...]
    # True if no cited line with a comparable time shows the cause before the first symptom.
    late_cause: bool = False

    @property
    def factors(self) -> list[tuple[str, CausalFactor]]:
        """The role and the content of each part that has a statement."""
        amplifying = (("amplifying", each) for each in self.amplifying_conditions)
        parts = (("mechanism", self.mechanism), ("trigger", self.trigger), *amplifying)
        return [(role, factor) for role, factor in parts if factor]


class Hypothesis(Record):
    component: str
    fault_category: FaultCategory
    onset_time: AwareDatetime
    statement: str
    cited_lines: tuple[CitedLine, ...]
    # None if the Investigator had no Finding tool.
    causal_chain: CausalChain | None = None


class ToolCall(Record):
    name: str
    # Malformed arguments, which are not a JSON object, stay as the text that the model wrote.
    input: dict[str, Any] | str


class ToolResult(Record):
    text: str
    is_error: bool = False


class ErrorCode(StrEnum):
    """Why an attempt of a model call gave no turn, or why an Investigation failed."""

    RATE_LIMITED = "rate_limited"
    QUOTA_SPENT = "quota_spent"
    TIMEOUT = "timeout"
    CONNECTION_FAILED = "connection_failed"
    PROVIDER_ERROR = "provider_error"
    INPUT_TOO_LONG = "input_too_long"
    REQUEST_REJECTED = "request_rejected"
    OUTPUT_TRUNCATED = "output_truncated"
    REPLY_UNUSABLE = "reply_unusable"
    MALFORMED_TOOL_CALLS = "malformed_tool_calls"


class ModelCall(Record):
    """One attempt at a provider. The input tokens include the cached and the cache-write tokens.

    The tokens and the cost are 0 when the provider reported no usage.
    """

    model: str
    attempt: int = Field(default=1, ge=1)
    latency_s: float
    input_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    stop_reason: str | None = None
    # A Decimal, so that the total is exactly the sum of the records.
    cost_usd: Decimal = Decimal(0)
    error_code: ErrorCode | None = None
    error_message: str = ""


class ModelTurn(Record):
    """What the model returned: free text, tool calls, or both.

    If each attempt failed, the turn has only the records of the attempts.
    """

    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    # Empty when no provider made the turn.
    model_calls: tuple[ModelCall, ...] = ()

    @model_validator(mode="after")
    def _check_json(self) -> ModelTurn:
        # A turn that a file cannot hold must fail before it runs, or the Trajectory is lost.
        from_json(to_json(self.model_dump(), inf_nan_mode="constants"), allow_inf_nan=False)
        return self


class Step(Record):
    """One model turn and the results of its calls. A call that a limit stopped has no result.

    The times are seconds from the start: when the turn arrived, then when each call ended.
    """

    turn: ModelTurn
    results: tuple[ToolResult, ...]
    times_s: tuple[float, ...] = Field(min_length=1)

    @property
    def ended_s(self) -> float:
        return self.times_s[-1]


class Limits(Record):
    tool_calls: int = Field(default=40, ge=1)
    seconds: float = Field(default=600, gt=0)
    malformed_calls: int = Field(default=5, ge=1)

    def __str__(self) -> str:
        return f"{self.tool_calls} tool calls and {self.seconds / 60:g} minutes"


class Features(Record):
    """The switches of the optional parts of the Investigator."""

    log_templates: bool = Field(default=False, description="add the Log Template tool")
    findings: bool = Field(default=False, description="add the Finding tool and its gate")


class Inconclusive(Record):
    reason: str


class Failed(Record):
    """The Investigation stopped on an error, so it says nothing about the evidence."""

    code: ErrorCode
    reason: str


class Trajectory(FileRecord):
    limits: Limits
    # An older file has no switches.
    features: Features = Features()
    steps: tuple[Step, ...] = Field(min_length=1)
    findings: tuple[Finding, ...] = ()
    result: Hypothesis | Inconclusive | Failed

    @property
    def tool_call_count(self) -> int:
        """The calls that ran."""
        return sum(len(step.results) for step in self.steps)

    @property
    def duration_s(self) -> float:
        return self.steps[-1].ended_s

    @property
    def model_calls(self) -> tuple[ModelCall, ...]:
        return tuple(call for step in self.steps for call in step.turn.model_calls)

    @property
    def cost_usd(self) -> Decimal:
        return sum((call.cost_usd for call in self.model_calls), Decimal(0))
