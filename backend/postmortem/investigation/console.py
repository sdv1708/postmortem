"""The parts that the commands of an Investigation share: evidence input and printed output."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..evidence import EvidenceStore, SourceSummary
from .records import Failed, Hypothesis, ModelCall, ToolResult, Trajectory
from .tools import EVIDENCE_TAGS, InvestigationTools

_SHORT_LINES = 3
_SHORT_CHARS = 160
# One log with more names than this has request ids or threads, not services.
_MAX_COMPONENTS = 50


@contextmanager
def open_store(logs: Sequence[Path]) -> Iterator[tuple[EvidenceStore, list[SourceSummary]]]:
    """Ingest the logs into a temporary store."""
    with (
        # A virus scanner can hold a file open. That must not lose an Investigation that is paid.
        TemporaryDirectory(prefix="investigation-", ignore_cleanup_errors=True) as folder,
        EvidenceStore(folder) as store,
    ):
        summaries = []
        for log in logs:
            with open(log, "rb") as stream:
                summaries.append(store.ingest(log.name, stream))
        yield store, summaries


@contextmanager
def open_tools(logs: Sequence[Path]) -> Iterator[InvestigationTools]:
    with open_store(logs) as (store, summaries):
        # The name of a log file is a component too, because many formats do not name one.
        components = {log.stem for log in logs}
        for each in summaries:
            if len(each.components) <= _MAX_COMPONENTS:
                components.update(each.components)
        yield InvestigationTools(store, components=sorted(components))


def print_trajectory(trajectory: Trajectory) -> None:
    for number, step in enumerate(trajectory.steps, start=1):
        print(f"Step {number}  {step.ended_s:.1f} s")
        for call in step.turn.model_calls:
            print(f"  {_model_call(call)}")
        if step.turn.text:
            print(f"  {step.turn.text}")
        for index, call in enumerate(step.turn.tool_calls):
            print(f"  {call.name} {json.dumps(call.input, ensure_ascii=False)}")
            ran = index < len(step.results)
            print(_short(step.results[index]) if ran else "    not run: the Investigation ended")

    result = trajectory.result
    if isinstance(result, Hypothesis):
        print("Result: RCA Hypothesis")
        print(f"  component       {result.component}")
        print(f"  fault category  {result.fault_category}")
        print(f"  onset time      {result.onset_time.isoformat()}")
        print(f"  statement       {result.statement}")
        cited = ", ".join(f"{cited.source}:{cited.line}" for cited in result.cited_lines)
        print(f"  cited lines     {cited}")
    else:
        failed = isinstance(result, Failed)
        print(f"Result: {'Failed' if failed else 'Inconclusive'} Investigation")
        if failed:
            print(f"  code            {result.code}")
        print(f"  reason          {result.reason}")
    steps = _count(len(trajectory.steps), "Step")
    calls = _count(trajectory.tool_call_count, "tool call")
    print(f"{steps}, {calls}, {trajectory.duration_s:.1f} s")
    if trajectory.model_calls:
        print(f"{_count(len(trajectory.model_calls), 'model call')}, USD {trajectory.cost_usd:f}")


def _model_call(call: ModelCall) -> str:
    text = f"{call.model}, attempt {call.attempt}, {call.latency_s:.1f} s"
    if call.input_tokens or not call.error_code:
        text += (
            f", {call.input_tokens:,} input tokens ({call.cached_tokens:,} cached,"
            f" {call.cache_write_tokens:,} written to the cache),"
            f" {call.output_tokens:,} output tokens, stop: {call.stop_reason},"
            f" USD {call.cost_usd:f}"
        )
    if call.error_code:
        text += f", error: {call.error_code}: {' '.join(call.error_message.split())}"
    return text


def _short(result: ToolResult) -> str:
    lines = [line for line in result.text.splitlines() if line not in EVIDENCE_TAGS]
    short = [
        line if len(line) <= _SHORT_CHARS else f"{line[:_SHORT_CHARS]}..."
        for line in lines[:_SHORT_LINES]
    ]
    if len(lines) > _SHORT_LINES:
        short.append(f"... {_count(len(lines) - _SHORT_LINES, 'more line')}")
    if result.is_error:
        short[0] = f"error: {short[0]}"
    return "\n".join(f"    {line}" for line in short)


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"
