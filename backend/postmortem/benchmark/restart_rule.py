"""A baseline with no diagnosis: it blames the first component that restarts (ADR 0051)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import PurePath

from ..investigation import FaultCategory, ModelTurn, StaticPrefix, Step, ToolCall

NAME = "restart-rule"

# The start and shutdown messages of the RE3 services: Python, Go, and .NET, then Node.js and Spring.
_RESTART = (
    r"(?i)^\S+Z (\*\*\* shutting down|starting |info: microsoft\.hosting\.lifetime"
    r"|npm verb title npm start|.* : (closing org\.springframework|start(ing|ed) \w+application ))"
)
_ROW = re.compile(r"^(?P<source>.+?):(?P<line>\d+): (?P<time>\S+)", re.MULTILINE)


class RestartRule:
    """A model client that searches for a restart, then proposes the earliest match."""

    def next_turn(self, prefix: StaticPrefix, steps: Sequence[Step]) -> ModelTurn:
        if not steps:
            search = dict.fromkeys(("source", "start", "end", "cursor")) | {"pattern": _RESTART}
            return ModelTurn(tool_calls=(ToolCall(name="lines_search", input=search),))
        rows = _ROW.finditer(steps[0].results[0].text)
        row = min(rows, key=lambda row: row["time"], default=None)
        if row is None:
            return ModelTurn(text="No component restarts.")
        hypothesis = {
            "component": PurePath(row["source"]).stem,
            "fault_category": FaultCategory.CODE_DEFECT.value,
            "onset_time": row["time"],
            "statement": "This component restarts, and no other rule applies.",
            "cited_lines": [{"source": row["source"], "line": int(row["line"])}],
        }
        return ModelTurn(tool_calls=(ToolCall(name="hypothesis_propose", input=hypothesis),))
