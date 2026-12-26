"""Commands of the benchmark scenarios: python -m postmortem.benchmark --help."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .rcaeval import open_archive
from .scenario import ScenarioSet


def main(arguments: Sequence[str] | None = None) -> int:
    options = _parser().parse_args(arguments)
    try:
        return options.command(options)
    except (LookupError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def _cases(options: argparse.Namespace) -> int:
    with open_archive(options.archive) as archive:
        for scenario_id, case in archive.cases.items():
            print(f"{scenario_id}  {case.path}")
        print(f"{len(archive.cases)} cases. The case names hold the answers.")
    return 0


def _convert(options: argparse.Namespace) -> int:
    ids = options.ids or ScenarioSet.load(options.set).scenario_ids
    with open_archive(options.archive) as archive:
        for scenario_id in ids:
            scenario = archive.convert(scenario_id, options.out)
            print(f"{scenario_id}  {len(scenario.components)} logs")
    print(f"Evidence      {options.out / 'evidence'}")
    print(f"Ground truth  {options.out / 'ground_truth'}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m postmortem.benchmark")
    commands = parser.add_subparsers(required=True)
    archive = argparse.ArgumentParser(add_help=False)
    archive.add_argument("archive", type=Path, help="RCAEval RE3 archive, such as RE3-OB.zip")

    cases = commands.add_parser("cases", parents=[archive], help="list the cases of an archive")
    cases.set_defaults(command=_cases)

    convert = commands.add_parser(
        "convert", parents=[archive], help="convert cases to scenarios with hidden ground truth"
    )
    selection = convert.add_mutually_exclusive_group(required=True)
    selection.add_argument(
        "--id", dest="ids", action="append", metavar="ID", help="scenario id; repeat for more"
    )
    selection.add_argument("--set", type=Path, help="scenario set file")
    convert.add_argument(
        "--out", type=Path, default=Path(".benchmark"), help="output folder (.benchmark)"
    )
    convert.set_defaults(command=_convert)
    return parser


if __name__ == "__main__":
    # A path can hold characters that the Windows console code page does not have.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
