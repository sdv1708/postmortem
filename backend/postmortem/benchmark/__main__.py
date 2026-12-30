"""Commands of the benchmark scenarios: python -m postmortem.benchmark --help."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from ..config import Settings
from ..evidence import TemplateOrder, intake_table, template_table
from ..investigation import Failed, Features, Trajectory, investigate
from ..investigation.console import open_store, open_tools, print_trajectory
from ..investigation.openai_model import OpenAIModel
from . import long_evidence, restart_rule
from .baseline_chain import ChainRun, run_chain
from .rcaeval import open_archive
from .scenario import Scenario, ScenarioSet, Tier
from .scorer import Answer, Outcome, ScoreReport, score, score_files, total_scores
from .sweep import Sweep, SweepPlan, SweepStoppedError, Version, code_state
from .sweep_report import comparison_report, sweep_report, table_report

# With no handler, Python prints the warnings of the Baseline Chain. They can name the result of a
# held-out case.
logging.getLogger("postmortem").addHandler(logging.NullHandler())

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
    with open_archive(options.archive) as archive:
        selected = options.ids or options.set
        named = _selection(options).scenario_ids if selected else tuple(archive.cases)
        # A set can name cases of more than one archive.
        found = [each for each in named if each in archive.cases] if options.set else named
        if not found:
            raise ValueError(f"The archive has no case of {options.set}.")
        for scenario_id in found:
            scenario = archive.convert(scenario_id, options.out)
            print(f"{scenario_id}  {len(scenario.components)} logs", flush=True)
    print(f"{len(found)} cases converted.", end="")
    missing = len(named) - len(found)
    print(f" The archive does not have {missing} cases of the set." if missing else "")
    print(f"Evidence      {options.out / 'evidence'}")
    print(f"Ground truth  {options.out / 'ground_truth'}")
    return 0


def _generate(options: argparse.Namespace) -> int:
    selection = _selection(options)
    for scenario_id in selection.scenario_ids:
        scenario = long_evidence.generate(scenario_id, options.out)
        print(f"{scenario_id}  {scenario.line_count:,} lines  {scenario.checksum}", flush=True)
        selection.check(scenario)
    proof = " Each checksum matches the set." if selection.checksums else ""
    print(f"{len(selection.scenario_ids)} scenarios generated.{proof}")
    return 0


def _intake(options: argparse.Namespace) -> int:
    cases, warnings = {}, []
    for scenario_id in _selection(options).scenario_ids:
        _, logs = _load_case(options.scenarios, scenario_id)
        with open_store(logs) as (_, summaries):
            cases[scenario_id] = summaries
        for each in summaries:
            warnings += [f"warning: {scenario_id} {each.source}: {text}" for text in each.warnings]
    if len(cases) == 1:
        print(intake_table("source", {each.source: [each] for each in summaries}))
    else:
        print(intake_table("scenario", cases))
    print(*warnings, sep="\n", end="\n" if warnings else "")
    return 0


def _templates(options: argparse.Namespace) -> int:
    _, logs = _load_case(options.scenarios, options.id)
    with open_store(logs) as (store, summaries):
        page = store.templates(
            order=TemplateOrder(options.order), component=options.component, limit=options.limit
        )
    print(template_table(page))
    lines = sum(each.line_count for each in summaries)
    templates = sum(each.template_count for each in summaries)
    print(f"{options.id} has {lines:,} lines and {templates:,} Log Templates.")
    return 0


def _investigate(options: argparse.Namespace) -> int:
    settings = Settings.from_env()
    model = OpenAIModel(settings.llm_base_url, settings.llm_api_key, settings.llm_model)
    # Each mistake must show before the first paid call. The ground truth goes to the scorer only.
    scenario, logs = _load_case(options.scenarios, options.id)
    settings.trajectory_dir.mkdir(parents=True, exist_ok=True)
    time = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}"
    path = settings.trajectory_dir / f"{scenario.id}-{time}.json"
    with open_tools(logs, Features(log_templates=options.log_templates)) as tools:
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


def _sweep(options: argparse.Namespace) -> int:
    # Each mistake must show before the first paid call.
    version = Version.load(options.version)
    selection = _selection(options)
    cases = {name: _load_case(options.scenarios, name) for name in sorted(selection.scenario_ids)}
    for case, _ in cases.values():
        selection.check(case)
    # A person can select the gold lines of a real case later, and that must not make a new plan.
    scenarios = tuple(
        case.model_copy(update={"gold_lines": None}) if case.tier is Tier.REAL_TELEMETRY else case
        for case, _ in cases.values()
    )
    plan = SweepPlan(
        version=version,
        repeats=options.repeats,
        scenarios=scenarios,
        held_out=selection.held_out,
    )
    sweep = Sweep.start(options.out, plan)
    if sweep.results:
        print(f"Stored results: {len(sweep.results)} of {len(plan.keys)}. They do not run again.")
    if sweep.pending:
        model = _model(version, Settings.from_env())

        def investigate_case(scenario_id: str) -> Trajectory | ChainRun:
            if version.baseline_chain:
                return run_chain(model, cases[scenario_id][1], version.baseline_chain)
            # A new evidence store for each Investigation, so none can see the state of another.
            with open_tools(cases[scenario_id][1], version.features) as tools:
                return investigate(model, tools)

        try:
            for result in sweep.run(investigate_case, code_state(), options.parallel):
                if plan.held_out:
                    print(f"{len(sweep.results)} of {len(plan.keys)} done", flush=True)
                    continue
                match = ", correct component" if result.component_match_at_1 else ""
                match = ", strict match" if result.strict_match else match
                print(
                    f"{result.scenario_id}  repeat {result.repeat}  {result.outcome}{match}  Steps {result.steps}"
                    f"  USD {result.cost_usd:f}  {result.latency_s:.1f} s",
                    flush=True,
                )
        except KeyboardInterrupt:
            raise SweepStoppedError("Stopped. Run the same command again to resume.") from None
    print(f"\n{sweep_report([sweep])}")
    return 0


def _report(options: argparse.Namespace) -> int:
    print(sweep_report([Sweep.load(folder) for folder in options.folders]))
    return 0


def _table(options: argparse.Namespace) -> int:
    print(table_report([Sweep.load(folder) for folder in options.folders]))
    return 0


def _compare(options: argparse.Namespace) -> int:
    print(comparison_report(Sweep.load(options.before), Sweep.load(options.after)))
    return 0


def _selection(options: argparse.Namespace) -> ScenarioSet:
    if options.set:
        return ScenarioSet.load(options.set)
    ids = tuple(dict.fromkeys(options.ids))
    return ScenarioSet(name="ids", description="From the command line.", scenario_ids=ids)


def _load_case(folder: Path, scenario_id: str) -> tuple[Scenario, list[Path]]:
    """Return a Scenario and its evidence logs."""
    path = folder / "ground_truth" / f"{scenario_id}.json"
    scenario = Scenario.load(path)
    if scenario.id != scenario_id:
        raise ValueError(f"{path} holds the scenario {scenario.id}.")
    logs = sorted((folder / "evidence" / scenario_id).glob("*.log"))
    if {log.stem for log in logs} != set(scenario.components):
        raise ValueError(f"The evidence logs of {scenario.id} are not the logs of its components.")
    scenario.check_evidence(logs)
    return scenario, logs


def _model(version: Version, settings: Settings) -> restart_rule.RestartRule | OpenAIModel:
    name = version.models.investigator
    if name == restart_rule.NAME and not version.baseline_chain:
        return restart_rule.RestartRule()
    return OpenAIModel(settings.llm_base_url, settings.llm_api_key, name)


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


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise ValueError(text)
    return number


def _add_selection(
    command: argparse.ArgumentParser,
    required: bool,
    id_help: str = "scenario id; repeat for more",
) -> None:
    choice = command.add_mutually_exclusive_group(required=required)
    choice.add_argument("--id", dest="ids", action="append", metavar="ID", help=id_help)
    choice.add_argument("--set", type=Path, help="scenario set file")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m postmortem.benchmark")
    commands = parser.add_subparsers(required=True)
    archive = argparse.ArgumentParser(add_help=False)
    archive.add_argument("archive", type=Path, help="RCAEval RE3 archive, such as RE3-OB.zip")

    converted = argparse.ArgumentParser(add_help=False)
    converted.add_argument(
        "--scenarios",
        type=Path,
        default=Path(".benchmark"),
        help="folder that convert wrote (.benchmark)",
    )

    cases = commands.add_parser("cases", parents=[archive], help="list the cases of an archive")
    cases.set_defaults(command=_cases)

    convert = commands.add_parser(
        "convert",
        parents=[archive],
        help="convert cases to scenarios with hidden ground truth. With no selection, all cases",
    )
    _add_selection(convert, required=False)
    convert.add_argument(
        "--out", type=Path, default=Path(".benchmark"), help="output folder (.benchmark)"
    )
    convert.set_defaults(command=_convert)

    generate = commands.add_parser(
        "generate", help="generate long-evidence scenarios, and compare them with their checksums"
    )
    _add_selection(generate, required=True, id_help="long-SEED-LINES; repeat for more")
    generate.add_argument(
        "--out", type=Path, default=Path(".benchmark"), help="output folder (.benchmark)"
    )
    generate.set_defaults(command=_generate)

    intake = commands.add_parser(
        "intake", parents=[converted], help="print the intake report of scenarios, with no model"
    )
    _add_selection(intake, required=True)
    intake.set_defaults(command=_intake)

    templates = commands.add_parser(
        "templates",
        parents=[converted],
        help="print the Log Templates of one scenario, with no model",
    )
    templates.add_argument("id", metavar="ID", help="scenario id")
    templates.add_argument(
        "--order",
        choices=[order.value for order in TemplateOrder],
        default=TemplateOrder.COUNT.value,
        help="first_time puts the newest template first (count)",
    )
    templates.add_argument("--component", help="show the templates of one component")
    templates.add_argument("--limit", type=_positive, default=50, help="templates (50)")
    templates.set_defaults(command=_templates)

    live = commands.add_parser(
        "investigate",
        parents=[converted],
        help="investigate one scenario with the configured model. This costs money",
    )
    live.add_argument("id", metavar="ID", help="scenario id")
    live.add_argument("--log-templates", action="store_true", help="add the Log Template tool")
    live.set_defaults(command=_investigate)

    sweep = commands.add_parser(
        "sweep",
        parents=[converted],
        help="run or resume one version on a set of scenarios. A live model costs money",
    )
    _add_selection(sweep, required=True)
    sweep.add_argument("version", type=Path, help="version file, such as versions/gpt-6-luna.json")
    sweep.add_argument(
        "--repeats", type=_positive, default=1, help="Investigations of each scenario (1)"
    )
    sweep.add_argument(
        "--parallel", type=_positive, default=4, help="Investigations at one time, at most (4)"
    )
    sweep.add_argument(
        "--out", type=Path, required=True, help="folder of the Sweep. An existing one resumes"
    )
    sweep.set_defaults(command=_sweep)

    report = commands.add_parser(
        "report", help="show the Sweeps of the splits apart and together, with no model"
    )
    report.add_argument("folders", type=Path, nargs="+", metavar="FOLDER", help="Sweep folder")
    report.set_defaults(command=_report)

    table = commands.add_parser(
        "table", help="show one row for each version on the same scenarios, with no model"
    )
    table.add_argument("folders", type=Path, nargs="+", metavar="FOLDER", help="Sweep folder")
    table.set_defaults(command=_table)

    compare = commands.add_parser(
        "compare", help="compare 2 Sweeps with paired differences, with no model"
    )
    compare.add_argument("before", type=Path, help="folder of the first Sweep")
    compare.add_argument("after", type=Path, help="folder of the second Sweep")
    compare.set_defaults(command=_compare)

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
