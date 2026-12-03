"""Enforce retrieval, token and call limits during causal analysis. A failed role may
retry with validation feedback while successful roles keep their outputs. An
exhausted repair or budget ends the stage with a diagnostic code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, TypeVar


REASONING_BUDGET_VERSION = "causal-budget-2"


# Failures record a code and role without including raw evidence.

# Runtime Reasoning Gate codes.
GATE_SCHEMA_INVALID = "schema_invalid"
GATE_CHALLENGE_COVERAGE_INCOMPLETE = "challenge_coverage_incomplete"
GATE_RANKING_COVERAGE_INCOMPLETE = "ranking_coverage_incomplete"
GATE_UNCITED_COUNTERCLAIM = "uncited_counterclaim"
GATE_DUPLICATE_HYPOTHESIS = "duplicate_hypothesis"
GATE_MISSING_DIMENSIONAL_RATIONALE = "missing_dimensional_rationale"
GATE_LIMIT_EXCEEDED = "limit_exceeded"
GATE_CITATION_INTEGRITY_FAILURE = "citation_integrity_failure"

GATE_CODES: frozenset[str] = frozenset(
    {
        GATE_SCHEMA_INVALID,
        GATE_CHALLENGE_COVERAGE_INCOMPLETE,
        GATE_RANKING_COVERAGE_INCOMPLETE,
        GATE_UNCITED_COUNTERCLAIM,
        GATE_DUPLICATE_HYPOTHESIS,
        GATE_MISSING_DIMENSIONAL_RATIONALE,
        GATE_LIMIT_EXCEEDED,
        GATE_CITATION_INTEGRITY_FAILURE,
    }
)

# Terminal stage-failure codes.
FAILURE_REPAIR_EXHAUSTED = "repair_exhausted"
FAILURE_BUDGET_EXHAUSTED = "budget_exhausted"
# A structural violation that one role re-invocation could not plausibly fix
# (e.g. a forbidden second expansion round) fails immediately with this code.
FAILURE_LIMIT_EXCEEDED = "limit_exceeded"

FAILURE_CODES: frozenset[str] = frozenset(
    {FAILURE_REPAIR_EXHAUSTED, FAILURE_BUDGET_EXHAUSTED, FAILURE_LIMIT_EXCEEDED}
)


class ReasoningGateError(Exception):
    """Carry the contract violations that a role must address in a repair."""

    def __init__(self, code: str, errors: tuple[str, ...] | list[str]) -> None:
        self.code = code
        self.errors: tuple[str, ...] = tuple(errors)
        super().__init__(f"{code}: {'; '.join(self.errors)}")


class CausalAnalysisError(RuntimeError):
    """A terminal failure with a diagnostic code and the affected role."""

    def __init__(
        self,
        code: str,
        *,
        substep: str,
        detail: str,
        gate_code: str | None = None,
    ) -> None:
        self.code = code
        self.substep = substep
        self.detail = detail
        # The underlying gate code, when the terminal failure was a gate that a
        # repair could not resolve. Kept distinct from ``code`` so diagnostics can
        # show both "repair exhausted" and "...because the ranking gate failed".
        self.gate_code = gate_code
        super().__init__(f"causal analysis failed [{code}] at {substep}: {detail}")


@dataclass(frozen=True)
class ReasoningBudget:
    """Per-run limits on role calls, tokens, retrieved chunks and hypothesis counts."""

    max_initial_hypotheses: int = 5
    max_proposed_hypotheses: int = 0
    max_final_hypotheses: int = 5
    max_retrieval_chunks_per_role: int = 200
    max_input_tokens_per_role: int = 0
    max_output_tokens_per_role: int = 0
    max_calls_per_role: int = 12
    repair_calls_per_role: int = 1
    max_total_calls: int = 64

    def as_metadata(self) -> dict[str, int | str]:
        """Flatten the budget for Experiment Metadata storage."""
        return {
            "version": REASONING_BUDGET_VERSION,
            "max_initial_hypotheses": self.max_initial_hypotheses,
            "max_proposed_hypotheses": self.max_proposed_hypotheses,
            "max_final_hypotheses": self.max_final_hypotheses,
            "max_retrieval_chunks_per_role": self.max_retrieval_chunks_per_role,
            "max_input_tokens_per_role": self.max_input_tokens_per_role,
            "max_output_tokens_per_role": self.max_output_tokens_per_role,
            "max_calls_per_role": self.max_calls_per_role,
            "repair_calls_per_role": self.repair_calls_per_role,
            "max_total_calls": self.max_total_calls,
        }


DEFAULT_REASONING_BUDGET = ReasoningBudget()


@dataclass
class _RoleUsage:
    calls: int = 0
    repair_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    retrieval_chunks: int = 0


class BudgetLedger:
    """Track resource use and enforce the budget across one causal analysis."""

    def __init__(self, budget: ReasoningBudget) -> None:
        self._budget = budget
        self._roles: dict[str, _RoleUsage] = {}
        self._total_calls = 0

    @property
    def budget(self) -> ReasoningBudget:
        return self._budget

    def _usage(self, role: str) -> _RoleUsage:
        return self._roles.setdefault(role, _RoleUsage())

    def charge_call(self, role: str, substep: str) -> None:
        usage = self._usage(role)
        if usage.calls + 1 > self._budget.max_calls_per_role:
            raise CausalAnalysisError(
                FAILURE_BUDGET_EXHAUSTED,
                substep=substep,
                detail=(
                    f"role {role!r} exceeded its call budget of "
                    f"{self._budget.max_calls_per_role} (attempted {usage.calls + 1})"
                ),
            )
        if self._total_calls + 1 > self._budget.max_total_calls:
            raise CausalAnalysisError(
                FAILURE_BUDGET_EXHAUSTED,
                substep=substep,
                detail=(
                    f"stage exceeded its total call budget of "
                    f"{self._budget.max_total_calls} (attempted {self._total_calls + 1})"
                ),
            )
        usage.calls += 1
        self._total_calls += 1

    def charge_repair(self, role: str, substep: str) -> None:
        usage = self._usage(role)
        if usage.repair_calls + 1 > self._budget.repair_calls_per_role:
            raise CausalAnalysisError(
                FAILURE_BUDGET_EXHAUSTED,
                substep=substep,
                detail=(
                    f"role {role!r} exhausted its reserved repair budget of "
                    f"{self._budget.repair_calls_per_role} (attempted {usage.repair_calls + 1})"
                ),
            )
        if self._total_calls + 1 > self._budget.max_total_calls:
            raise CausalAnalysisError(
                FAILURE_BUDGET_EXHAUSTED,
                substep=substep,
                detail=(
                    f"stage exceeded its total call budget of "
                    f"{self._budget.max_total_calls} (attempted {self._total_calls + 1})"
                ),
            )
        usage.repair_calls += 1
        self._total_calls += 1

    def observe_usage(self, role: str, usage: dict | None, substep: str) -> None:
        """Charge provider-reported input and output tokens to the role."""
        if not usage:
            return
        role_usage = self._usage(role)
        role_usage.input_tokens += _read_tokens(usage, ("prompt_tokens", "input_tokens"))
        role_usage.output_tokens += _read_tokens(
            usage, ("completion_tokens", "output_tokens")
        )
        if (
            self._budget.max_input_tokens_per_role
            and role_usage.input_tokens > self._budget.max_input_tokens_per_role
        ):
            raise CausalAnalysisError(
                FAILURE_BUDGET_EXHAUSTED,
                substep=substep,
                detail=(
                    f"role {role!r} exceeded its input-token budget of "
                    f"{self._budget.max_input_tokens_per_role} "
                    f"(observed {role_usage.input_tokens} tokens)"
                ),
            )
        if (
            self._budget.max_output_tokens_per_role
            and role_usage.output_tokens > self._budget.max_output_tokens_per_role
        ):
            raise CausalAnalysisError(
                FAILURE_BUDGET_EXHAUSTED,
                substep=substep,
                detail=(
                    f"role {role!r} exceeded its output-token budget of "
                    f"{self._budget.max_output_tokens_per_role} "
                    f"(observed {role_usage.output_tokens} tokens)"
                ),
            )

    def observe_retrieval(
        self,
        role: str,
        chunk_count: int,
        substep: str,
        *,
        artifact_summary: str | None = None,
    ) -> None:
        """Bound a single retrieval's breadth for a role."""
        role_usage = self._usage(role)
        role_usage.retrieval_chunks = max(role_usage.retrieval_chunks, chunk_count)
        if chunk_count > self._budget.max_retrieval_chunks_per_role:
            detail = (
                f"role {role!r} retrieved {chunk_count} chunks, exceeding its retrieval "
                f"budget (max_retrieval_chunks_per_role) of "
                f"{self._budget.max_retrieval_chunks_per_role} chunks"
            )
            if artifact_summary:
                detail = f"{detail} ({artifact_summary})"
            detail = f"{detail}. Deselect or split oversized artifact(s) and start a new run."
            raise CausalAnalysisError(
                FAILURE_BUDGET_EXHAUSTED,
                substep=substep,
                detail=detail,
            )

    def snapshot(self) -> dict:
        """A JSON-safe summary of consumption for stage-event usage."""
        return {
            "total_calls": self._total_calls,
            "roles": {
                role: {
                    "calls": usage.calls,
                    "repair_calls": usage.repair_calls,
                    "input_tokens": usage.input_tokens,
                    "output_tokens": usage.output_tokens,
                    "retrieval_chunks": usage.retrieval_chunks,
                }
                for role, usage in sorted(self._roles.items())
            },
        }


def _read_tokens(usage: dict, keys: tuple[str, ...]) -> int:
    for key in keys:
        value = usage.get(key)
        if isinstance(value, (int, float)):
            return int(value)
    return 0


def append_repair_feedback(user: str, feedback: tuple[str, ...]) -> str:
    """Attach only deterministic validation errors when prompting the role for repair."""
    if not feedback:
        return user
    bullets = "\n".join(f"- {error}" for error in feedback)
    return (
        f"{user}\n\n"
        "The previous response was rejected by a deterministic validation gate. "
        "Correct exactly these problems and return only valid output:\n"
        f"{bullets}"
    )


T = TypeVar("T")


def targeted_repair(
    *,
    role: str,
    substep: str,
    ledger: BudgetLedger,
    produce: Callable[[tuple[str, ...]], T],
    validate: Callable[[T], None],
) -> T:
    """Retry a repairable validation failure once within the role's budget. A failed
    repair terminates the stage.
    """

    def attempt(feedback: tuple[str, ...]) -> T:
        output = produce(feedback)
        validate(output)
        return output

    ledger.charge_call(role, substep)
    try:
        return attempt(())
    except ReasoningGateError as first:
        ledger.charge_repair(role, substep)
        try:
            return attempt(first.errors)
        except ReasoningGateError as second:
            raise CausalAnalysisError(
                FAILURE_REPAIR_EXHAUSTED,
                substep=substep,
                detail="; ".join(second.errors),
                gate_code=second.code,
            ) from second
