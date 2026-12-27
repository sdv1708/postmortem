"""Commands of the benchmark scenarios: python -m postmortem.benchmark --help."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from ..config import Settings
from ..investigation import Failed, investigate
from ..investigation.console import open_tools, print_trajectory
from ..investigation.openai_model import OpenAIModel
from .rcaeval import open_archive
from .scenario import Scenario, ScenarioSet
from .scorer import Answer, Outcome, ScoreReport, score, score_files, total_scores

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


def _investigate(options: argparse.Namespace) -> int:
    settings = Settings.from_env()
    model = OpenAIModel(settings.llm_base_url, settings.llm_api_key, settings.llm_model)
    # Each mistake must show before the first paid call. The ground truth goes to the scorer only.
    scenario = Scenario.load(options.scenarios / "ground_truth" / f"{options.id}.json")
    logs = sorted((options.scenarios / "evidence" / options.id).glob("*.log"))
    if {log.stem for log in logs} != set(scenario.components):
        raise ValueError(f"The evidence logs of {scenario.id} are not the logs of its components.")
    settings.trajectory_dir.mkdir(parents=True, exist_ok=True)
    time = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}"
    path = settings.trajectory_dir / f"{scenario.id}-{time}.json"
    with open_tools(logs) as tools:
        trajectory = investigate(model, tools)
        trajectory.save(path)
    print_trajectory(trajectory)
    print(f"Trajectory saved to {path}\n")
    if isinstance(trajectory.result, Failed):
        print("No score: a Failed Investigation has no Answer.")
        return 1
    answer = Answer.from_result(scenario.id, trajectory.result)
    _print(total_scores({path.name: score(answer, scenario)}, scenario))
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

    live = commands.add_parser(
        "investigate", help="investigate one scenario with the configured model. This costs money"
    )
    live.add_argument("id", metavar="ID", help="scenario id")
    live.add_argument(
        "--scenarios",
        type=Path,
        default=Path(".benchmark"),
        help="folder that convert wrote (.benchmark)",
    )
    live.set_defaults(command=_investigate)

    scored = commands.add_parser("score", help="score answers against one scenario, with no model")
    scored.add_argument("ground_truth", type=Path, help="ground-truth file of the scenario")
    scored.add_argument("answers", type=Path, nargs="+", metavar="ANSWER", help="answer file")
    scored.add_argument(
        "--out",
        type=Path,
        default=Path(".benchmark/score.json"),
        help="JSON score file (.benchmark/score.json)",
    )
    scored.set_defaults(command=_score)
    return parser


if __name__ == "__main__":
    # A path can hold characters that the Windows console code page does not have.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
