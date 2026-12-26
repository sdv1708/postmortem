"""Commands of the benchmark scenarios: python -m postmortem.benchmark --help."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .rcaeval import open_archive
from .scenario import Scenario, ScenarioSet
from .scorer import Outcome, ScoreReport, score_files

_HEADERS = {
    "strict_match": "strict",
    "component_match_at_1": "component@1",
    "component_match_at_3": "component@3",
    "empty": "empty",
    "inconclusive": "inconclusive",
    "invalid": "invalid",
}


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


def _score(options: argparse.Namespace) -> int:
    inputs = {path.resolve() for path in (options.ground_truth, *options.answers)}
    if len(inputs) <= len(options.answers):
        raise ValueError("The command names a file more than one time.")
    if options.out.resolve() in inputs:
        raise ValueError(f"{options.out} is an input. Give a different file to --out.")
    report = score_files(options.answers, Scenario.load(options.ground_truth))
    report.save(options.out)
    _print(report)
    print(f"Score file saved to {options.out}")
    return 0


def _print(report: ScoreReport) -> None:
    rows = {each.answer_file: each.counts for each in report.scores}
    width = max(map(len, ("answer", *rows)))
    print(f"Scenario {report.scenario_id}\n")
    print(f"{'answer':<{width}}", *_HEADERS.values(), sep="  ")
    for name, counts in (*rows.items(), ("total", report.totals)):
        cells = (f"{counts[key]:>{len(header)}}" for key, header in _HEADERS.items())
        print(f"{name:<{width}}", *cells, sep="  ")
    print()
    for each in report.scores:
        if each.outcome is Outcome.INVALID:
            print(f"{each.answer_file} is invalid: {'; '.join(each.problem.splitlines())}")
    for note in report.notes:
        print(note)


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

    score = commands.add_parser("score", help="score answers against one scenario, with no model")
    score.add_argument("ground_truth", type=Path, help="ground-truth file of the scenario")
    score.add_argument("answers", type=Path, nargs="+", metavar="ANSWER", help="answer file")
    score.add_argument(
        "--out",
        type=Path,
        default=Path(".benchmark/score.json"),
        help="JSON score file (.benchmark/score.json)",
    )
    score.set_defaults(command=_score)
    return parser


if __name__ == "__main__":
    # A path can hold characters that the Windows console code page does not have.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
