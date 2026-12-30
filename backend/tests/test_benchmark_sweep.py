from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from postmortem.app import create_app
from postmortem.benchmark import Scenario
from postmortem.benchmark.__main__ import main
from postmortem.benchmark.scenario import logs_sha256
from postmortem.benchmark.sweep import code_state
from postmortem.config import Settings

from ._fake_provider import Http, error, reply
from ._scenarios import make_scenario

REPO = Path(__file__).parent
A, B, C, D = (f"re3-000000000{number}" for number in range(1, 5))
FAULTS = {
    A: ("cartservice", "f1"),
    B: ("emailservice", "f2"),
    C: ("emailservice", "f5"),
    D: ("emailservice", "f2"),
}
SEARCH = {"pattern": "request", "source": None, "start": None, "end": None, "cursor": None}
NO_CREDIT = Http(429, error("No credit.", code="insufficient_quota"))
LOG = "2024-01-15T21:23:00Z request\n2024-01-15T21:24:10Z starting the service\n"


def propose(component="cartservice", **usage) -> dict:
    hypothesis = {
        "component": component,
        "fault_category": "code_defect",
        "onset_time": "2024-01-15T21:24:20Z",
        "statement": "The service rejects each request.",
        "cited_lines": [{"source": f"{component}.log", "line": 2}],
    }
    return reply(("hypothesis_propose", hypothesis), **usage)


def write_version(folder, name, models, **fields):
    text = json.dumps({"name": name, "models": models, **fields})
    (folder / f"{name}.json").write_text(text)


@pytest.fixture
def folder(tmp_path, monkeypatch, provider):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POSTMORTEM_LLM_BASE_URL", provider.base_url)
    monkeypatch.setenv("POSTMORTEM_LLM_API_KEY", "test-key")
    for scenario_id, (component, fault_type) in FAULTS.items():
        scenario = make_scenario(
            scenario_id, ("cartservice", "emailservice"), component, fault_type
        )
        scenario.save(tmp_path / f"scenarios/ground_truth/{scenario_id}.json")
        evidence = tmp_path / "scenarios/evidence" / scenario_id
        evidence.mkdir(parents=True)
        for name in scenario.components:
            text = LOG if name == component else LOG.replace("starting the service", "request")
            (evidence / f"{name}.log").write_text(text)
    write_version(tmp_path, "luna", {"investigator": "gpt-6-luna"})
    write_version(tmp_path, "rule", {"investigator": "restart-rule"})
    return tmp_path


@pytest.fixture
def sweep(folder, provider, capsys):
    """Run the sweep command with one Investigation at a time, unless the options say other."""

    def sweep(
        *prepared,
        ids=(A,),
        set_file=None,
        repeats=1,
        out="sweep",
        version="luna",
        options=(),
        replies=None,
    ):
        provider.replies = list(prepared) if replies is None else replies
        selection = [part for scenario_id in ids for part in ("--id", scenario_id)]
        if set_file:
            selection = ["--set", set_file]
        code = main(
            ["sweep", f"{version}.json", *selection, "--scenarios", "scenarios"]
            + ["--repeats", str(repeats), "--out", out, "--parallel", "1", *options]
        )
        return code, *capsys.readouterr()

    return sweep


def rows(out: str) -> dict[str, list[str]]:
    """The cells of each table row, by metric."""
    lines = out[out.index("\nmetric") + 1 :].split("\n\n")[0].splitlines()
    return {name: cells for name, *cells in (re.split(r"  +", line) for line in lines)}


def test_a_sweep_stores_each_result_and_prints_the_table(sweep, folder):
    code, out, err = sweep(
        propose(prompt=1000, completion=100),
        propose("emailservice", prompt=3000, completion=100),
        repeats=2,
    )

    assert (code, err) == (0, "")
    table = rows(out)
    assert table["strict match"][0] == "50.0%"
    assert table["component@1"][0] == "50.0%"
    assert table["inconclusive"][0] == "0.0%"
    assert table["failed"][0] == "0.0%"
    # By hand: 0.10 for 1,000,000 input tokens and 0.50 for output: 0.00015 and 0.00035.
    assert table["cost"][0] == "USD 0.00025"
    assert "Total cost: USD 0.0005" in out

    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    first, second = (
        json.loads((folder / f"sweep/results/{A}-{repeat}.json").read_bytes()) for repeat in (1, 2)
    )
    assert first.pop("latency_s") >= 0
    assert isinstance(first.pop("uncommitted_changes"), bool)
    assert first.pop("commit") == head
    assert first == {
        "version": "luna",
        "scenario_id": A,
        "repeat": 1,
        "outcome": "answered",
        "strict_match": True,
        "component_match_at_1": True,
        "component_match_at_3": True,
        "gold_line_recall": None,
        "problem": None,
        "cost_usd": "0.00015",
        "steps": 1,
    }
    assert (second["repeat"], second["strict_match"]) == (2, False)


def test_a_failed_investigation_stays_in_the_total(sweep, folder):
    rejected = (reply(("lines_search", SEARCH)), Http(400, error("The input is too long.")))

    code, out, _ = sweep(propose(), *rejected, reply(text="I cannot tell."), propose(), repeats=4)

    assert code == 0
    table = rows(out)
    assert table["strict match"][0] == "50.0%"
    assert table["failed"][0] == "25.0%"
    assert table["inconclusive"][0] == "25.0%"
    failed = json.loads((folder / f"sweep/results/{A}-2.json").read_bytes())
    assert failed["outcome"] == "failed"
    assert "The input is too long." in failed["problem"]


def test_the_interval_has_one_cluster_for_each_component_and_fault_type(sweep):
    _, out, _ = sweep(ids=(A, B, D), version="rule")

    assert "Scenarios: 3. Repeats: 1. Clusters: 2." in out
    # The Wilson limit for 2 of 2, because B and D have the same fault.
    assert rows(out)["strict match"] == ["100.0%", "34.2% to 100.0%"]


def test_consistency_is_the_share_of_scenarios_with_all_repeats_correct(sweep):
    wrong_for_b = propose("cartservice")
    # The order of work is A, B, then A, B again.
    _, out, _ = sweep(
        propose(), propose("emailservice"), propose(), wrong_for_b, ids=(A, B), repeats=2
    )

    table = rows(out)
    assert table["strict match"][0] == "75.0%"
    assert table["consistency"][0] == "50.0%"


def test_a_stopped_sweep_resumes_and_repeats_no_finished_investigation(sweep, folder, provider):
    code, _, err = sweep(propose(), NO_CREDIT, repeats=3)

    # The error starts no other Investigation.
    assert (code, len(provider.requests)) == (2, 2)
    assert "run the same command again" in err
    stored = {path.name: path.read_bytes() for path in (folder / "sweep/results").iterdir()}
    assert list(stored) == [f"{A}-1.json"]

    provider.requests.clear()
    code, out, _ = sweep(propose(), propose(), repeats=3)

    assert (code, len(provider.requests)) == (0, 2)
    assert "Stored results: 1 of 3." in out
    assert (folder / f"sweep/results/{A}-1.json").read_bytes() == stored[f"{A}-1.json"]


def test_a_rejected_key_gives_no_result(sweep, provider):
    code, _, err = sweep(Http(401, error("Incorrect API key.")), repeats=3)
    assert (code, len(provider.requests)) == (2, 1)
    assert "Incorrect API key." in err

    _, out, _ = sweep(propose(), propose(), propose(), repeats=3)
    assert rows(out)["strict match"][0] == "100.0%"


def test_two_processes_cannot_run_one_sweep(sweep, provider):
    second = []

    class Replies(list):
        def pop(self, _):
            # The first Sweep waits for its reply while the second one starts.
            if len(provider.requests) == 1:
                second.append(start_sweep())
            return propose()

    def start_sweep():
        command = [sys.executable, "-m", "postmortem.benchmark", "sweep", "luna.json", "--id", A]
        options = ["--scenarios", "scenarios", "--out", "sweep"]
        environment = os.environ | {"PYTHONPATH": str(REPO.parent)}
        return subprocess.run(command + options, env=environment, capture_output=True, text=True)

    code, _, _ = sweep(replies=Replies())

    assert (code, len(provider.requests), len(second)) == (0, 1, 1)
    assert second[0].returncode == 2
    assert "Another process runs" in second[0].stderr


def test_a_finished_sweep_prints_its_table_with_no_key_and_no_call(sweep, provider, monkeypatch):
    _, first, _ = sweep(propose())
    monkeypatch.setenv("POSTMORTEM_LLM_API_KEY", "")
    provider.requests.clear()

    code, out, _ = sweep()

    assert (code, provider.requests) == (0, [])
    assert rows(out) == rows(first)


@pytest.mark.parametrize("change", [{"repeats": 2}, {"ids": (A, B)}, {"version": "rule"}])
def test_a_folder_does_not_mix_two_sweeps(sweep, provider, change):
    sweep(propose())
    provider.requests.clear()

    code, _, err = sweep(propose(), **change)

    assert (code, provider.requests) == (2, [])
    assert "holds a Sweep with" in err


def test_later_gold_lines_do_not_change_the_plan(sweep, folder):
    sweep(propose())
    path = folder / f"scenarios/ground_truth/{A}.json"
    truth = json.loads(path.read_bytes())
    path.write_text(json.dumps({**truth, "gold_lines": [{"source": "cartservice.log", "line": 2}]}))

    code, _, _ = sweep()

    assert code == 0


@pytest.mark.parametrize("parallel", [1, 3])
def test_the_number_of_investigations_at_one_time_has_a_limit(sweep, provider, parallel):
    provider.delay_s = 0.4

    sweep(*[propose() for _ in range(6)], repeats=6, options=("--parallel", str(parallel)))

    assert provider.most_at_one_time == parallel


def test_the_version_switches_the_template_tool(sweep, folder, provider):
    write_version(
        folder, "on", {"investigator": "gpt-6-luna"}, features={"log_templates": True}
    )
    sweep(propose(), out="off")
    code, _, _ = sweep(propose(), version="on", out="on")

    assert code == 0
    off, on = ([t["function"]["name"] for t in r["tools"]] for r in provider.requests)
    assert (len(off), on) == (3, ["templates_list", *off])
    trajectory = json.loads((folder / f"on/trajectories/{A}-1.json").read_bytes())
    assert trajectory["features"] == {"log_templates": True, "findings": False}


def test_each_investigation_starts_from_a_clean_state(sweep, provider):
    turns = (reply(("lines_search", SEARCH)), propose())

    sweep(*turns, *turns, repeats=2)

    bodies = [{k: v for k, v in each.items() if k != "headers"} for each in provider.requests]
    # The second Investigation sends the same requests, so it kept nothing from the first one.
    assert bodies[:2] == bodies[2:]
    assert len(bodies[0]["messages"]) == 2


def test_an_investigation_does_not_see_the_evidence_of_another_scenario(sweep, provider, folder):
    (folder / f"scenarios/evidence/{A}/cartservice.log").write_text("only in A\nonly in A\n")
    search = reply(("lines_search", SEARCH | {"pattern": "only in A"}))

    sweep(propose(), search, propose("emailservice"), ids=(A, B))

    (output,) = [m["content"] for m in provider.requests[-1]["messages"] if m["role"] == "tool"]
    assert output.startswith("0 of 0 matches.")


@pytest.mark.parametrize(
    ("break_it", "message"),
    [
        (lambda f: (f / f"scenarios/evidence/{B}/cartservice.log").unlink(), "are not the logs"),
        (lambda f: write_version(f, "luna", {}), "investigator"),
        (lambda f: write_version(f, "luna", {"investigator": "no-model"}), "no-model"),
        (
            lambda f: write_version(
                f, "luna", {"investigator": "gpt-6-luna"}, features={"x": True}
            ),
            "features.x",
        ),
        (
            lambda f: write_version(
                f, "luna", {"investigator": "restart-rule"}, features={"log_templates": True}
            ),
            "no switches",
        ),
        (
            lambda f: write_version(
                f,
                "luna",
                {"investigator": "gpt-6-luna"},
                features={"log_templates": True},
                baseline_chain={},
            ),
            "no switches",
        ),
        (
            lambda f: (f / f"scenarios/ground_truth/{A}.json").replace(
                f / f"scenarios/ground_truth/{B}.json"
            ),
            A,
        ),
    ],
)
def test_a_mistake_stops_the_sweep_before_a_model_call(sweep, folder, provider, break_it, message):
    break_it(folder)

    code, _, err = sweep(propose(), ids=(A, B))

    assert (code, provider.requests) == (2, [])
    assert message in err
    assert not (folder / "sweep").exists()


def test_each_trajectory_of_a_sweep_opens_on_the_trace_page(sweep, folder):
    sweep(propose(), propose(), repeats=2)

    settings = Settings("sqlite://", None, True, (), trajectory_dir=folder / "sweep/trajectories")
    with TestClient(create_app(settings)) as client:
        listed = client.get("/api/investigations").json()

    assert sorted(each["id"] for each in listed["investigations"]) == [f"{A}-1", f"{A}-2"]


def test_a_held_out_set_prints_no_result_of_one_case(sweep, folder):
    fields = {"name": "held", "description": "1 case.", "held_out": True, "scenario_ids": [A]}
    (folder / "held.json").write_text(json.dumps(fields))

    code, out, err = sweep(propose(), NO_CREDIT, set_file="held.json", repeats=2)
    assert code == 2
    assert "1 of 2 done" in out
    assert A not in out + err

    # The ids of the set do not go around the protection.
    code, out, err = sweep(propose("emailservice"), repeats=2)
    assert (code, out) == (2, "")
    assert "holds a Sweep with" in err

    code, out, _ = sweep(propose("emailservice"), set_file="held.json", repeats=2)
    assert code == 0
    assert rows(out)["strict match"][0] == "50.0%"
    assert A not in out


@pytest.fixture
def report(capsys):
    def report(*folders):
        code = main(["report", *folders])
        return code, *capsys.readouterr()

    return report


def test_a_report_shows_the_splits_apart_and_together(sweep, report):
    sweep(propose(prompt=1000, completion=100), reply(text="?"), ids=(A, B), out="sweeps/dev")
    sweep(propose("cartservice", prompt=3000, completion=100), ids=(C,), out="sweeps/held-out")

    code, out, _ = report("sweeps/dev", "sweeps/held-out")

    assert code == 0
    table = rows(out)
    assert table["metric"] == [
        "dev",
        "95% interval",
        "held-out",
        "95% interval",
        "all",
        "95% interval",
    ]
    # 1 of 2, 0 of 1, and 1 of 3.
    assert table["strict match"][::2] == ["50.0%", "0.0%", "33.3%"]
    assert table["inconclusive"][::2] == ["50.0%", "0.0%", "33.3%"]
    assert (
        "dev: Scenarios: 2. Repeats: 1. Clusters: 2. Outcomes: 1 answered, 0 empty, 1 inconclusive, 0 invalid, 0 failed, 0 rejected."
        in out
    )
    assert "held-out: Scenarios: 1. Repeats: 1. Clusters: 1. Outcomes: 1 answered, 0 empty," in out
    assert (
        "all: Scenarios: 3. Repeats: 1. Clusters: 3. Outcomes: 2 answered, 0 empty, 1 inconclusive,"
        in out
    )
    # By hand: 0.00015, then 0.000125 for the default usage, then 0.00035.
    assert "Total cost: USD 0.000625" in out


def test_a_report_of_one_sweep_is_the_table_of_its_command(sweep, report):
    _, swept, _ = sweep(propose())

    _, out, _ = report("sweep")

    assert out.strip() == swept[swept.index("luna, commit") :].strip()


@pytest.mark.parametrize("folders", [("a/run", "b/run"), ("a/run", "all"), ("a/run", "b/run/.")])
def test_a_report_loses_no_column_when_names_are_equal(sweep, report, folders):
    for scenario_id, folder in zip((A, B), folders):
        sweep(ids=(scenario_id,), out=folder, version="rule")

    code, out, err = report(*folders)

    assert (code, out) == (2, "")
    assert "own name" in err


def test_a_report_joins_only_complete_parts_of_one_benchmark(sweep, report):
    sweep(propose(), out="one")
    sweep(propose(), out="again")
    sweep(propose("emailservice"), ids=(B,), out="two", version="rule")
    sweep(propose(), NO_CREDIT, ids=(B, C), out="half")

    for folders, message in (
        (("one", "again"), "more than one time"),
        (("one", "two"), "one version"),
        (("one", "half"), "has only 1 of 2 results"),
    ):
        code, out, err = report(*folders)
        assert (code, out) == (2, "")
        assert message in err


@pytest.fixture
def compare(capsys):
    def compare(before, after):
        code = main(["compare", before, after])
        return code, *capsys.readouterr()

    return compare


def test_a_sweep_compared_with_itself_shows_no_difference(sweep, compare):
    sweep(
        propose(), propose(), propose("emailservice"), propose(prompt=9999), ids=(A, B), repeats=2
    )

    code, out, _ = compare("sweep", "sweep")

    assert code == 0
    table = rows(out)
    assert len(table) == 10
    # RE3 has no gold lines yet (#100).
    assert table.pop("gold line recall")[2] == "not scored"
    for name, (_, _, difference, interval) in list(table.items())[1:]:
        assert set(re.findall(r"\d", difference + interval.replace("95%", ""))) == {"0"}, name


def test_a_comparison_pairs_the_scenarios(sweep, compare):
    sweep(propose("emailservice"), propose("emailservice"), ids=(A, B), out="old")
    sweep(propose(), propose("emailservice"), ids=(A, B), out="new")

    code, out, _ = compare("old", "new")

    assert code == 0
    # A changed from wrong to correct, and B did not change.
    assert rows(out)["strict match"] == ["50.0%", "100.0%", "+50.0%", "+0.0% to +100.0%"]
    assert rows(out)["cost"][2] == "USD +0.00000"


def test_a_comparison_needs_two_complete_sweeps_of_the_same_scenarios(sweep, compare):
    sweep(propose(), out="one")
    sweep(propose("emailservice"), ids=(B,), out="other")
    sweep(propose(), NO_CREDIT, repeats=2, out="half")

    code, _, err = compare("one", "other")
    assert (code, "the same scenarios" in err) == (2, True)
    code, _, err = compare("one", "half")
    assert (code, "has only 1 of 2 results" in err) == (2, True)


def test_the_restart_rule_is_a_version_with_no_model(sweep, provider, monkeypatch):
    monkeypatch.setenv("POSTMORTEM_LLM_API_KEY", "")

    code, out, _ = sweep(ids=(A, B, C), version="rule")

    assert (code, provider.requests) == (0, [])
    table = rows(out)
    # 3 correct clusters of 3. The Wilson limit for 3 of 3 is 43.8%.
    assert table["strict match"] == ["100.0%", "43.9% to 100.0%"]
    assert table["cost"][0] == "USD 0.00000"


def test_the_restart_rule_selects_the_earliest_restart(sweep, folder):
    late = "2024-01-15T21:30:00Z starting the service\n"
    (folder / f"scenarios/evidence/{B}/cartservice.log").write_text(late)

    _, out, _ = sweep(ids=(B,), version="rule")

    assert rows(out)["strict match"][0] == "100.0%"


@pytest.mark.parametrize(
    "message",
    [
        "2024-01-15 21:24:10.000  INFO 1 --- [       Thread-5] ationConfigEmbeddedWebApplicationContext"
        " : Closing org.springframework.boot.context.embedded.Context@1",
        "2024-01-15 21:24:10.000  INFO 1 --- [           main] route.RouteApplication"
        "                   : Starting RouteApplication v1.0 on host",
        "2024-01-15 21:24:10.000  INFO [carts,,,] 7 --- [           main] sock.cart.CartApplication   "
        ": Started CartApplication in 146.2 seconds",
        "npm verb title npm start",
    ],
)
def test_the_restart_rule_knows_the_messages_of_each_system(sweep, folder, message):
    text = f"2024-01-15T21:23:00Z started order 7\n2024-01-15T21:24:10Z {message}\n"
    (folder / f"scenarios/evidence/{A}/cartservice.log").write_text(text)

    _, out, _ = sweep(version="rule")

    assert rows(out)["strict match"][0] == "100.0%"


def test_the_restart_rule_names_no_cause_without_a_restart(sweep, folder):
    (folder / f"scenarios/evidence/{A}/cartservice.log").write_text(
        "2024-01-15T21:23:00Z request\n"
    )

    _, out, _ = sweep(version="rule")

    assert rows(out)["inconclusive"][0] == "100.0%"


def test_the_code_state_shows_uncommitted_changes(tmp_path):
    def git(*arguments):
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        subprocess.run(
            ["git", *identity, *arguments], cwd=tmp_path, check=True, capture_output=True
        )

    git("init")
    (tmp_path / "code.py").write_text("1")
    git("add", ".")
    git("commit", "-m", "first")

    assert not code_state(tmp_path).uncommitted_changes
    (tmp_path / "new.py").write_text("1")
    assert code_state(tmp_path).uncommitted_changes


def test_a_folder_with_no_git_history_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))

    with pytest.raises(ValueError, match="git cannot read the commit"):
        code_state(tmp_path)


S, M = "long-1-10000", "long-1-100000"


@pytest.fixture
def sized(folder):
    """The same incident at 2 sizes, with 4 gold lines in each."""
    for scenario_id, line_count in ((S, 10_000), (M, 100_000)):
        gold = [{"source": "cartservice.log", "line": line} for line in (1, 2, 3, 4)]
        fields = {"tier": "long_evidence", "line_count": line_count, "gold_lines": gold}
        scenario = make_scenario(scenario_id, ("cartservice", "emailservice"), **fields)
        scenario.save(folder / f"scenarios/ground_truth/{scenario_id}.json")
        evidence = folder / "scenarios/evidence" / scenario_id
        evidence.mkdir()
        for name in scenario.components:
            (evidence / f"{name}.log").write_text(LOG * 4)
    return folder


def cite(*lines, component="cartservice"):
    """Propose a cause with these lines. The second value of each pair is the source."""
    cited = [{"source": f"{source}.log", "line": line} for line, source in lines]
    fields = {
        "component": component,
        "fault_category": "code_defect",
        "onset_time": "2024-01-15T21:24:20Z",
        "statement": "The service rejects each request.",
        "cited_lines": cited,
    }
    return reply(("hypothesis_propose", fields))


def test_the_table_shows_each_size(sweep, sized):
    # 2 of the 4 gold lines, one of them cited twice, with 2 lines that are not gold.
    half = cite(
        (1, "cartservice"),
        (2, "cartservice"),
        (2, "cartservice"),
        (1, "emailservice"),
        (7, "cartservice"),
    )
    quarter = cite((3, "cartservice"), component="emailservice")

    # The order of work is the order of the names: 10,000 lines, then 100,000.
    code, out, _ = sweep(half, quarter, ids=(M, S))

    assert code == 0
    table = rows(out)
    assert table["metric"][::2] == ["10,000 lines", "100,000 lines", "all"]
    assert table["strict match"][::2] == ["100.0%", "0.0%", "50.0%"]
    assert table["gold line recall"][::2] == ["50.0%", "25.0%", "37.5%"]
    assert table["cost"][::2] == ["USD 0.00013", "USD 0.00013", "USD 0.00013"]
    assert all(cell.endswith(" s") for cell in table["latency"][::2])
    assert "10,000 lines: Scenarios: 1. Repeats: 1. Clusters: 1. Outcomes: 1 answered" in out
    assert "all: Scenarios: 2. Repeats: 1. Clusters: 1. Outcomes: 2 answered" in out


def test_an_investigation_with_no_answer_cites_no_gold_line(sweep, sized):
    rejected = Http(400, error("The input is too long."))
    search = reply(("lines_search", SEARCH))

    _, out, _ = sweep(
        cite((1, "cartservice")), reply(text="?"), search, rejected, ids=(S,), repeats=3
    )

    # 1 of 4 in 1 of 3 Investigations.
    assert rows(out)["gold line recall"][0] == "8.3%"
    assert rows(out)["metric"][0] == "10,000 lines"


def test_changed_evidence_or_ground_truth_stops_a_sweep(sweep, sized, provider):
    path = sized / f"scenarios/ground_truth/{S}.json"
    logs = (sized / "scenarios/evidence" / S).iterdir()
    scenario = Scenario.load(path).model_copy(update={"evidence_sha256": logs_sha256(logs)})
    scenario.save(path)
    fields = {"name": "sized", "description": "1 size.", "scenario_ids": [S]}
    (sized / "sized.json").write_text(json.dumps({**fields, "checksums": {S: scenario.checksum}}))
    assert sweep(cite((1, "cartservice")), set_file="sized.json")[0] == 0
    provider.requests.clear()

    scenario.model_copy(update={"gold_lines": ()}).save(path)
    code, _, err = sweep(set_file="sized.json")
    assert (code, provider.requests) == (2, [])
    assert f"{S} has the checksum" in err

    scenario.save(path)
    (sized / f"scenarios/evidence/{S}/cartservice.log").write_text(LOG)
    code, _, err = sweep(set_file="sized.json")
    assert (code, provider.requests) == (2, [])
    assert f"The logs of {S} do not match" in err

    # Results on the old evidence do not mix with results on the new evidence.
    logs = (sized / "scenarios/evidence" / S).iterdir()
    scenario.model_copy(update={"evidence_sha256": logs_sha256(logs)}).save(path)
    code, _, err = sweep(ids=(S,))
    assert (code, provider.requests) == (2, [])
    assert "holds a Sweep with" in err


def test_the_plan_of_a_generated_scenario_keeps_its_gold_lines(sweep, sized):
    sweep(cite((1, "cartservice")), ids=(S,))

    (scenario,) = json.loads((sized / "sweep/sweep.json").read_bytes())["scenarios"]
    assert len(scenario["gold_lines"]) == 4
