"""The checks of the Finding Gate that need no model (ADR 0046)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

from ..evidence import EvidenceLine, EvidenceStore, format_time
from .records import CausalChain, CitedLine, Finding

_SENDS = 3
# Many logs have whole seconds, and a model can round a time.
_TOLERANCE = timedelta(seconds=1)


class FindingGate:
    """Records the Findings of one Investigation. A failed check raises ValueError."""

    def __init__(self, store: EvidenceStore, line_counts: Mapping[str, int]) -> None:
        self._store = store
        self._line_counts = line_counts
        self._recorded: dict[str, Finding] = {}
        # The earliest cited line of each recorded Finding that has a time.
        self._first_lines: dict[str, EvidenceLine] = {}
        self._rejections: Counter[str] = Counter()

    @property
    def findings(self) -> tuple[Finding, ...]:
        return tuple(self._recorded.values())

    def record(self, finding: Finding) -> None:
        if finding.id in self._recorded:
            raise ValueError(f"Finding {finding.id} is already recorded. Select another id.")
        closed = f"Do not send {finding.id} again. Continue without it."
        if self._rejections[finding.id] == _SENDS:
            raise ValueError(f"The gate rejected Finding {finding.id} {_SENDS} times. {closed}")
        problem, timed = self._citation_problem(finding.cited_lines), []
        if not problem:
            timed = self._timed_lines(finding.cited_lines)
            problem = _time_problem(finding, timed)
        if problem:
            self._rejections[finding.id] += 1
            left = _SENDS - self._rejections[finding.id]
            times = f"{left} time{'' if left == 1 else 's'}"
            rest = f"You can send {finding.id} again {times}." if left else closed
            raise ValueError(f"Finding {finding.id} is not recorded. {problem} {rest}")
        self._recorded[finding.id] = finding
        if timed:
            self._first_lines[finding.id] = timed[0]

    def check(self, chain: CausalChain) -> tuple[CitedLine, ...]:
        """Check that the Findings and their order support the chain. Return their cited lines."""
        causes = {"mechanism": chain.mechanism, "trigger": chain.trigger}
        factors = [factor for factor in (*causes.values(), *chain.amplifying_conditions) if factor]
        used = dict.fromkeys(id for factor in factors for id in factor.findings)
        used |= dict.fromkeys(chain.symptoms)
        unknown = [id for id in used if id not in self._recorded]
        if unknown:
            raise ValueError(
                f"The finding check failed: no Finding {' or '.join(unknown)} is recorded."
                f" Recorded Findings: {', '.join(self._recorded) or 'none'}. Use these ids, or"
                " record the Finding first."
            )
        for role, factor in causes.items():
            if factor:
                self._check_order(role, factor.findings, chain.symptoms)
        cited = (line for id in used for line in self._recorded[id].cited_lines)
        return tuple(dict.fromkeys(cited))

    def _check_order(self, role: str, causes: Sequence[str], symptoms: Sequence[str]) -> None:
        """Reject a cause if each of its Findings begins after one symptom."""
        for symptom in symptoms:
            if all(self._begins_after(cause, symptom) for cause in causes):
                time = min(self._first_lines[cause].time for cause in causes)
                raise ValueError(
                    f"The order check failed: the {role} begins at {format_time(time)}, after the"
                    f" symptom {symptom} at {format_time(self._first_lines[symptom].time)}. Record"
                    " an earlier sign of the cause, or correct the roles."
                )

    def _begins_after(self, cause: str, symptom: str) -> bool:
        first, second = self._first_lines.get(cause), self._first_lines.get(symptom)
        if not first or not second:
            return False
        # Times with an unknown zone can be compared in one log only.
        if first.source != second.source and (first.time_uncertain or second.time_uncertain):
            return False
        return first.time - second.time > _TOLERANCE

    def _citation_problem(self, cited_lines: Sequence[CitedLine]) -> str | None:
        missing = [
            missing_line(cited.source, cited.line, self._line_counts[cited.source])
            for cited in cited_lines
            if not 1 <= cited.line <= self._line_counts[cited.source]
        ]
        if not missing:
            return None
        return f"The citation check failed: {' '.join(missing)} Cite lines that you read."

    def _timed_lines(self, cited_lines: Sequence[CitedLine]) -> list[EvidenceLine]:
        """Return the cited lines that have a time, with the earliest one first."""
        lines = (
            line
            for cited in cited_lines
            for line in self._store.fetch(cited.source, cited.line, cited.line)
        )
        return sorted((line for line in lines if line.time), key=lambda line: line.time)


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


def missing_line(source: str, number: int, count: int) -> str:
    return f"{source} has {count} lines, so line {number} does not exist."
