from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

import pytest

from postmortem.benchmark import Scenario, ScenarioSet, rcaeval
from postmortem.benchmark.__main__ import main

FIXTURE = Path(__file__).parent / "fixtures/rcaeval"
SCENARIO_SETS = Path(__file__).parents[1] / "scenario_sets"


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    with ZipFile("RE3-OB.zip", "w") as archive:
        for path in sorted(FIXTURE.rglob("*")):
            archive.write(path, path.relative_to(FIXTURE))
    md5 = hashlib.md5(Path("RE3-OB.zip").read_bytes()).hexdigest()
    monkeypatch.setitem(rcaeval.ARCHIVE_MD5, "RE3-OB.zip", md5)

    def run(*arguments: str) -> tuple[int, str, str]:
        code = main(arguments)
        out, err = capsys.readouterr()
        return code, out, err

    return run


@pytest.fixture
def ids(run) -> dict[str, str]:
    """The scenario id of each case path."""
    _, out, _ = run("cases", "RE3-OB.zip")
    return {path: id for id, path in re.findall(r"^(\S+)  (\S+/\d+)$", out, re.M)}


def test_cases_lists_each_case_with_an_id_and_skips_other_files(run, ids):
    assert list(ids) == [
        "RE3-OB/cartservice_f1/1",
        "RE3-OB/emailservice_f5/2",
        "RE3-OB/ts-route-service_f3_1/1",
    ]
    assert len(set(ids.values())) == 3


def test_an_archive_with_another_md5_is_rejected(run):
    with ZipFile("RE3-OB.zip", "a") as archive:
        archive.writestr("RE3-OB/cartservice_f1/1/extra.txt", "changed")

    code, out, err = run("cases", "RE3-OB.zip")

    assert (code, out) == (2, "")
    assert "md5" in err


def test_a_container_log_is_in_time_order_with_the_original_messages(run, ids):
    id = ids["RE3-OB/cartservice_f1/1"]

    code, _, _ = run("convert", "RE3-OB.zip", "--id", id, "--out", "out")

    evidence = Path("out/evidence") / id
    assert code == 0
    assert sorted(path.name for path in evidence.iterdir()) == [
        "cartservice.log",
        "emailservice.log",
        "frontend.log",
    ]
    assert (evidence / "cartservice.log").read_bytes().decode() == (
        "2024-01-15T21:24:02.000000400Z AddItemAsync called, quantity=0\n"
        "2024-01-15T21:24:02.000000500Z System.FormatException: bad quantity\n"
        "   at cartservice.AddItem(String userId)\n"
        "   at cartservice.Startup, line 42\n"
        "2024-01-15T21:24:04.000000000Z GetCartAsync called\n"
    )
    assert (evidence / "frontend.log").read_bytes().decode() == (
        "2024-01-15T21:23:59.123456789Z GET /cart ✓\n"
        '2024-01-15T21:24:01.000000000Z {"message":"request started","severity":"debug"}\n'
    )


def test_the_ground_truth_holds_the_gold_fields_apart_from_the_evidence(run, ids):
    id = ids["RE3-OB/cartservice_f1/1"]
    run("convert", "RE3-OB.zip", "--id", id, "--out", "out")

    truth = Scenario.load(Path(f"out/ground_truth/{id}.json"))

    assert truth.root_cause_component == "cartservice"
    assert truth.components == ("cartservice", "emailservice", "frontend")
    assert truth.fault_category == "code_defect"
    assert truth.onset_time == datetime(2024, 1, 15, 21, 24, tzinfo=timezone.utc)
    assert truth.onset_tolerance_s == 60
    assert truth.provenance.case == "RE3-OB/cartservice_f1/1"
    assert [path for path in Path("out/evidence").rglob("*.json")] == []


def test_a_second_batch_folder_keeps_the_correct_component_and_fault(run, ids):
    id = ids["RE3-OB/ts-route-service_f3_1/1"]
    run("convert", "RE3-OB.zip", "--id", id, "--out", "out")

    truth = Scenario.load(Path(f"out/ground_truth/{id}.json"))

    assert (truth.root_cause_component, truth.provenance.fault_type) == ("ts-route-service", "f3")


def test_the_evidence_and_the_ids_do_not_reveal_the_component_or_the_fault(run, ids):
    cases = {"RE3-OB/cartservice_f1/1": "cartservice", "RE3-OB/emailservice_f5/2": "emailservice"}
    selected = [argument for case in cases for argument in ("--id", ids[case])]
    run("convert", "RE3-OB.zip", *selected, "--out", "out")

    names = []
    for case, component in cases.items():
        id = ids[case]
        assert re.fullmatch(r"re3-\d{10}", id)
        files = list((Path("out/evidence") / id).iterdir())
        names.append({path.name for path in files})
        for text in [*(path.name for path in files), *(path.read_text("utf-8") for path in files)]:
            assert not re.search(rf"{component}_f\d|\bf[1-5]\b|RE3-OB", text)
    # Cases with other answers have the same file names, so a name cannot point to an answer.
    assert names[0] == names[1]


def test_a_set_file_selects_the_cases_to_convert(run, ids, tmp_path):
    selected = sorted(ids.values())[:2]
    (tmp_path / "set.json").write_text(
        json.dumps({"name": "dev", "description": "Two cases.", "scenario_ids": selected})
    )

    code, _, _ = run("convert", "RE3-OB.zip", "--set", "set.json", "--out", "out")

    assert code == 0
    assert sorted(path.stem for path in Path("out/ground_truth").iterdir()) == selected


def test_an_unknown_id_prints_one_error_line(run):
    code, out, err = run("convert", "RE3-OB.zip", "--id", "re3-0", "--out", "out")

    assert (code, out) == (2, "")
    assert "re3-0" in err
    assert "Traceback" not in err


def test_the_development_set_names_5_cases():
    development = ScenarioSet.load(SCENARIO_SETS / "re3-ob-dev.json")

    assert len(development.scenario_ids) == 5
    assert all(re.fullmatch(r"re3-\d{10}", id) for id in development.scenario_ids)
