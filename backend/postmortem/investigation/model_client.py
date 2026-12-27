"""The interface between the Investigation loop and a model (ADR 0048)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from .records import ModelTurn, Record, Step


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
        """Return the next turn of the model, given all the Steps so far."""
        ...


class ModelCallError(RuntimeError):
    """The provider gave no turn that the loop can use."""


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
