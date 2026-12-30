"""Commands of the Investigation loop: python -m postmortem.investigation --help."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import TypeAdapter

from ..config import Settings
from .console import open_tools, print_trajectory
from .loop import investigate, replay
from .model_client import ScriptedModel
from .records import Features, ModelTurn, Trajectory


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
    features = Features(log_templates=options.log_templates)
    with open_tools(options.logs, features) as tools:
        trajectory = investigate(ScriptedModel(turns), tools)
    trajectory.save(path)
    print_trajectory(trajectory)
    print(f"Trajectory saved to {path}")
    return 0


def _replay(options: argparse.Namespace) -> int:
    recorded = Trajectory.load(options.trajectory)
    with open_tools(options.logs, recorded.features) as tools:
        trajectory = replay(recorded, tools)
    print_trajectory(trajectory)
    print("The replay gives the recorded Steps and result.")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m postmortem.investigation")
    commands = parser.add_subparsers(required=True)

    run = commands.add_parser("run", help="run a scripted Investigation, with no model")
    run.add_argument("script", type=Path, help="JSON list of model turns")
    run.add_argument(
        "--save", type=Path, help="file (SCRIPT.json in the folder that the trace page reads)"
    )
    run.add_argument("--log-templates", action="store_true", help="add the Log Template tool")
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
