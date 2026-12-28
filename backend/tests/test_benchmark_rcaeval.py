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
from postmortem.investigation import CitedLine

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
        "ts-route-service.log",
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
    assert truth.components == (
        "cartservice",
        "emailservice",
        "frontend",
        "ts-route-service",
    )
    assert truth.fault_category == "code_defect"
    assert truth.onset_time == datetime(2024, 1, 15, 21, 24, tzinfo=timezone.utc)
    assert truth.onset_tolerance_s == 60
    assert truth.provenance.case == "RE3-OB/cartservice_f1/1"
    assert [path for path in Path("out/evidence").rglob("*.json")] == []


def test_a_second_conversion_keeps_the_gold_lines_of_a_person(run, ids):
    id = ids["RE3-OB/cartservice_f1/1"]
    run("convert", "RE3-OB.zip", "--id", id, "--out", "out")
    path = Path(f"out/ground_truth/{id}.json")
    gold = (CitedLine(source="cartservice.log", line=2),)
    Scenario.load(path).model_copy(update={"gold_lines": gold}).save(path)

    run("convert", "RE3-OB.zip", "--id", id, "--out", "out")

    assert Scenario.load(path).gold_lines == gold


@pytest.fixture
def convert_rows(tmp_path, monkeypatch):
    """Convert one case with these CSV rows, and return its log."""
    monkeypatch.chdir(tmp_path)

    def convert_rows(rows: str) -> str:
        with ZipFile("RE3-OB.zip", "w") as archive:
            archive.writestr("RE3-OB/adservice_f4/1/inject_time.txt", "1705353840")
            archive.writestr(
                "RE3-OB/adservice_f4/1/logs.csv", f"timestamp,container_name,message\n{rows}"
            )
        md5 = hashlib.md5(Path("RE3-OB.zip").read_bytes()).hexdigest()
        monkeypatch.setitem(rcaeval.ARCHIVE_MD5, "RE3-OB.zip", md5)
        with rcaeval.open_archive(Path("RE3-OB.zip")) as archive:
            (id,) = archive.cases
            archive.convert(id, Path("out"))
        (log,) = (Path("out/evidence") / id).iterdir()
        return log.read_text()

    return convert_rows


def test_a_message_longer_than_the_csv_default_limit_is_complete(convert_rows):
    message = "x" * 200_000

    assert convert_rows(f"1705353841000000000,adservice,{message}\n").endswith(f"Z {message}\n")


def test_a_null_message_is_a_line_with_no_text(convert_rows):
    # The second row has no message field, so the CSV reader gives None.
    log = convert_rows(
        "1705353841000000000,adservice,\n"
        "1705353842000000000,adservice\n"
        "1705353843000000000,adservice,ready\n"
    )

    assert [line.partition(" ")[2] for line in log.splitlines()] == ["", "", "ready"]


def test_a_second_batch_folder_keeps_the_correct_component_and_fault(run, ids):
    id = ids["RE3-OB/ts-route-service_f3_1/1"]
    run("convert", "RE3-OB.zip", "--id", id, "--out", "out")

    truth = Scenario.load(Path(f"out/ground_truth/{id}.json"))

    assert (truth.root_cause_component, truth.provenance.fault_type) == ("ts-route-service", "f3")


def test_the_evidence_and_the_ids_do_not_reveal_the_component_or_the_fault(run, ids):
    selected = [argument for id in ids.values() for argument in ("--id", id)]
    run("convert", "RE3-OB.zip", *selected, "--out", "out")

    # An id that counts the cases in name order would reveal the service.
    assert all(re.fullmatch(r"re3-\d{10}", id) for id in ids.values())
    assert list(ids.values()) != sorted(ids.values())
    names = set()
    for id in ids.values():
        files = sorted((Path("out/evidence") / id).iterdir())
        names.add(tuple(path.name for path in files))
        for path in files:
            text = path.name + path.read_text("utf-8")
            assert not re.search(r"service_f\d|\bf[1-5]\b|RE3-OB", text)
    # Cases with other answers have the same file names, so a name cannot point to an answer.
    assert len(names) == 1


def test_a_case_keeps_its_id_because_set_files_name_it(ids):
    assert ids["RE3-OB/cartservice_f1/1"] == "re3-3664544682"


def test_a_set_file_selects_the_cases_to_convert(run, ids, tmp_path):
    selected = sorted(ids.values())[:2]
    (tmp_path / "set.json").write_text(
        json.dumps({"name": "dev", "description": "Two cases.", "scenario_ids": selected})
    )

    code, _, _ = run("convert", "RE3-OB.zip", "--set", "set.json", "--out", "out")

    assert code == 0
    assert sorted(path.stem for path in Path("out/ground_truth").iterdir()) == selected


def test_a_set_file_can_name_the_cases_of_more_than_one_archive(run, ids, tmp_path):
    def convert(*scenario_ids):
        fields = {"name": "dev", "description": "Cases.", "scenario_ids": scenario_ids}
        (tmp_path / "set.json").write_text(json.dumps(fields))
        return run("convert", "RE3-OB.zip", "--set", "set.json", "--out", "out")

    known = next(iter(ids.values()))

    code, out, _ = convert(known, "re3-9999999999")
    assert code == 0
    assert "1 cases converted. The archive does not have 1 cases of the set." in out

    code, out, err = convert("re3-9999999999")
    assert (code, out) == (2, "")
    assert "no case of" in err


def test_with_no_selection_each_case_converts(run, ids):
    code, out, _ = run("convert", "RE3-OB.zip", "--out", "out")

    assert code == 0
    assert {path.stem for path in Path("out/ground_truth").iterdir()} == set(ids.values())
    assert "3 cases converted." in out


def test_the_root_cause_file_of_another_case_is_ignored(run, ids):
    # In RE3-SS, one root_cause.txt is a copy of the file of another case.
    id = ids["RE3-OB/cartservice_f1/1"]
    copied = "21:30,1705354200000000000,emailservice,copied from another case,pod,node"
    with ZipFile("RE3-OB.zip", "a") as archive:
        archive.writestr("RE3-OB/cartservice_f1/1/root_cause.txt", copied)
    md5 = hashlib.md5(Path("RE3-OB.zip").read_bytes()).hexdigest()
    rcaeval.ARCHIVE_MD5["RE3-OB.zip"] = md5

    code, _, _ = run("convert", "RE3-OB.zip", "--id", id, "--out", "out")

    truth = Scenario.load(Path(f"out/ground_truth/{id}.json"))
    assert code == 0
    assert truth.root_cause_component == "cartservice"
    assert truth.onset_time == datetime(2024, 1, 15, 21, 24, tzinfo=timezone.utc)
    assert truth.gold_lines is None
    evidence = (path.read_text("utf-8") for path in Path("out/evidence").rglob("*.log"))
    assert all("copied from another case" not in text for text in evidence)


def test_an_unknown_id_prints_one_error_line(run):
    code, out, err = run("convert", "RE3-OB.zip", "--id", "re3-0", "--out", "out")

    assert (code, out) == (2, "")
    assert "re3-0" in err
    assert "Traceback" not in err


def test_the_first_development_set_names_5_cases():
    development = ScenarioSet.load(SCENARIO_SETS / "re3-ob-dev.json")

    assert len(development.scenario_ids) == 5
    assert all(re.fullmatch(r"re3-\d{10}", id) for id in development.scenario_ids)


# Each fault of RE3 and its number of cases, from the file lists of the 3 archives.
RE3_FAULTS = {
    "RE3-OB": {
        "adservice_f3": 3,
        "adservice_f4": 3,
        "adservice_f5": 3,
        "cartservice_f1": 3,
        "currencyservice_f1": 3,
        "emailservice_f1": 3,
        "emailservice_f2": 3,
        "emailservice_f3": 3,
        "emailservice_f4": 3,
        "emailservice_f5": 3,
    },
    "RE3-SS": {
        "carts_f1": 4,
        "carts_f3": 4,
        "carts_f4": 4,
        "front-end_f1": 3,
        "front-end_f2": 3,
        "front-end_f3": 3,
        "orders_f1": 3,
        "orders_f3": 3,
        "orders_f4": 3,
    },
    "RE3-TT": {
        "ts-auth-service_f1": 4,
        "ts-auth-service_f2": 4,
        "ts-auth-service_f3": 4,
        "ts-auth-service_f4": 3,
        "ts-route-service_f1": 3,
        "ts-route-service_f2": 3,
        "ts-route-service_f3": 6,
        "ts-route-service_f4": 3,
    },
}


def fault_ids(system: str, fault: str) -> set[str]:
    folders = [(fault, repeat) for repeat in range(1, RE3_FAULTS[system][fault] + 1)]
    if fault == "ts-route-service_f3":
        folders = [(name, repeat) for name in (fault, f"{fault}_1") for repeat in (1, 2, 3)]
    paths = [f"{system}/{name}/{repeat}" for name, repeat in folders]
    return {rcaeval.Case(path, "", "").scenario_id for path in paths}


def test_the_two_splits_hold_each_case_one_time():
    development = ScenarioSet.load(SCENARIO_SETS / "re3-dev.json")
    held_out = ScenarioSet.load(SCENARIO_SETS / "re3-held-out.json")

    every_id = set().union(
        *(fault_ids(s, fault) for s, faults in RE3_FAULTS.items() for fault in faults)
    )
    assert len(every_id) == 90
    assert (len(development.scenario_ids), len(held_out.scenario_ids)) == (63, 27)
    assert {*development.scenario_ids, *held_out.scenario_ids} == every_id
    assert (development.held_out, held_out.held_out) == (False, True)


def test_the_held_out_split_follows_its_rule():
    """The rule of docs/benchmark.md reads the case names only."""
    seen = set(ScenarioSet.load(SCENARIO_SETS / "re3-ob-dev.json").scenario_ids)
    expected = set()
    for system, faults in RE3_FAULTS.items():
        allowed = [
            fault
            for fault, cases in faults.items()
            if cases == 3 and not seen & fault_ids(system, fault)
        ]
        allowed.sort(key=lambda fault: hashlib.sha256(f"{system}/{fault}".encode()).hexdigest())
        for fault in allowed[:3]:
            expected |= fault_ids(system, fault)

    assert set(ScenarioSet.load(SCENARIO_SETS / "re3-held-out.json").scenario_ids) == expected
