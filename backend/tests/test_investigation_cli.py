from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from postmortem.investigation.__main__ import main
from postmortem.investigation.console import open_tools

BACKEND = Path(__file__).parents[1]
SCRIPT = str(BACKEND / "tests/fixtures/deploy_ambiguity_script.json")
EVIDENCE = BACKEND / "scenarios/deploy-ambiguity/evidence"
LOGS = [str(EVIDENCE / "api-gateway.log"), str(EVIDENCE / "db-pool.log")]


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    # A folder from the shell or .env would receive the test recordings.
    monkeypatch.setenv("POSTMORTEM_TRAJECTORY_DIR", "trajectories")

    def run(*arguments: str) -> tuple[int, str, str]:
        code = main(arguments)
        out, err = capsys.readouterr()
        return code, out, err

    return run


def test_run_prints_each_step_and_the_result(run):
    code, out, _ = run("run", SCRIPT, *LOGS)

    assert code == 0
    assert re.findall(r"^Step (\d+)", out, re.M) == ["1", "2", "3", "4"]
    assert '  lines_search {"pattern": "ERROR|WARN", "source": null,' in out
    assert "    4 of 4 matches." in out
    assert "    Lines 1 to 6 of 6 in db-pool.log." in out
    assert "    error: component: Input should be 'api-gateway' or 'db-pool'" in out
    assert re.search(r"^Result: RCA Hypothesis$", out, re.M)
    assert re.search(r"^  component +db-pool$", out, re.M)
    assert re.search(r"^  fault category +resource_exhaustion$", out, re.M)
    assert re.search(r"^  onset time +2026-05-09T14:31:08\+00:00$", out, re.M)
    assert re.search(r"^  statement +The primary connection pool had no idle", out, re.M)
    assert re.search(r"^  cited lines +db-pool.log:1, api-gateway.log:4$", out, re.M)
    assert re.search(r"^4 Steps, 5 tool calls, ", out, re.M)


def test_a_component_can_come_from_a_log_line(run, tmp_path):
    (tmp_path / "service.log").write_text("2026-05-09T14:00:00Z ERROR [order-db] pool exhausted\n")
    hypothesis = {
        "component": "order-db",
        "fault_category": "resource_exhaustion",
        "onset_time": "2026-05-09T14:00:00Z",
        "statement": "The pool is exhausted.",
        "cited_lines": [{"source": "service.log", "line": 1}],
    }
    turn = {"text": "", "tool_calls": [{"name": "hypothesis_propose", "input": hypothesis}]}
    (tmp_path / "script.json").write_text(json.dumps([turn]))

    code, out, _ = run("run", "script.json", "service.log")

    assert code == 0
    assert re.search(r"^  component +order-db$", out, re.M)


def test_many_names_in_brackets_are_not_components(tmp_path):
    names = [f"{a}{b}" for a in "abcdefgh" for b in "abcdefgh"]
    log = tmp_path / "service.log"
    log.write_text("".join(f"2026-05-09T14:00:00Z INFO [{name}] ok\n" for name in names))

    with open_tools([log]) as tools:
        (propose,) = [each for each in tools.definitions if each.name == "hypothesis_propose"]

    component = propose.input_schema["properties"]["component"]
    assert component.get("enum", [component.get("const")]) == ["service"]


def test_a_saved_trajectory_replays_with_the_logs_in_any_order(run):
    _, first, _ = run("run", SCRIPT, *LOGS, "--save", "saved.json")

    code, second, _ = run("replay", "saved.json", *reversed(LOGS))

    assert code == 0
    assert "Trajectory saved to saved.json" in first
    assert "The replay gives the recorded Steps and result." in second
    assert second.splitlines()[:-1] == first.splitlines()[:-1]


def test_a_script_that_never_concludes_prints_the_reason(run, tmp_path):
    turn = json.loads(Path(SCRIPT).read_text())[0]
    (tmp_path / "endless.json").write_text(json.dumps([turn] * 60))

    code, out, _ = run("run", "endless.json", *LOGS)

    assert code == 0
    assert "Step 40 " in out and "Step 41 " not in out
    assert re.search(r"^Result: Inconclusive Investigation$", out, re.M)
    assert "limit of 40 tool calls" in out


def test_a_call_that_did_not_run_says_so(run, tmp_path):
    turn = json.loads(Path(SCRIPT).read_text())[3]
    turn["tool_calls"] *= 2
    (tmp_path / "extra.json").write_text(json.dumps([turn]))

    _, out, _ = run("run", "extra.json", *LOGS)

    assert out.count("    not run") == 1
    assert "1 Steps, 1 tool calls" not in out
    assert "1 Step, 1 tool call, " in out


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (("run", "missing.json", *LOGS), "missing.json"),
        (("run", SCRIPT, "missing.log"), "missing.log"),
        (("run", "short.json", *LOGS), "script ended"),
        (("run", "bad.json", *LOGS), "tool_calls"),
        (("replay", "saved.json", LOGS[0]), "Step 2"),
    ],
)
def test_a_bad_input_prints_an_error_and_no_stack_trace(run, tmp_path, arguments, message):
    run("run", SCRIPT, *LOGS, "--save", "saved.json")
    (tmp_path / "short.json").write_text("[]")
    (tmp_path / "bad.json").write_text('[{"tool_calls": 5}]')

    code, out, err = run(*arguments)

    assert (code, out) == (2, "")
    assert message in err
    assert "Traceback" not in err


def test_the_module_prints_utf8_when_the_console_encoding_is_not(tmp_path):
    (tmp_path / "api.log").write_text("2026-05-09T14:00:00Z ERROR ✓\n", encoding="utf-8")
    call = {"name": "lines_fetch", "input": {"source": "api.log", "first": 1, "last": 1}}
    call["input"]["cursor"] = None
    (tmp_path / "script.json").write_text(json.dumps([{"tool_calls": [call]}, {"text": "Stop."}]))

    done = subprocess.run(
        [sys.executable, "-m", "postmortem.investigation", "run", "script.json", "api.log"],
        cwd=tmp_path,
        env={**os.environ, "POSTMORTEM_TRAJECTORY_DIR": "", "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"},
        capture_output=True,
        check=True,
        timeout=60,
    )

    assert "ERROR ✓" in done.stdout.decode()
    assert (tmp_path / "trajectories/script.json").exists()


def test_run_saves_where_the_trace_page_reads(run, tmp_path, monkeypatch):
    monkeypatch.setenv("POSTMORTEM_TRAJECTORY_DIR", "recorded/here")

    code, out, _ = run("run", SCRIPT, *LOGS)

    assert code == 0
    assert "deploy_ambiguity_script.json" in out.splitlines()[-1]
    assert (tmp_path / "recorded/here/deploy_ambiguity_script.json").is_file()


def test_run_does_not_replace_its_own_script(run, tmp_path):
    script = tmp_path / "trajectories/script.json"
    script.parent.mkdir()
    script.write_text(Path(SCRIPT).read_text())

    code, _, err = run("run", str(script), *LOGS)

    assert code == 2
    assert "script.json" in err
    assert script.read_text() == Path(SCRIPT).read_text()


@pytest.mark.parametrize("name", ["deploy-ambiguity", "findings", "no-conclusion", "rate-limited"])
def test_the_recorded_fixtures_still_replay(run, name):
    code, _, err = run("replay", str(BACKEND / "tests/fixtures/trajectories" / f"{name}.json"), *LOGS)

    assert (code, err) == (0, "")


def test_a_scripted_investigation_uses_the_template_tool_and_replays(run, tmp_path):
    script = str(BACKEND / "tests/fixtures/log_templates_script.json")

    code, out, err = run("run", script, *LOGS, "--log-templates", "--save", "saved.json")

    assert (code, err) == (0, "")
    assert "  templates_list {" in out
    assert re.search(r"^Result: RCA Hypothesis$", out, re.M)
    assert "error:" not in out
    saved = json.loads((tmp_path / "saved.json").read_text())
    assert saved["features"] == {"log_templates": True, "findings": False}
    # The replay reads the switch from the Trajectory.
    assert run("replay", "saved.json", *LOGS)[0] == 0


def test_the_template_tool_does_not_exist_without_its_switch(run):
    script = str(BACKEND / "tests/fixtures/log_templates_script.json")

    _, out, _ = run("run", script, *LOGS)

    assert "The tool 'templates_list' does not exist." in out


def test_a_scripted_investigation_records_findings_and_replays(run):
    script = str(BACKEND / "tests/fixtures/findings_script.json")

    code, out, err = run("run", script, *LOGS, "--findings", "--save", "saved.json")

    assert (code, err) == (0, "")
    for check in ("citation", "time", "order"):
        assert out.count(f"The {check} check failed: ") == 1
    assert re.search(r"^  mechanism +Requests waited for a connection .* \(F1\)$", out, re.M)
    assert re.search(r"^  amplifying +The lost cache node .* \(F3\)$", out, re.M)
    assert re.search(r"^  symptoms +F2$", out, re.M)
    assert "  trigger" not in out
    findings = out.split("\nFindings\n")[1]
    assert re.findall(r"^  (F\d) ", findings, re.M) == ["F2", "F1", "F3"]
    assert "  F1  2026-05-09T14:31:08Z to 2026-05-09T14:34:05Z  The primary pool" in findings
    assert "db-pool.log:1, db-pool.log:4" in findings
    assert run("replay", "saved.json", *LOGS)[0] == 0


def test_a_finding_with_no_time_is_printed(run, tmp_path):
    (tmp_path / "api.log").write_text("no time\n")
    finding = {"id": "F1", "statement": "It has no time.", "start": None, "end": None}
    finding["cited_lines"] = [{"source": "api.log", "line": 1}]
    turns = [{"tool_calls": [{"name": "finding_record", "input": finding}]}, {"text": "Stop."}]
    (tmp_path / "script.json").write_text(json.dumps(turns))

    _, out, _ = run("run", "script.json", "api.log", "--findings")

    assert "  F1  no time  It has no time. (api.log:1)" in out
