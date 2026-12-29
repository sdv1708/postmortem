"""Compares answers with the ground truth of a Scenario. No model takes part (ADR 0050)."""

from __future__ import annotations

import codecs
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import timedelta
from enum import StrEnum
from pathlib import Path

from pydantic import ValidationError
from pydantic_core import from_json

from ..investigation import FileRecord, Hypothesis, Inconclusive, Record, validation_problems
from . import rcaeval
from .scenario import Scenario


class Answer(Record):
    """What a system concludes about one Scenario, with the best hypothesis first."""

    scenario_id: str
    hypotheses: tuple[Hypothesis, ...]
    inconclusive: Inconclusive | None = None

    @classmethod
    def from_result(cls, scenario_id: str, result: Hypothesis | Inconclusive) -> Answer:
        if isinstance(result, Inconclusive):
            return cls(scenario_id=scenario_id, hypotheses=(), inconclusive=result)
        return cls(scenario_id=scenario_id, hypotheses=(result,))


class Outcome(StrEnum):
    ANSWERED = "answered"
    EMPTY = "empty"
    INCONCLUSIVE = "inconclusive"
    INVALID = "invalid"
    # These have no Answer, so only a Sweep gives them: a Failed Investigation, and a scenario
    # above the evidence limit of the Baseline Chain.
    FAILED = "failed"
    REJECTED = "rejected"


class Score(Record):
    outcome: Outcome
    strict_match: bool = False
    component_match_at_1: bool = False
    component_match_at_3: bool = False
    # The share of the gold lines that the first hypothesis cites. None if there are no gold lines
    # or no hypothesis to score.
    gold_line_recall: float | None = None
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
    _check_scenario(answer.scenario_id, scenario)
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
    component_matches = [
        each.component == scenario.root_cause_component for each in answer.hypotheses
    ]
    gold = set(scenario.gold_lines or ())
    onset_error = abs(top.onset_time - scenario.onset_time)
    return Score(
        outcome=Outcome.ANSWERED,
        strict_match=component_matches[0]
        and top.fault_category == scenario.fault_category
        and onset_error <= timedelta(seconds=scenario.onset_tolerance_s),
        component_match_at_1=component_matches[0],
        component_match_at_3=any(component_matches[:3]),
        gold_line_recall=len(gold.intersection(top.cited_lines)) / len(gold) if gold else None,
    )


class ScoredFile(Score):
    answer_file: str


class ScoreReport(FileRecord):
    """The scores of the answers to one Scenario, saved as JSON."""

    scenario_id: str
    notes: tuple[str, ...]
    totals: dict[str, int]
    scores: tuple[ScoredFile, ...]


def score_files(paths: Sequence[Path], scenario: Scenario) -> ScoreReport:
    return total_scores({str(path): _score_file(path, scenario) for path in paths}, scenario)


def total_scores(named: Mapping[str, Score], scenario: Scenario) -> ScoreReport:
    """Total the scores of the answers to one Scenario. Each key names the file of an answer."""
    scores = [ScoredFile(answer_file=name, **dict(each)) for name, each in named.items()]
    totals = Counter(answers=len(scores))
    for each in scores:
        totals.update(each.counts)
    return ScoreReport(
        scenario_id=scenario.id,
        notes=score_notes([scenario]),
        totals=totals,
        scores=tuple(scores),
    )


def score_notes(scenarios: Iterable[Scenario]) -> tuple[str, ...]:
    """Return the known limits of a score on these Scenarios."""
    is_rcaeval = any(each.provenance.dataset == rcaeval.DATASET for each in scenarios)
    return (rcaeval.CATEGORY_NOTE,) if is_rcaeval else ()


def _score_file(path: Path, scenario: Scenario) -> Score:
    # Windows PowerShell 5.1 writes a byte-order mark, which is not valid JSON.
    content = path.read_bytes().removeprefix(codecs.BOM_UTF8)
    try:
        fields = from_json(content)
    except ValueError as error:
        return Score(outcome=Outcome.INVALID, problem=f"Invalid JSON: {error}")
    if isinstance(fields, dict) and "scenario_id" in fields:
        # An answer in the wrong place is a mistake of the caller, also when it is invalid.
        try:
            _check_scenario(fields["scenario_id"], scenario)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from None
    try:
        answer = Answer.model_validate(fields)
    except ValidationError as error:
        return Score(outcome=Outcome.INVALID, problem=validation_problems(error))
    return score(answer, scenario)


def _check_scenario(scenario_id: object, scenario: Scenario) -> None:
    if scenario_id != scenario.id:
        raise ValueError(f"The answer is for {scenario_id!r}, not for {scenario.id!r}.")
