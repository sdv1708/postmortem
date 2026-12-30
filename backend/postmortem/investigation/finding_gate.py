"""The checks of the Finding Gate that need no model (ADR 0046)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta

from ..evidence import EvidenceLine, EvidenceStore, format_time
from .records import CausalChain, CitedLine, Finding

_SENDS = 3
# Many logs have whole seconds, and a model can round a time.
_TOLERANCE = timedelta(seconds=1)
# The proof of a mechanism can come after the symptoms, so its trigger counts too. An
# amplifying condition can begin at any time.
_CAUSES = ("mechanism", "trigger")


class GateError(ValueError):
    """A check failed. The message names the check and says what to fix."""


class FindingGate:
    """Records the Findings of one Investigation."""

    def __init__(self, store: EvidenceStore, line_counts: Mapping[str, int]) -> None:
        self._store = store
        self._line_counts = line_counts
        self._recorded: dict[str, Finding] = {}
        # The cited lines of each recorded Finding that have a time.
        self._timed: dict[str, list[EvidenceLine]] = {}
        self._rejections: Counter[str] = Counter()

    @property
    def findings(self) -> tuple[Finding, ...]:
        return tuple(self._recorded.values())

    def record(self, finding: Finding) -> None:
        if finding.id in self._recorded:
            raise GateError(f"Finding {finding.id} is already recorded. Select another id.")
        closed = f"Do not send {finding.id} again. Continue without it."
        if self._rejections[finding.id] == _SENDS:
            raise GateError(f"The gate rejected Finding {finding.id} {_SENDS} times. {closed}")
        problem = self._citation_problem(finding.cited_lines)
        timed = [] if problem else self._timed_lines(finding.cited_lines)
        problem = problem or _time_problem(finding, timed)
        if problem:
            self._rejections[finding.id] += 1
            left = _SENDS - self._rejections[finding.id]
            times = f"{left} time{'' if left == 1 else 's'}"
            rest = f"You can send {finding.id} again {times}." if left else closed
            raise GateError(f"Finding {finding.id} is not recorded. {problem} {rest}")
        self._recorded[finding.id] = finding
        self._timed[finding.id] = timed

    def check(self, chain: CausalChain) -> tuple[CitedLine, ...]:
        """Check that the Findings and their order support the chain. Return their cited lines."""
        causes = (id for _, factor in chain.factors for id in factor.findings)
        used = dict.fromkeys((*causes, *chain.symptoms))
        unknown = [id for id in used if id not in self._recorded]
        if unknown:
            raise GateError(
                f"The finding check failed: no Finding {' or '.join(unknown)} is recorded."
                f" Recorded Findings: {', '.join(self._recorded) or 'none'}. Use these ids, or"
                " record the Finding first."
            )
        parts = (factor.findings for role, factor in chain.factors if role in _CAUSES)
        self._check_order([id for part in parts for id in part], chain.symptoms)
        cited = (line for id in used for line in self._recorded[id].cited_lines)
        return tuple(dict.fromkeys(cited))

    def _check_order(self, causes: Sequence[str], symptoms: Sequence[str]) -> None:
        """Reject a cause that begins after the symptoms on each clock that both have."""
        cause, effect = self._starts(causes), self._starts(symptoms)
        shared = [clock for clock in cause if clock in effect]
        if shared and all(cause[clock] - effect[clock] > _TOLERANCE for clock in shared):
            begins, fails = format_time(cause[shared[0]]), format_time(effect[shared[0]])
            raise GateError(
                "The order check failed: the first cause line with a comparable time is at"
                f" {begins}, after the first symptom at {fails}. The mechanism and the trigger are"
                " the cause. Record an earlier sign of it, or correct the Findings of each role."
            )

    def _starts(self, ids: Sequence[str]) -> dict[str | None, datetime]:
        """The earliest time on each clock. A log with no known zone has its own clock."""
        starts: dict[str | None, datetime] = {}
        for line in (line for id in ids for line in self._timed[id]):
            clock = line.source if line.time_uncertain else None
            starts[clock] = min(line.time, starts.get(clock, line.time))
        return starts

    def _citation_problem(self, cited_lines: Iterable[CitedLine]) -> str | None:
        found = (
            missing_line(cited.source, cited.line, self._line_counts[cited.source])
            for cited in cited_lines
        )
        missing = " ".join(filter(None, found))
        if not missing:
            return None
        return f"The citation check failed: {missing} Cite lines that you read."

    def _timed_lines(self, cited_lines: Iterable[CitedLine]) -> list[EvidenceLine]:
        lines = (
            line
            for cited in dict.fromkeys(cited_lines)
            for line in self._store.fetch(cited.source, cited.line, cited.line)
        )
        return sorted((line for line in lines if line.time), key=lambda line: line.time)


def missing_line(source: str, number: int, count: int) -> str | None:
    """Return the problem if the source has no line with this number."""
    if 1 <= number <= count:
        return None
    return f"{source} has {count} lines, so line {number} does not exist."


def _time_problem(finding: Finding, timed: Sequence[EvidenceLine]) -> str | None:
    if not timed:
        if finding.start is finding.end is None:
            return None
        return "The time check failed: no cited line has a time. Set start and end to null."
    first, last = timed[0].time, timed[-1].time
    if _agree(finding.start, first) and _agree(finding.end, last):
        return None
    return (
        f"The time check failed: the cited lines are from {format_time(first)} to"
        f" {format_time(last)}. Correct start and end, or cite the first line and the last line"
        " of the period that you state."
    )


def _agree(stated: datetime | None, actual: datetime) -> bool:
    return stated is not None and abs(stated - actual) <= _TOLERANCE
