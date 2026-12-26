"""Commands of the Investigation loop: python -m postmortem.investigation --help."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import TypeAdapter

from ..config import Settings
from ..evidence import EvidenceStore
from .loop import investigate, replay
from .model_client import ScriptedModel
from .records import Hypothesis, ModelTurn, ToolResult, Trajectory
from .tools import EVIDENCE_TAGS, InvestigationTools

_SHORT_LINES = 3
_SHORT_CHARS = 160


def main(arguments: Sequence[str] | None = None) -> int:
    options = _parser().parse_args(arguments)
    try:
        return options.command(options)
    except (LookupError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def _run(options: argparse.Namespace) -> int:
    path = options.save or Settings.from_env().trajectory_dir / f"{options.script.stem}.json"
    if path.resolve() == options.script.resolve():
        raise ValueError(f"The Trajectory would replace the script {path}. Use --save.")
    turns = TypeAdapter(list[ModelTurn]).validate_json(options.script.read_bytes())
    with _tools(options.logs) as tools:
        trajectory = investigate(ScriptedModel(turns), tools)
    trajectory.save(path)
    _print(trajectory)
    print(f"Trajectory saved to {path}")
    return 0


def _replay(options: argparse.Namespace) -> int:
    with _tools(options.logs) as tools:
        trajectory = replay(Trajectory.load(options.trajectory), tools)
    _print(trajectory)
    print("The replay gives the recorded Steps and result.")
    return 0


@contextmanager
def _tools(logs: Sequence[Path]) -> Iterator[InvestigationTools]:
    with (
        TemporaryDirectory(prefix="investigation-") as folder,
        EvidenceStore(folder) as store,
    ):
        for log in logs:
            with open(log, "rb") as stream:
                store.ingest(log.name, stream)
        # One log file holds one component until intake reads components from the lines (#89).
        yield InvestigationTools(store, components=sorted({log.stem for log in logs}))


def _print(trajectory: Trajectory) -> None:
    for number, step in enumerate(trajectory.steps, start=1):
        print(f"Step {number}  {step.ended_s:.1f} s")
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
        print("Result: Inconclusive Investigation")
        print(f"  reason          {result.reason}")
    steps = _count(len(trajectory.steps), "Step")
    calls = _count(trajectory.tool_call_count, "tool call")
    print(f"{steps}, {calls}, {trajectory.duration_s:.1f} s")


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


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m postmortem.investigation")
    commands = parser.add_subparsers(required=True)

    run = commands.add_parser("run", help="run a scripted Investigation, with no model")
    run.add_argument("script", type=Path, help="JSON list of model turns")
    run.add_argument(
        "--save", type=Path, help="file (SCRIPT.json in the folder that the trace page reads)"
    )
    run.set_defaults(command=_run)

    again = commands.add_parser("replay", help="replay a saved Trajectory and compare it")
    again.add_argument("trajectory", type=Path)
    again.set_defaults(command=_replay)
    for command in (run, again):
        command.add_argument("logs", type=Path, nargs="+", metavar="LOG", help="evidence log file")
    return parser


if __name__ == "__main__":
    # A log can hold characters that the Windows console code page does not have.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
