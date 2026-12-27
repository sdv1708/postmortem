"""The interface between the Investigation loop and a model (ADR 0048)."""

from __future__ import annotations

import random
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from .records import ModelCall, ModelTurn, Record, Step

MAX_ATTEMPTS = 5
_FIRST_WAIT_S = 2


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
    """One attempt gave no turn that the loop can use."""

    def __init__(
        self, call: ModelCall, *, can_retry: bool = True, retry_after_s: float | None = None
    ) -> None:
        super().__init__(call.error_message)
        self.call = call
        self.can_retry = can_retry
        self.retry_after_s = retry_after_s


def next_turn(
    model: ModelClient,
    prefix: StaticPrefix,
    steps: Sequence[Step],
    seconds_left: Callable[[], float],
    sleep: Callable[[float], None],
) -> ModelTurn:
    """Return the next turn with a record of each attempt, or a turn with only failed attempts."""
    failed: list[ModelCall] = []
    while True:
        try:
            turn = model.next_turn(prefix, steps)
        except ModelCallError as error:
            attempt = len(failed) + 1
            failed.append(error.call.model_copy(update={"attempt": attempt}))
            wait_s = error.retry_after_s
            if wait_s is None:
                # Random, so that parallel Investigations do not all retry at the same time.
                wait_s = _FIRST_WAIT_S * 2 ** (attempt - 1) * random.uniform(0.5, 1)
            if not error.can_retry or attempt == MAX_ATTEMPTS or wait_s >= seconds_left():
                return ModelTurn(model_calls=tuple(failed))
            sleep(wait_s)
        else:
            if not failed:
                return turn
            (call,) = turn.model_calls
            last = call.model_copy(update={"attempt": len(failed) + 1})
            return turn.model_copy(update={"model_calls": (*failed, last)})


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
