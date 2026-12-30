"""The parts that the commands of an Investigation share: evidence input and printed output."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..evidence import EvidenceStore, SourceSummary, format_time
from .records import (
    CitedLine,
    Failed,
    Features,
    Finding,
    Hypothesis,
    ModelCall,
    ToolResult,
    Trajectory,
)
from .tools import EVIDENCE_TAGS, InvestigationTools

_SHORT_LINES = 3
_SHORT_CHARS = 160


def add_switches(parser: argparse.ArgumentParser) -> None:
    """Add one option for each switch of the Investigator."""
    for name, field in Features.model_fields.items():
        option = f"--{name.replace('_', '-')}"
        parser.add_argument(option, action="store_true", help=field.description)


def features_of(options: argparse.Namespace) -> Features:
    return Features(**{name: getattr(options, name) for name in Features.model_fields})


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
def open_tools(
    logs: Sequence[Path], features: Features = Features()
) -> Iterator[InvestigationTools]:
    with open_store(logs) as (store, summaries):
        # The name of a log file is a component too, because many formats do not name one.
        components = {log.stem for log in logs}
        for each in summaries:
            components.update(each.components)
        yield InvestigationTools(store, sorted(components), features)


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
        print(f"  cited lines     {_cited(result.cited_lines)}")
        if chain := result.causal_chain:
            amplifying = [("amplifying", factor) for factor in chain.amplifying_conditions]
            for role, factor in (
                ("mechanism", chain.mechanism),
                ("trigger", chain.trigger),
                *amplifying,
            ):
                if factor:
                    print(f"  {role:<14}  {factor.statement} ({', '.join(factor.findings)})")
            print(f"  symptoms        {', '.join(chain.symptoms)}")
    else:
        failed = isinstance(result, Failed)
        print(f"Result: {'Failed' if failed else 'Inconclusive'} Investigation")
        if failed:
            print(f"  code            {result.code}")
        print(f"  reason          {result.reason}")
    if trajectory.findings:
        print("Findings", *map(_finding, trajectory.findings), sep="\n")
    steps = _count(len(trajectory.steps), "Step")
    calls = _count(trajectory.tool_call_count, "tool call")
    print(f"{steps}, {calls}, {trajectory.duration_s:.1f} s")
    if trajectory.model_calls:
        print(f"{_count(len(trajectory.model_calls), 'model call')}, USD {trajectory.cost_usd:f}")


def _finding(finding: Finding) -> str:
    start, end = format_time(finding.start), format_time(finding.end)
    time = f"{start} to {end}" if finding.start else "no time"
    return f"  {finding.id}  {time}  {finding.statement} ({_cited(finding.cited_lines)})"


def _cited(lines: Sequence[CitedLine]) -> str:
    return ", ".join(f"{cited.source}:{cited.line}" for cited in lines)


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
