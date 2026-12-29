"""The price and the request settings of each model, read from models.json."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Annotated

from pydantic import Field, TypeAdapter

from .records import Record

MODEL_TABLE = Path(__file__).parents[2] / "models.json"

_Usd = Annotated[Decimal, Field(ge=0)]


class LongPrompt(Record):
    """The factors on the price of a full request whose input is above a number of tokens."""

    above_input_tokens: int
    input_factor: Decimal
    output_factor: Decimal


class Price(Record):
    """USD for 1,000,000 tokens of each kind."""

    input: _Usd
    cached_input: _Usd
    cache_write: _Usd
    output: _Usd
    long_prompt: LongPrompt | None = None

    def cost_usd(
        self, *, input_tokens: int, cached_tokens: int, cache_write_tokens: int, output_tokens: int
    ) -> Decimal:
        """Return the exact cost of one model call. See ModelCall for the token counts."""
        uncached = input_tokens - cached_tokens - cache_write_tokens
        if uncached < 0:
            raise ValueError("The provider reports more cached tokens than input tokens.")
        input_usd = (
            uncached * self.input
            + cached_tokens * self.cached_input
            + cache_write_tokens * self.cache_write
        )
        output_usd = output_tokens * self.output
        if self.long_prompt and input_tokens > self.long_prompt.above_input_tokens:
            input_usd *= self.long_prompt.input_factor
            output_usd *= self.long_prompt.output_factor
        return (input_usd + output_usd) / 1_000_000


class ModelEntry(Record):
    usd_per_million_tokens: Price
    reasoning_effort: str | None = None


def load_model_entry(model: str) -> ModelEntry:
    table = TypeAdapter(dict[str, ModelEntry]).validate_json(MODEL_TABLE.read_bytes())
    if model not in table:
        raise ValueError(
            f"{MODEL_TABLE.name} has no price for the model {model!r}. Known: {', '.join(table)}."
        )
    return table[model]
