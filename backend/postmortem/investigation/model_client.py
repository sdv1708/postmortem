"""The interface between the Investigation loop and a model, with its retries (ADR 0048)."""

from __future__ import annotations

import random
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from .records import ErrorCode, ModelCall, ModelTurn, Record, Step

MAX_ATTEMPTS = 5
_FIRST_WAIT_S = 2
# The same request would get the same error again.
_FINAL = {ErrorCode.QUOTA_SPENT, ErrorCode.REQUEST_REJECTED}


class ToolDefinition(Record):
    name: str
    description: str
    input_schema: dict[str, Any]


class StaticPrefix(Record):
    """The start of each model request. It never changes in an Investigation, so it can be cached."""

    system: str
    tools: tuple[ToolDefinition, ...]


class ModelClient(Protocol):
    def next_turn(self, prefix: StaticPrefix, steps: Sequence[Step]) -> ModelTurn:
        """Make one attempt at the next turn, given all the Steps so far.

        Raises ModelCallError if the attempt gives no turn.
        """
        ...


class ModelCallError(RuntimeError):
    """One attempt gave no turn that the loop can use. The record needs an error code."""

    def __init__(self, call: ModelCall, retry_after_s: float | None = None) -> None:
        super().__init__(call.error_message)
        self.call = call
        self.retry_after_s = retry_after_s


def call_model(
    model: ModelClient,
    prefix: StaticPrefix,
    steps: Sequence[Step],
    seconds_left: Callable[[], float],
    sleep: Callable[[float], None],
) -> ModelTurn:
    """Return the next turn with a record of each attempt, or a turn with only failed attempts."""
    calls: list[ModelCall] = []
    while True:
        try:
            turn = model.next_turn(prefix, steps)
        except ModelCallError as error:
            calls.append(error.call)
            wait_s = error.retry_after_s
            if wait_s is None:
                # Random, so that parallel Investigations do not all retry at the same time.
                wait_s = _FIRST_WAIT_S * 2 ** (len(calls) - 1) * random.uniform(0.5, 1)
            if (
                error.call.error_code not in _FINAL
                and len(calls) < MAX_ATTEMPTS
                and wait_s < seconds_left()
            ):
                sleep(wait_s)
                continue
            turn = ModelTurn()
        numbered = (
            call.model_copy(update={"attempt": number})
            for number, call in enumerate((*calls, *turn.model_calls), start=1)
        )
        return turn.model_copy(update={"model_calls": tuple(numbered)})


class ScriptEndedError(ValueError):
    """The script has no turn left, and the Investigation did not end."""


class ScriptedModel:
    """A model client that returns prepared turns."""

    def __init__(self, turns: Sequence[ModelTurn]) -> None:
        self._turns = turns

    def next_turn(self, prefix: StaticPrefix, steps: Sequence[Step]) -> ModelTurn:
        if len(steps) >= len(self._turns):
            raise ScriptEndedError(
                f"The script ended after {len(self._turns)} turn(s) with no conclusion."
            )
        return self._turns[len(steps)]
