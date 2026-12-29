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
        "3", "2", "100.00%", "0", *times, "level 1, logfmt 1", "cart",
    ]  # fmt: skip
    assert rows["emailservice.log"] == [
        "2", "2", "50.00%", "1", "2024-01-15T21:24:00Z", "2024-01-15T21:24:00Z", "text 2", "-",
    ]  # fmt: skip
    assert rows["total"][:4] == ["5", "4", "80.00%", "1"]
    assert f"warning: {A} emailservice.log: 1 line with no known time zone." in out
    assert f"warning: {A} emailservice.log: 1 line has no time" in out


def test_the_report_of_a_set_has_a_row_for_each_case(intake, tmp_path):
    selection = {"name": "both", "description": "Two cases.", "scenario_ids": [B, A]}
    (tmp_path / "set.json").write_text(json.dumps(selection))

    code, rows, _ = intake("--set", "set.json")

    assert code == 0
    assert rows[A][:4] == rows[B][:4] == ["5", "4", "80.00%", "1"]
    assert "scenario" in rows
    assert rows["total"][:4] == ["10", "8", "80.00%", "2"]


def test_an_unknown_case_prints_one_error_line(intake):
    code, _, out = intake("--id", "re3-0000000009")

    assert code == 2
    assert out.startswith("error: ")
