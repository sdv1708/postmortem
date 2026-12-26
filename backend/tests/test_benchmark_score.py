from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from postmortem.benchmark import Answer, Provenance, Scenario, Tier, rcaeval
from postmortem.benchmark import score as score_answer
from postmortem.benchmark.__main__ import main

ID = "re3-0123456789"
CORRECT = {
    "component": "cartservice",
    "fault_category": "code_defect",
    "onset_time": "2024-01-15T21:24:20Z",
    "statement": "The cart service rejects each quantity.",
    "cited_lines": [{"source": "cartservice.log", "line": 7}],
}


@pytest.fixture
def score(tmp_path, monkeypatch, capsys):
    """Score each answer, given as the content of its file, through the command."""
    monkeypatch.chdir(tmp_path)
    Scenario(
        id=ID,
        tier=Tier.REAL_TELEMETRY,
        components=("cartservice", "emailservice", "frontend", "redis"),
        root_cause_component="cartservice",
        fault_category="code_defect",
        onset_time=datetime(2024, 1, 15, 21, 24, tzinfo=timezone.utc),
        onset_tolerance_s=60,
        provenance=Provenance(
            dataset="RCAEval RE3",
            url="https://zenodo.org/records/14590730",
            license="CC BY 4.0",
            archive="RE3-OB.zip",
            case="RE3-OB/cartservice_f1/1",
            fault_type="f1",
        ),
    ).save(tmp_path / "truth.json")

    def score(**answers: dict | str) -> tuple[int, str, str]:
        for name, content in answers.items():
            text = content if isinstance(content, str) else json.dumps(content)
            (tmp_path / f"{name}.json").write_text(text, encoding="utf-8")
        files = [f"{name}.json" for name in answers]
        code = main(["score", "truth.json", *files, "--out", "out/score.json"])
        out, err = capsys.readouterr()
        return code, out, err

    return score


@pytest.fixture
def result(score, tmp_path):
    """The score of one answer in the file for a program."""

    def result(answer: dict | str) -> dict:
        code, _, err = score(answer=answer)
        assert (code, err) == (0, "")
        (row,) = json.loads((tmp_path / "out/score.json").read_bytes())["scores"]
        return row

    return result


def ranked(*hypotheses: dict, **fields) -> dict:
    return {"scenario_id": ID, "hypotheses": list(hypotheses), **fields}


def matches(row: dict) -> tuple[bool, bool, bool]:
    return row["strict_match"], row["component_match_at_1"], row["component_match_at_3"]


def test_a_correct_answer_passes_each_match(result):
    row = result(ranked(CORRECT))

    assert matches(row) == (True, True, True)
    assert row["outcome"] == "answered"


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"component": "emailservice"}, (False, False, False)),
        ({"fault_category": "network_fault"}, (False, True, True)),
        # The true time is 21:24:00 and the tolerance is 60 s.
        ({"onset_time": "2024-01-15T21:23:00Z"}, (True, True, True)),
        ({"onset_time": "2024-01-15T21:25:00Z"}, (True, True, True)),
        ({"onset_time": "2024-01-15T21:22:59.999Z"}, (False, True, True)),
        ({"onset_time": "2024-01-15T21:25:00.001Z"}, (False, True, True)),
        ({"onset_time": "2024-01-16T02:54:20+05:30"}, (True, True, True)),
        ({"onset_time": "2024-01-15T21:24:20+05:30"}, (False, True, True)),
    ],
)
def test_each_typed_field_decides_its_own_match(result, change, expected):
    assert matches(result(ranked(CORRECT | change))) == expected


def test_an_invented_cause_does_not_pass(result):
    # The earlier evaluation passed this statement (tasks/architecture-review.md, finding 1).
    invented = {"component": "redis", "statement": "Solar flare bit flips corrupted the cache."}

    assert matches(result(ranked(CORRECT | invented))) == (False, False, False)


@pytest.mark.parametrize(
    ("rank", "expected"),
    [
        (2, (False, False, True)),
        (3, (False, False, True)),
        (4, (False, False, False)),
    ],
)
def test_a_correct_hypothesis_below_the_top_counts_only_to_rank_3(result, rank, expected):
    wrong = CORRECT | {"component": "frontend"}

    assert matches(result(ranked(*[wrong] * (rank - 1), CORRECT))) == expected


@pytest.mark.parametrize(
    "wrong", [{"fault_category": "network_fault"}, {"onset_time": "2024-01-15T22:00:00Z"}]
)
def test_only_the_top_hypothesis_decides_the_strict_match(result, wrong):
    assert matches(result(ranked(CORRECT, CORRECT | wrong))) == (True, True, True)
    assert matches(result(ranked(CORRECT | wrong, CORRECT))) == (False, True, True)


def test_an_empty_answer_is_not_correct(result):
    row = result(ranked())

    assert matches(row) == (False, False, False)
    assert row["outcome"] == "empty"


def test_an_inconclusive_investigation_is_not_correct_with_its_best_hypotheses(result):
    row = result(ranked(CORRECT, inconclusive={"reason": "The limit of 40 tool calls."}))

    assert matches(row) == (False, False, False)
    assert row["outcome"] == "inconclusive"


@pytest.mark.parametrize("position", [0, 3])
def test_an_answer_that_names_an_unknown_component_is_invalid(result, position):
    hypotheses = [CORRECT] * 3
    hypotheses.insert(position, CORRECT | {"component": "load balancer"})

    row = result(ranked(*hypotheses))

    assert matches(row) == (False, False, False)
    assert row["outcome"] == "invalid"
    assert "'load balancer'" in row["problem"]


def test_an_unknown_component_makes_an_inconclusive_investigation_invalid(result):
    unknown = CORRECT | {"component": "load balancer"}

    assert result(ranked(unknown, inconclusive={"reason": "r"}))["outcome"] == "invalid"


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        (ranked(CORRECT | {"fault_category": "f1"}), "hypotheses.0.fault_category: "),
        (ranked(CORRECT | {"onset_time": "2024-01-15T21:24:20"}), "hypotheses.0.onset_time: "),
        (ranked({"component": "cartservice"}), "hypotheses.0.fault_category: Field required"),
        ({"scenario_id": ID}, "hypotheses: Field required"),
        ("", "Invalid JSON: "),
    ],
)
def test_an_answer_with_no_usable_typed_field_is_invalid(result, answer, problem):
    row = result(answer)

    assert matches(row) == (False, False, False)
    assert row["outcome"] == "invalid"
    assert problem in row["problem"]


def test_an_answer_file_from_windows_powershell_is_valid(result):
    # Out-File -Encoding utf8 writes a byte-order mark in PowerShell 5.1.
    assert matches(result("\ufeff" + json.dumps(ranked(CORRECT)))) == (True, True, True)


@pytest.mark.parametrize("hypothesis", [CORRECT, CORRECT | {"fault_category": "f1"}])
def test_an_answer_for_another_scenario_stops_the_command(score, tmp_path, hypothesis):
    code, out, err = score(right=ranked(CORRECT), wrong=ranked(hypothesis, scenario_id="re3-9"))

    assert (code, out) == (2, "")
    assert "wrong.json" in err and "re3-9" in err
    assert not (tmp_path / "out/score.json").exists()


def test_the_score_function_rejects_an_answer_for_another_scenario(score, tmp_path):
    answer = Answer.model_validate(ranked(CORRECT, scenario_id="re3-9"))

    with pytest.raises(ValueError, match="re3-9"):
        score_answer(answer, Scenario.load(tmp_path / "truth.json"))


def test_an_answer_file_counts_one_time(score, capsys):
    score(answer=ranked(CORRECT))

    assert main(["score", "truth.json", "answer.json", "./answer.json"]) == 2
    assert "more than one time" in capsys.readouterr().err


def test_a_missing_answer_file_stops_the_command(score, capsys):
    assert main(["score", "truth.json", "absent.json"]) == 2
    assert "absent.json" in capsys.readouterr().err


def test_the_table_and_the_file_count_each_outcome_in_its_own_column(score, tmp_path):
    code, out, _ = score(
        correct=ranked(CORRECT),
        late=ranked(CORRECT | {"onset_time": "2024-01-15T22:00:00Z"}),
        second=ranked(CORRECT | {"component": "frontend"}, CORRECT),
        empty=ranked(),
        limit=ranked(inconclusive={"reason": "The limit of 40 tool calls."}),
        unknown=ranked(CORRECT | {"component": "load balancer"}),
        broken="{",
    )

    assert code == 0
    header, *rows = [line.split() for line in out.split("\n\n")[1].splitlines()]
    assert header == [
        "answer",
        "strict",
        "component@1",
        "component@3",
        "empty",
        "inconclusive",
        "invalid",
    ]
    assert rows == [
        ["correct.json", "1", "1", "1", "0", "0", "0"],
        ["late.json", "0", "1", "1", "0", "0", "0"],
        ["second.json", "0", "0", "1", "0", "0", "0"],
        ["empty.json", "0", "0", "0", "1", "0", "0"],
        ["limit.json", "0", "0", "0", "0", "1", "0"],
        ["unknown.json", "0", "0", "0", "0", "0", "1"],
        ["broken.json", "0", "0", "0", "0", "0", "1"],
        ["total", "1", "2", "3", "1", "1", "2"],
    ]
    assert "unknown.json is invalid: " in out
    report = json.loads((tmp_path / "out/score.json").read_bytes())
    assert report["scenario_id"] == ID
    assert report["totals"] == {
        "answers": 7,
        "strict_match": 1,
        "component_match_at_1": 2,
        "component_match_at_3": 3,
        "empty": 1,
        "inconclusive": 1,
        "invalid": 2,
    }


def test_the_output_states_that_the_category_does_not_separate_re3_answers(score, tmp_path):
    _, out, _ = score(answer=ranked(CORRECT))

    note = "All RE3 cases share one Fault Category (code_defect)"
    assert note in out
    assert note in json.loads((tmp_path / "out/score.json").read_bytes())["notes"][0]
    assert set(rcaeval.FAULT_CATEGORIES.values()) == {"code_defect"}


def test_a_scenario_from_another_dataset_has_no_re3_note(score, tmp_path):
    truth = Scenario.load(tmp_path / "truth.json")
    other = truth.provenance.model_copy(update={"dataset": "Generated"})
    truth.model_copy(update={"provenance": other}).save(tmp_path / "truth.json")

    _, out, _ = score(answer=ranked(CORRECT))

    assert "RE3" not in out
    assert json.loads((tmp_path / "out/score.json").read_bytes())["notes"] == []


@pytest.mark.parametrize("out", ["truth.json", "answer.json"])
def test_the_score_file_never_replaces_an_input(score, tmp_path, out):
    score(answer=ranked(CORRECT))
    before = (tmp_path / out).read_bytes()

    code = main(["score", "truth.json", "answer.json", "--out", out])

    assert code == 2
    assert (tmp_path / out).read_bytes() == before
