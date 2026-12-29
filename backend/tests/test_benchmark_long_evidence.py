from __future__ import annotations

import json
import re
from collections import Counter
from datetime import timedelta
from pathlib import Path

import pytest

from postmortem.benchmark import Scenario, ScenarioSet
from postmortem.benchmark.__main__ import main
from postmortem.evidence import EvidenceStore

SET_FILE = Path(__file__).parents[1] / "scenario_sets/long-evidence.json"
SEEDS = (1, 2, 3)
IDS = tuple(f"long-{seed}-10000" for seed in SEEDS)


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    folder = tmp_path_factory.mktemp("long")
    selection = [part for scenario_id in IDS for part in ("--id", scenario_id)]
    assert main(["generate", *selection, "--out", str(folder)]) == 0
    return folder


def load(folder, scenario_id) -> tuple[Scenario, dict[str, list[str]]]:
    logs = sorted((folder / "evidence" / scenario_id).iterdir())
    lines = {log.name: log.read_text(encoding="utf-8").splitlines() for log in logs}
    return Scenario.load(folder / f"ground_truth/{scenario_id}.json"), lines


def gold_texts(folder, scenario_id) -> list[str]:
    scenario, lines = load(folder, scenario_id)
    return [lines[gold.source][gold.line - 1] for gold in scenario.gold_lines]


def test_the_same_seed_gives_the_same_files(folder, tmp_path):
    main(["generate", "--id", IDS[0], "--out", str(tmp_path)])

    files = [path.relative_to(tmp_path) for path in tmp_path.rglob("*") if path.is_file()]
    assert len(files) > 2
    for file in files:
        assert (tmp_path / file).read_bytes() == (folder / file).read_bytes()


@pytest.mark.parametrize("scenario_id", IDS)
def test_the_logs_have_the_exact_size_and_one_file_for_each_component(folder, scenario_id):
    scenario, lines = load(folder, scenario_id)

    assert scenario.line_count == sum(map(len, lines.values())) == 10_000
    assert set(lines) == {f"{component}.log" for component in scenario.components}
    assert scenario.tier == "long_evidence"


@pytest.mark.parametrize("scenario_id", IDS)
def test_intake_reads_each_line_in_several_formats(folder, tmp_path, scenario_id):
    scenario, lines = load(folder, scenario_id)
    formats = set()
    with EvidenceStore(tmp_path) as store:
        for name in lines:
            with open(folder / "evidence" / scenario_id / name, "rb") as stream:
                summary = store.ingest(name, stream)
            assert summary.parse_rate == 1
            # A name that intake finds and the scenario does not have makes an answer invalid.
            assert set(summary.components) <= set(scenario.components)
            formats |= set(summary.formats)
            times = [line.time for line in store.fetch(name, 1, summary.line_count)]
            assert times == sorted(times)
        gold = [store.fetch(each.source, each.line, each.line)[0] for each in scenario.gold_lines]
    assert len(formats) >= 4
    # The first gold line is the cause, in the log of the faulty component at the Onset Time.
    assert gold[0].source == f"{scenario.root_cause_component}.log"
    assert abs(gold[0].time - scenario.onset_time) < timedelta(seconds=1)
    assert [each.time for each in gold] == sorted(each.time for each in gold)
    assert len({each.source for each in gold}) >= 3
    # A round time would give the gold lines away.
    assert all(each.time.microsecond for each in gold)


@pytest.mark.parametrize("scenario_id", IDS)
def test_no_other_line_has_the_message_of_a_gold_line(folder, scenario_id):
    _, lines = load(folder, scenario_id)
    everything = [line for log in lines.values() for line in log]

    for text in gold_texts(folder, scenario_id):
        message = text[40:]
        assert len(message) >= 25
        assert sum(message in line for line in everything) == 1


def test_the_seeds_give_different_faults(folder):
    truths = [load(folder, scenario_id)[0] for scenario_id in IDS]

    assert len({truth.root_cause_component for truth in truths}) == 3
    assert len({truth.fault_category for truth in truths}) == 3


def test_the_size_changes_only_the_traffic(folder, tmp_path):
    main(["generate", "--id", "long-1-100000", "--out", str(tmp_path)])

    small, large = load(folder, "long-1-10000")[0], load(tmp_path, "long-1-100000")[0]
    facts = ("onset_time", "root_cause_component", "fault_category")
    assert [getattr(small, fact) for fact in facts] == [getattr(large, fact) for fact in facts]
    assert gold_texts(folder, small.id) == gold_texts(tmp_path, large.id)
    assert small.gold_lines != large.gold_lines


def test_the_gold_lines_are_early_in_the_middle_or_late(folder):
    # Each log covers the same hour.
    minutes = [load(folder, scenario_id)[0].onset_time.minute for scenario_id in IDS]

    assert 9 <= minutes[0] <= 15 and 27 <= minutes[1] <= 33 and 45 <= minutes[2] <= 51


def test_the_failures_start_after_the_onset(folder):
    scenario, lines = load(folder, IDS[0])
    errors = [line for line in lines["order-service.log"] if " ERROR " in line]
    onset = scenario.onset_time.strftime("%Y-%m-%dT%H:%M:%S")

    before = sum(line < onset for line in errors)
    # Healthy traffic also has errors, so the first error is not the answer.
    assert 0 < before < len(errors) / 3


@pytest.mark.parametrize("scenario_id", IDS)
def test_a_count_of_the_errors_does_not_name_the_faulty_component(folder, scenario_id):
    scenario, lines = load(folder, scenario_id)

    errors = {name: sum("ERROR" in line for line in log) for name, log in lines.items()}

    assert max(errors, key=errors.get) != f"{scenario.root_cause_component}.log"


@pytest.mark.parametrize("scenario_id", IDS)
def test_a_warning_or_a_failed_request_alone_does_not_name_the_cause(folder, scenario_id):
    scenario, lines = load(folder, scenario_id)

    for component in ("inventory-service", "order-db", "order-service", "payment-service"):
        assert sum("WARN" in line for line in lines[f"{component}.log"]) >= 3
    first = next(line for line in lines["api-gateway.log"] if "level=error" in line)
    onset = f"{scenario.onset_time - timedelta(minutes=2):%Y-%m-%dT%H:%M:%S}"
    assert first.removeprefix("ts=") < onset


@pytest.mark.parametrize("scenario_id", IDS)
def test_a_rare_line_alone_does_not_name_the_cause(folder, scenario_id):
    _, lines = load(folder, scenario_id)

    def template(line):
        return re.sub(r"\b[0-9a-f]{12}\b|\d+", "#", line)

    counts = Counter(template(line) for log in lines.values() for line in log)
    gold = {template(text) for text in gold_texts(folder, scenario_id)}
    single = {each for each, count in counts.items() if count == 1}
    assert len(single - gold) > len(single & gold)


def test_the_faulty_component_has_no_later_release(folder):
    _, lines = load(folder, "long-3-10000")

    releases = [line for line in lines["payment-service.log"] if " INFO release " in line]
    assert "release 5.3.0" in releases[-1]


def test_the_set_proves_its_scenarios_with_checksums(tmp_path, capsys):
    whole = ScenarioSet.load(SET_FILE)
    assert len(whole.scenario_ids) == 9
    checksums = {each: whole.checksums[each] for each in IDS}
    path = tmp_path / "set.json"

    def generate(checksums):
        fields = {"name": "s", "description": "d", "scenario_ids": IDS, "checksums": checksums}
        path.write_text(json.dumps(fields))
        return main(["generate", "--set", str(path), "--out", str(tmp_path / "out")])

    assert generate(checksums) == 0
    capsys.readouterr()
    assert generate({**checksums, IDS[1]: "0" * 64}) == 2
    # The author of a changed generator needs the new checksum.
    assert checksums[IDS[1]] in capsys.readouterr().out


@pytest.mark.parametrize(
    "scenario_id", ["long-1", "long-01-10000", "long-1-9999", "re3-0000000001"]
)
def test_an_id_that_names_no_seed_and_size_is_an_error(tmp_path, capsys, scenario_id):
    assert main(["generate", "--id", scenario_id, "--out", str(tmp_path / "out")]) == 2
    assert "long-SEED-LINES" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_nine_seeds_give_each_incident_at_each_position(tmp_path):
    ids = [f"long-{seed}-10000" for seed in range(1, 10)]
    main(["generate", *(part for each in ids for part in ("--id", each)), "--out", str(tmp_path)])

    truths = [load(tmp_path, scenario_id)[0] for scenario_id in ids]
    assert all(len(truth.gold_lines) == 4 for truth in truths)
    kinds = {(truth.root_cause_component, truth.onset_time.minute // 18) for truth in truths}
    assert len(kinds) == 9
