from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from postmortem.benchmark import Provenance, Scenario, Tier
from postmortem.benchmark.__main__ import main
from postmortem.investigation import Hypothesis, Trajectory
from postmortem.investigation.__main__ import main as investigation_main

from ._fake_provider import reply

ID = "re3-0123456789"
SEARCH = {"pattern": "ERROR", "source": None, "start": None, "end": None, "cursor": None}
CORRECT = {
    "component": "cartservice",
    "fault_category": "code_defect",
    "onset_time": "2024-01-15T21:24:20Z",
    "statement": "The cart service rejects each quantity.",
    "cited_lines": [{"source": "cartservice.log", "line": 2}],
}


@pytest.fixture
def investigate(tmp_path, monkeypatch, capsys, provider):
    """Investigate one scenario through the command, with the fake provider as the model."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POSTMORTEM_TRAJECTORY_DIR", "trajectories")
    monkeypatch.setenv("POSTMORTEM_LLM_BASE_URL", provider.base_url)
    monkeypatch.setenv("POSTMORTEM_LLM_API_KEY", "test-key")
    monkeypatch.setenv("POSTMORTEM_LLM_MODEL", "gpt-6-luna")
    Scenario(
        id=ID,
        tier=Tier.REAL_TELEMETRY,
        components=("cartservice", "frontend"),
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
    ).save(tmp_path / "scenarios/ground_truth" / f"{ID}.json")
    evidence = tmp_path / "scenarios/evidence" / ID
    evidence.mkdir(parents=True)
    (evidence / "cartservice.log").write_text(
        "2024-01-15T21:24:00Z cart started\n2024-01-15T21:24:20Z ERROR quantity rejected\n"
    )
    (evidence / "frontend.log").write_text("2024-01-15T21:24:21Z ERROR could not add to cart\n")

    def investigate(*replies) -> tuple[int, str, str]:
        provider.replies = list(replies)
        code = main(["investigate", ID, "--scenarios", "scenarios"])
        out, err = capsys.readouterr()
        return code, out, err

    return investigate


@pytest.fixture
def saved(tmp_path):
    """The path of the one saved Trajectory."""

    def saved():
        (path,) = (tmp_path / "trajectories").iterdir()
        return path

    return saved


def score_row(out: str) -> dict[str, str]:
    """The totals row of the score table, by column."""
    lines = [line.split() for line in out.splitlines()]
    (header,) = [cells for cells in lines if cells[:1] == ["answer"]]
    (total,) = [cells for cells in lines if cells[:1] == ["total"]]
    return dict(zip(header, total))


def test_the_command_prints_the_trajectory_the_score_and_the_cost(investigate, saved):
    code, out, err = investigate(
        reply(("lines_search", SEARCH), text="Look for errors.", prompt=1000, written=900),
        reply(("hypothesis_propose", CORRECT), prompt=2000, cached=900, written=1000, completion=100),
    )

    assert (code, err) == (0, "")
    assert re.findall(r"^Step (\d+)", out, re.M) == ["1", "2"]
    assert "  Look for errors." in out
    assert "cartservice.log:2: 2024-01-15T21:24:20Z ERROR quantity rejected" in out
    assert re.search(r"^  component +cartservice$", out, re.M)
    assert score_row(out)["strict"] == "1"
    # Worked by hand from the published price: 0.10 in, 0.01 cached, 0.125 written, 0.50 out.
    assert re.findall(r"USD ([\d.]+)", out) == ["0.0001475", "0.000194", "0.0003415"]
    assert isinstance(Trajectory.load(saved()).result, Hypothesis)


def test_the_printed_total_is_the_sum_of_the_saved_records(investigate, saved):
    replies = [reply(("lines_search", SEARCH), prompt=1237 * n, cached=128) for n in range(1, 8)]
    _, out, _ = investigate(*replies, reply(("hypothesis_propose", CORRECT)))

    steps = json.loads(saved().read_bytes())["steps"]
    costs = [Decimal(call["cost_usd"]) for step in steps for call in step["turn"]["model_calls"]]
    printed = [Decimal(cost) for cost in re.findall(r"USD ([\d.]+)", out)]

    assert len(costs) == 8
    assert printed[:-1] == costs
    assert printed[-1] == sum(costs)


def test_the_saved_trajectory_replays_with_no_key_and_no_provider(
    investigate, saved, provider, monkeypatch, tmp_path, capsys
):
    investigate(reply(("lines_search", SEARCH)), reply(("hypothesis_propose", CORRECT)))
    monkeypatch.setenv("POSTMORTEM_LLM_API_KEY", "")
    logs = [str(path) for path in (tmp_path / "scenarios/evidence" / ID).iterdir()]

    code = investigation_main(["replay", str(saved()), *logs])

    assert code == 0
    assert "The replay gives the recorded Steps and result." in capsys.readouterr().out
    assert len(provider.requests) == 2


def test_an_inconclusive_investigation_is_scored_and_saved(investigate, saved):
    code, out, _ = investigate(reply(text="I cannot tell."))

    assert code == 0
    assert "Result: Inconclusive Investigation" in out
    row = score_row(out)
    assert (row["strict"], row["inconclusive"]) == ("0", "1")
    assert saved().is_file()


def test_a_wrong_component_does_not_match(investigate):
    wrong = {**CORRECT, "component": "frontend"}

    _, out, _ = investigate(reply(("hypothesis_propose", wrong)))

    assert (score_row(out)["strict"], score_row(out)["component@1"]) == ("0", "0")


def test_a_second_investigation_keeps_the_first_trajectory(investigate, tmp_path):
    for _ in range(2):
        investigate(reply(("hypothesis_propose", CORRECT)))

    assert len(list((tmp_path / "trajectories").glob(f"{ID}-*.json"))) == 2


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("POSTMORTEM_LLM_API_KEY", "", "POSTMORTEM_LLM_API_KEY"),
        ("POSTMORTEM_LLM_MODEL", "unknown-model", "unknown-model"),
        ("POSTMORTEM_LLM_BASE_URL", "ftp://127.0.0.1/v1", "ftp://"),
    ],
)
def test_a_wrong_setting_stops_the_command_before_a_model_call(
    investigate, provider, monkeypatch, name, value, message
):
    monkeypatch.setenv(name, value)

    code, out, err = investigate(reply(("hypothesis_propose", CORRECT)))

    assert (code, out) == (2, "")
    assert message in err
    assert provider.requests == []


def test_a_missing_log_stops_the_command_before_a_model_call(investigate, provider, tmp_path):
    (tmp_path / "scenarios/evidence" / ID / "frontend.log").unlink()

    code, _, err = investigate(reply(("hypothesis_propose", CORRECT)))

    assert code == 2
    assert "are not the logs of its components" in err
    assert provider.requests == []


def test_a_bad_trajectory_folder_stops_the_command_before_a_model_call(
    investigate, provider, tmp_path
):
    (tmp_path / "trajectories").write_text("a file")

    code, _, err = investigate(reply(("hypothesis_propose", CORRECT)))

    assert code == 2
    assert "trajectories" in err
    assert provider.requests == []


def test_a_provider_error_prints_the_error_and_no_stack_trace(investigate):
    body = {"error": {"message": "Unknown request.", "type": "invalid_request_error"}}

    code, out, err = investigate((400, body))

    assert (code, out) == (2, "")
    assert "Unknown request." in err
    assert "Traceback" not in err
