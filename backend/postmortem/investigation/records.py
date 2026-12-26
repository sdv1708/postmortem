"""The typed records of an Investigation. Together they are the Trajectory file format."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class FaultCategory(StrEnum):
    CODE_DEFECT = "code_defect"
    CONFIGURATION_ERROR = "configuration_error"
    RESOURCE_EXHAUSTION = "resource_exhaustion"
    NETWORK_FAULT = "network_fault"
    DEPENDENCY_FAILURE = "dependency_failure"


class CitedLine(Record):
    source: str
    line: int


class Hypothesis(Record):
    component: str
    fault_category: FaultCategory
    onset_time: AwareDatetime
    statement: str
    cited_lines: tuple[CitedLine, ...]


class ToolCall(Record):
    name: str
    input: dict[str, Any]


class ToolResult(Record):
    text: str
    is_error: bool = False


class ModelTurn(Record):
    """What the model returned: free text, tool calls, or both."""

    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()


class Step(Record):
    """One model turn and the results of its calls. A call that a limit stopped has no result.

    Both times are seconds from the start: when the turn arrived and when the last call ended.
    """

    turn: ModelTurn
    results: tuple[ToolResult, ...]
    answered_s: float
    ended_s: float


class Limits(Record):
    tool_calls: int = Field(default=40, ge=1)
    seconds: float = Field(default=600, gt=0)

    def __str__(self) -> str:
        return f"{self.tool_calls} tool calls and {self.seconds / 60:g} minutes"


class Inconclusive(Record):
    reason: str


class Trajectory(Record):
    limits: Limits
    steps: tuple[Step, ...]
    result: Hypothesis | Inconclusive

    def save(self, path: Path) -> None:
        path.write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> Trajectory:
        return cls.model_validate_json(path.read_bytes())
