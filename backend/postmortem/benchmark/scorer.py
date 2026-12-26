"""Compares answers with the ground truth of a Scenario. No model takes part (ADR 0050)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import timedelta
from enum import StrEnum
from pathlib import Path

from pydantic import ValidationError

from ..investigation import Hypothesis, Inconclusive, Record, validation_problems
from . import rcaeval
from .scenario import Scenario


class Answer(Record):
    """What a system concludes about one Scenario, with the best hypothesis first."""

    scenario_id: str
    hypotheses: tuple[Hypothesis, ...]
    inconclusive: Inconclusive | None = None


class Outcome(StrEnum):
    ANSWERED = "answered"
    EMPTY = "empty"
    INCONCLUSIVE = "inconclusive"
    INVALID = "invalid"


class Score(Record):
    outcome: Outcome
    strict_match: bool = False
    component_match_at_1: bool = False
    component_match_at_3: bool = False
    problem: str | None = None

    @property
    def counts(self) -> dict[str, int]:
        """The columns of the table, as 1 or 0."""
        return {
            "strict_match": int(self.strict_match),
            "component_match_at_1": int(self.component_match_at_1),
            "component_match_at_3": int(self.component_match_at_3),
            "empty": int(self.outcome is Outcome.EMPTY),
            "inconclusive": int(self.outcome is Outcome.INCONCLUSIVE),
            "invalid": int(self.outcome is Outcome.INVALID),
        }


def score(answer: Answer, scenario: Scenario) -> Score:
    if answer.scenario_id != scenario.id:
        raise ValueError(f"The answer is for {answer.scenario_id!r}, not for {scenario.id!r}.")
    named = dict.fromkeys(hypothesis.component for hypothesis in answer.hypotheses)
    unknown = [repr(component) for component in named if component not in scenario.components]
    if unknown:
        problem = f"The scenario has no component {', '.join(unknown)}."
        return Score(outcome=Outcome.INVALID, problem=problem)
    if answer.inconclusive:
        return Score(outcome=Outcome.INCONCLUSIVE)
    if not answer.hypotheses:
        return Score(outcome=Outcome.EMPTY)

    top = answer.hypotheses[0]
    correct = [each.component == scenario.root_cause_component for each in answer.hypotheses]
    onset_error = abs(top.onset_time - scenario.onset_time)
    return Score(
        outcome=Outcome.ANSWERED,
        strict_match=correct[0]
        and top.fault_category == scenario.fault_category
        and onset_error <= timedelta(seconds=scenario.onset_tolerance_s),
        component_match_at_1=correct[0],
        component_match_at_3=any(correct[:3]),
    )


class ScoredFile(Score):
    answer: str


class ScoreReport(Record):
    """The file for a program."""

    scenario_id: str
    notes: tuple[str, ...]
    totals: dict[str, int]
    scores: tuple[ScoredFile, ...]

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")


def score_files(paths: Sequence[Path], scenario: Scenario) -> ScoreReport:
    scores = [ScoredFile(answer=str(path), **dict(_score_file(path, scenario))) for path in paths]
    totals = Counter(answers=len(scores))
    for each in scores:
        totals.update(each.counts)
    return ScoreReport(
        scenario_id=scenario.id,
        notes=(rcaeval.CATEGORY_NOTE,) if scenario.provenance.dataset == rcaeval.DATASET else (),
        totals=totals,
        scores=tuple(scores),
    )


def _score_file(path: Path, scenario: Scenario) -> Score:
    try:
        answer = Answer.model_validate_json(path.read_bytes())
    except ValidationError as error:
        return Score(outcome=Outcome.INVALID, problem=validation_problems(error))
    try:
        return score(answer, scenario)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from None
