from __future__ import annotations

import json
import re

import pytest

from postmortem.benchmark.__main__ import main

from ._scenarios import make_scenario

A, B = "re3-0000000001", "re3-0000000002"
LOGS = {
    "cartservice": (
        "2024-01-15T21:23:00Z INFO [cart] request\n\tat a.B.c(B.java:1)\n"
        "2024-01-15T21:23:09Z ts=1 caller=x\n"
    ),
    "emailservice": "no time\n2024-01-15 21:24:00 request\n",
}


@pytest.fixture
def intake(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for scenario_id in (A, B):
        make_scenario(scenario_id, tuple(LOGS)).save(
            tmp_path / f".benchmark/ground_truth/{scenario_id}.json"
        )
        evidence = tmp_path / ".benchmark/evidence" / scenario_id
        evidence.mkdir(parents=True)
        for name, text in LOGS.items():
            (evidence / f"{name}.log").write_text(text)

    def intake(*arguments: str) -> tuple[int, dict[str, list[str]], str]:
        code = main(["intake", *arguments])
        out, err = capsys.readouterr()
        rows = {row[0]: row[1:] for line in out.splitlines() if (row := re.split(r"  +", line))}
        return code, rows, out + err

    return intake


def test_the_report_of_one_case_has_a_row_for_each_source(intake):
    code, rows, out = intake("--id", A)

    times = ["2024-01-15T21:23:00Z", "2024-01-15T21:23:09Z"]
    assert code == 0
    assert rows["cartservice.log"] == [
        "3", "2", "3", "100.00%", "0", *times, "level 1, logfmt 1", "cart",
    ]  # fmt: skip
    assert rows["emailservice.log"] == [
        "2", "2", "2", "50.00%", "1", "2024-01-15T21:24:00Z", "2024-01-15T21:24:00Z", "text 2", "-",
    ]  # fmt: skip
    assert rows["total"][:5] == ["5", "4", "5", "80.00%", "1"]
    assert f"warning: {A} emailservice.log: 1 line with no known time zone." in out
    assert f"warning: {A} emailservice.log: 1 line has no time" in out


def test_the_report_of_a_set_has_a_row_for_each_case(intake, tmp_path):
    selection = {"name": "both", "description": "Two cases.", "scenario_ids": [B, A]}
    (tmp_path / "set.json").write_text(json.dumps(selection))

    code, rows, _ = intake("--set", "set.json")

    assert code == 0
    assert rows[A][:5] == rows[B][:5] == ["5", "4", "5", "80.00%", "1"]
    assert "scenario" in rows
    assert rows["total"][:5] == ["10", "8", "10", "80.00%", "2"]


def test_the_template_table_of_a_case_has_the_line_count_next_to_the_template_count(
    intake, capsys
):
    code = main(["templates", A, "--order", "first_time", "--component", "cart", "--limit", "2"])

    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert re.split(r"  +", lines[0]) == [
        "id", "lines", "first time", "last time", "component", "level", "sample lines", "pattern",
    ]  # fmt: skip
    # The stack trace has the time and the component of its record.
    assert [re.split(r"  +", line)[1:] for line in lines[1:3]] == [
        ["1", *["2024-01-15T21:23:00Z"] * 2, "cart", "INFO", "cartservice.log:1"]
        + ["INFO [cart] request"],
        ["1", *["2024-01-15T21:23:00Z"] * 2, "cart", "INFO", "cartservice.log:2"]
        + ["(stack frame)"],
    ]
    assert lines[-2] == "The first 2 of 2 Log Templates."
    assert lines[-1] == f"{A} has 5 lines and 5 Log Templates."


def test_an_unknown_case_prints_one_error_line(intake):
    code, _, out = intake("--id", "re3-0000000009")

    assert code == 2
    assert out.startswith("error: ")
