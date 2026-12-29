"""The Baseline Chain as 2 versions of a Sweep: as it is, and with cut evidence."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from postmortem.benchmark.__main__ import main

from ._fake_provider import Http, error, reply
from ._scenarios import make_scenario

A, B = "re3-0000000001", "re3-0000000002"
# The chain accepts 200 chunks. A log of this size has 206 chunks: 40 lines, then 34 for each.
LONG = 7_000


def lines(count: int, name: str) -> str:
    return "".join(
        f"2024-01-15T21:{n // 60 % 60:02}:{n % 60:02}Z {name} request {n}\n" for n in range(count)
    )


class ChainReplies(list):
    """Answers each role of the chain. `lead` is the title and the summary of the hypothesis."""

    def __init__(self, provider, *lead, summary="It returns errors.", before=(), **usage) -> None:
        super().__init__(before)
        self._provider, self._usage = provider, usage
        self._hypotheses = [{"title": title, "summary": summary} for title in lead]

    def pop(self, _):
        if self:
            return super().pop(0)
        system = self._provider.requests[-1]["messages"][0]["content"]
        if "impact extraction" in system.replace("-", " "):
            output = {"impact_claims": []}
        elif "root-cause analysis assistant" in system:
            output = {"hypotheses": self._hypotheses}
        elif "FALSIFY" in system:
            output = {"challenged_claim": "The cause.", "severity": "minor"}
        else:
            output = {"status": "supported", "rationale": "The lines show it."}
        return reply(text=json.dumps(output), **self._usage)


@pytest.fixture
def folder(tmp_path, monkeypatch, provider):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POSTMORTEM_LLM_BASE_URL", provider.base_url)
    monkeypatch.setenv("POSTMORTEM_LLM_API_KEY", "test-key")
    monkeypatch.setenv("POSTMORTEM_DATABASE_URL", f"sqlite:///{tmp_path}/product.db")
    logs = {A: {"cartservice": 50, "emailservice": 50}, B: {"cartservice": LONG, "emailservice": 3}}
    for scenario_id, sizes in logs.items():
        make_scenario(scenario_id, tuple(sizes)).save(
            tmp_path / f"scenarios/ground_truth/{scenario_id}.json"
        )
        evidence = tmp_path / "scenarios/evidence" / scenario_id
        evidence.mkdir(parents=True)
        for name, count in sizes.items():
            (evidence / f"{name}.log").write_text(lines(count, name))
    for name, chain in (("chain", {}), ("chain-cut", {"cut_to_chars": 100_000}), ("luna", None)):
        version = {"name": name, "models": {"investigator": "gpt-6-luna"}, "baseline_chain": chain}
        (tmp_path / f"{name}.json").write_text(json.dumps(version))
    return tmp_path


@pytest.fixture
def sweep(folder, provider, capsys):
    def sweep(version, *lead, ids=(A,), out="sweep", set_file=None, replies=None, **options):
        provider.replies = ChainReplies(provider, *lead, **options) if replies is None else replies
        selection = [part for scenario_id in ids for part in ("--id", scenario_id)]
        code = main(
            ["sweep", f"{version}.json", *(("--set", set_file) if set_file else selection)]
            + ["--scenarios", "scenarios", "--out", out, "--parallel", "1"]
        )
        return code, *capsys.readouterr()

    return sweep


def rows(out: str) -> dict[str, list[str]]:
    lines = out[out.index("\nmetric") + 1 :].split("\n\n")[0].splitlines()
    return {name: cells for name, *cells in (re.split(r"  +", line) for line in lines)}


def result(folder, scenario_id=A, kind="results", out="sweep") -> dict:
    return json.loads((folder / out / kind / f"{scenario_id}-1.json").read_bytes())


def evidence_of(request) -> str:
    """The evidence of a request to the chain, without the timeline that repeats it."""
    return request["messages"][1]["content"].split("TIMELINE CANDIDATES")[0]


def test_the_chain_as_it_is_rejects_a_scenario_above_its_limit(sweep, folder, provider):
    code, out, err = sweep("chain", "cartservice fails", ids=(B,))

    assert (code, err, provider.requests) == (0, "", [])
    stored = result(folder, B)
    assert (stored["outcome"], stored["component_match_at_1"]) == ("rejected", False)
    assert "limit of 200" in stored["problem"]
    assert rows(out)["rejected"][0] == "100.0%"
    assert rows(out)["component@1"][0] == "0.0%"


def test_the_chain_answers_a_scenario_below_its_limit(sweep, folder, provider):
    # 3 calls: the impact, the hypotheses, and the challenge of the hypothesis. It has no citation,
    # so there is nothing to verify.
    code, out, err = sweep(
        "chain", "The cartservice deploy is wrong", prompt=1000, completion=100
    )

    assert (code, err) == (0, "")
    assert len(provider.requests) == 3
    assert rows(out)["component@1"][0] == "100.0%"
    stored = result(folder)
    assert (stored["outcome"], stored["steps"]) == ("answered", 3)
    # By hand: 3 times 1,000 tokens at 0.10 and 100 at 0.50, for each 1,000,000.
    assert stored["cost_usd"] == "0.00045"
    run = result(folder, kind="chain_runs")
    assert run["hypotheses"][0]["title"] == "The cartservice deploy is wrong"
    assert [call["input_tokens"] for call in run["model_calls"]] == [1000] * 3


def test_the_chain_uses_the_model_settings_of_the_investigator(sweep, provider):
    sweep("chain", "cartservice fails")

    for request in provider.requests:
        assert (request["model"], request["reasoning_effort"]) == ("gpt-6-luna", "none")
        assert request["response_format"] == {"type": "json_object"}
        assert "tools" not in request
    # The output limits of the roles stay the limits of the chain.
    assert [each["max_completion_tokens"] for each in provider.requests] == [2048, 4096, 2048]


def test_the_cut_keeps_the_latest_lines_in_equal_shares(sweep, provider, folder):
    code, out, _ = sweep("chain-cut", "cartservice fails", ids=(B,))

    assert code == 0
    assert rows(out)["component@1"][0] == "100.0%"
    evidence = evidence_of(provider.requests[1])
    # The short log stays complete, and the long one ends with its last line.
    assert "emailservice request 0\n" in evidence
    assert f"cartservice request {LONG - 1}\n" in evidence
    assert "cartservice request 0\n" not in evidence
    # By hand: the short log has 131 characters, and each long line has 45 and a newline.
    kept = re.findall(r"cartservice request (\d+)$", evidence, re.MULTILINE)
    assert len(kept) == 2_171
    assert kept == [str(n) for n in range(LONG - len(kept), LONG)]
    assert result(folder, B, "chain_runs")["lines_per_container"] == len(kept)


def test_the_cut_stops_at_the_chunk_limit_of_the_chain(sweep, provider, folder):
    text = json.loads((folder / "chain-cut.json").read_text())
    text["baseline_chain"]["cut_to_chars"] = 10_000_000
    (folder / "chain-cut.json").write_text(json.dumps(text))

    _, out, _ = sweep("chain-cut", "cartservice fails", ids=(B,))

    assert rows(out)["rejected"][0] == "0.0%"
    # 1 chunk for the short log. The long one has 199: 40 lines, then 34 for each of 198.
    assert result(folder, B, "chain_runs")["lines_per_container"] == 6_772


def test_the_output_states_the_cut_rule_and_the_missing_fields(sweep):
    _, cut, _ = sweep("chain-cut", "cartservice fails")
    _, full, _ = sweep("chain", "cartservice fails", out="full")

    assert "the latest lines of each container, in equal shares" in cut
    assert "200 chunks" in cut and "100,000 characters" in cut
    assert "in the title" in cut and "in the title" in full
    assert "in equal shares" not in full
    for out in (cut, full):
        assert "no Onset Time" in out
        assert rows(out)["strict match"] == ["not scored"]
        assert rows(out)["consistency"] == ["not scored"]


@pytest.mark.parametrize(
    ("title", "summary", "outcome", "correct"),
    [
        ("Bad deploy of cartservice.", "It returns errors.", "answered", True),
        ("Bad deploy", "The log cartservice.log shows it.", "answered", True),
        ("cartservice", "The cartservice returns errors.", "answered", True),
        ("Bad deploy of emailservice", "It returns errors.", "answered", False),
        ("Bad deploy", "It returns errors.", "invalid", False),
        # The title decides, so a second component in the summary has no effect.
        ("cartservice fails", "The emailservice gets no reply.", "answered", True),
        ("emailservice fails", "The cartservice gets no reply.", "answered", False),
        ("cartservice and emailservice fail", "It is cartservice.", "invalid", False),
        ("Bad deploy", "cartservice gets no reply of emailservice.", "invalid", False),
        # Capitals and spaces have no effect.
        ("Cart service returns null", "It returns errors.", "answered", True),
        ("A null in CartService.get", "It returns errors.", "answered", True),
        # Other names that contain the name of the component.
        ("cartservice-db fails", "The mycartservice waits.", "invalid", False),
        ("The mycart service fails", "A cart is empty.", "invalid", False),
    ],
)
def test_the_lead_hypothesis_must_name_one_component(
    sweep, folder, title, summary, outcome, correct
):
    sweep("chain", title, "The cartservice is the second hypothesis", summary=summary)

    stored = result(folder)
    assert (stored["outcome"], stored["component_match_at_1"]) == (outcome, correct)
    # The chain reports no other match, whatever it says.
    assert (stored["strict_match"], stored["component_match_at_3"]) == (False, False)


def test_a_chain_with_no_hypothesis_is_empty(sweep, folder):
    sweep("chain")

    assert result(folder)["outcome"] == "empty"


def test_a_run_leaves_no_rows_and_no_state(sweep, folder, provider):
    sweep("chain", "cartservice fails", out="one")
    first = [each["messages"] for each in provider.requests]
    provider.requests.clear()
    sweep("chain", "cartservice fails", out="two")

    assert not (folder / "product.db").exists()
    ids = re.compile(r"Artifact [0-9a-f-]+")
    second = [each["messages"] for each in provider.requests]
    assert ids.sub("", json.dumps(second)) == ids.sub("", json.dumps(first))


def test_a_run_that_fails_is_a_result(sweep, folder):
    # The impact call gives a reply, then the hypotheses are not valid, also after the repair.
    impact, broken = reply(text='{"impact_claims": []}'), reply(text='{"hypotheses": 1}')

    code, out, _ = sweep("chain", replies=[impact, broken, broken])

    assert (code, rows(out)["failed"][0]) == (0, "100.0%")
    stored = result(folder)
    assert (stored["outcome"], stored["steps"]) == ("failed", 3)
    assert "schema validation" in stored["problem"]


@pytest.mark.parametrize(
    "replies",
    [
        [Http(401, error("Incorrect API key."))] * 2,
        [reply(text='{"impact_claims": []}')]
        + [Http(429, error("No credit.", code="insufficient_quota"))] * 2,
    ],
)
def test_a_provider_that_cannot_answer_stops_the_sweep(sweep, folder, replies):
    code, _, err = sweep("chain", replies=replies)

    assert code == 2
    assert "run the same command again" in err
    assert not (folder / "sweep/results").exists()


def test_a_provider_error_is_retried(sweep, folder):
    busy = Http(429, error("Slow down."), {"Retry-After-Ms": "1"})

    sweep("chain", "cartservice fails", before=[busy])

    assert result(folder)["component_match_at_1"]
    calls = result(folder, kind="chain_runs")["model_calls"]
    assert [call["error_code"] for call in calls] == ["rate_limited", None, None, None]


def test_the_command_shows_no_log_line_of_the_chain(folder):
    """A log line of the chain can hold the result of a held-out case."""
    held = {"name": "held", "description": "1.", "held_out": True, "scenario_ids": [B]}
    (folder / "held.json").write_text(json.dumps(held))
    done = subprocess.run(
        [sys.executable, "-m", "postmortem.benchmark", "sweep", "chain.json", "--set", "held.json"]
        + ["--scenarios", "scenarios", "--out", "held"],
        env=os.environ | {"PYTHONPATH": str(Path(__file__).parents[1])},
        capture_output=True,
        text=True,
    )

    assert (done.returncode, done.stderr) == (0, "")
    assert B not in done.stdout


@pytest.mark.parametrize("valid_repair", [True, False])
def test_a_truncated_reply_goes_to_the_repair_of_the_chain(sweep, folder, provider, valid_repair):
    """The product gives the cut text to the chain, so each stage makes 2 calls at most."""
    impact = reply(text='{"impact_claims": []}')
    cut = reply(text='{"hypotheses": [{"title": "cart', finish_reason="length")
    fields = [{"title": "cartservice fails", "summary": "It returns errors."}]
    whole = reply(text=json.dumps({"hypotheses": fields}))
    challenge = reply(text='{"challenged_claim": "The cause.", "severity": "minor"}')

    sweep("chain", replies=[impact, cut, *((whole, challenge) if valid_repair else (cut,))])

    assert result(folder)["outcome"] == ("answered" if valid_repair else "failed")
    assert len(provider.requests) == (4 if valid_repair else 3)
    assert "rejected by a deterministic validation gate" in (
        provider.requests[2]["messages"][1]["content"]
    )


def test_a_prompt_that_is_too_long_fails_only_its_own_scenario(sweep, folder):
    too_long = Http(400, error("Too many tokens.", code="context_length_exceeded"))

    # The chain runs a failed stage 2 times.
    code, out, _ = sweep(
        "chain-cut", "cartservice fails", ids=(A, B), before=[too_long, too_long]
    )

    assert code == 0
    assert (result(folder)["outcome"], result(folder, B)["outcome"]) == ("failed", "answered")
    assert "Too many tokens." in result(folder)["problem"]


def test_a_run_that_a_rate_limit_ends_is_not_a_result(sweep, folder, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    busy = Http(429, error("Slow down."))

    # The impact call has a reply. Then the stage runs 2 times with 5 attempts each.
    code, _, err = sweep("chain", replies=[reply(text='{"impact_claims": []}')] + [busy] * 10)

    assert code == 2
    assert "Slow down." in err and "run the same command again" in err
    assert not (folder / "sweep/results").exists()


def test_a_long_prompt_has_more_time_than_a_step(sweep, folder, provider, monkeypatch):
    monkeypatch.setattr("postmortem.investigation.openai_model._TIMEOUT_S", 0.2)
    provider.delay_s = 0.5

    sweep("chain", "cartservice fails")

    assert result(folder)["outcome"] == "answered"
    assert len(provider.requests) == 3


def test_an_empty_log_does_not_stop_the_run(sweep, folder):
    (folder / f"scenarios/evidence/{A}/emailservice.log").write_text("\n")

    code, _, _ = sweep("chain", "cartservice fails")

    assert (code, result(folder)["outcome"]) == (0, "answered")


def test_the_score_reads_the_hypothesis_that_the_product_shows_first(sweep, folder, provider):
    """A critical challenge moves the first hypothesis of the model below the second one."""

    class Challenged(ChainReplies):
        def pop(self, index):
            request = json.dumps(provider.requests[-1]["messages"])
            if "FALSIFY" in request:
                severity = "critical" if "Title: emailservice fails" in request else "minor"
                output = {"challenged_claim": "The cause.", "severity": severity}
                return reply(text=json.dumps(output))
            return super().pop(index)

    chain_replies = Challenged(provider, "emailservice fails", "cartservice fails")

    sweep("chain", replies=chain_replies)

    titles = [each["title"] for each in result(folder, kind="chain_runs")["hypotheses"]]
    assert titles == ["cartservice fails", "emailservice fails"]
    assert result(folder)["component_match_at_1"]


def test_no_request_holds_the_ground_truth(sweep, folder, provider):
    sweep("chain-cut", "cartservice fails")

    sent = json.dumps(provider.requests)
    truth = json.loads((folder / f"scenarios/ground_truth/{A}.json").read_bytes())
    for secret in (A, truth["provenance"]["case"], truth["fault_category"], "root_cause_component"):
        assert secret not in sent


@pytest.mark.parametrize("model", ["restart-rule", "no-model"])
def test_the_chain_needs_a_live_model(sweep, folder, provider, model):
    version = {"name": "x", "models": {"investigator": model}, "baseline_chain": {}}
    (folder / "x.json").write_text(json.dumps(version))

    code, _, err = sweep("x")

    assert (code, provider.requests) == (2, [])
    assert model in err


def propose(component):
    hypothesis = {
        "component": component,
        "fault_category": "code_defect",
        "onset_time": "2024-01-15T21:24:20Z",
        "statement": "It fails.",
        "cited_lines": [{"source": f"{component}.log", "line": 2}],
    }
    return reply(("hypothesis_propose", hypothesis))


def test_a_comparison_with_the_chain_scores_only_the_component(sweep, capsys):
    sweep("chain", "emailservice fails", out="chain")
    sweep("luna", replies=[propose("cartservice")], out="luna")

    assert main(["compare", "chain", "luna"]) == 0

    out, _ = capsys.readouterr()
    assert rows(out)["component@1"][:3] == ["0.0%", "100.0%", "+100.0%"]
    assert rows(out)["strict match"] == ["not scored", "100.0%", "not scored"]
    assert "no Onset Time" in out


def test_a_table_has_one_row_for_each_version(sweep, capsys):
    sweep("luna", ids=(A, B), replies=[propose("cartservice"), propose("emailservice")], out="luna")
    sweep("chain", "cartservice fails", ids=(A, B), out="chain")
    sweep("chain-cut", "cartservice fails", ids=(A, B), out="cut")

    assert main(["table", "luna", "chain", "cut"]) == 0

    out, _ = capsys.readouterr()
    table = out[out.index("\nversion") + 1 :].split("\n\n")[0].splitlines()
    header, luna, chain, cut = (re.split(r"  +", line) for line in table)
    cells = [dict(zip(header, row)) for row in (luna, chain, cut)]
    assert [row["version"] for row in cells] == ["luna", "chain", "chain-cut"]
    assert [row["component@1"] for row in cells] == ["50.0%", "50.0%", "100.0%"]
    assert [row["strict match"] for row in cells] == ["50.0%", "not scored", "not scored"]
    assert [row["rejected"] for row in cells] == ["0.0%", "50.0%", "0.0%"]
    assert "in equal shares" in out and "no Onset Time" in out

    assert main(["report", "chain"]) == 0
    assert "no Onset Time" in capsys.readouterr().out


def test_a_table_needs_the_same_scenarios(sweep, capsys):
    sweep("chain", "cartservice fails", ids=(A,), out="one")
    sweep("chain", "cartservice fails", ids=(B,), out="two")

    assert main(["table", "one", "two"]) == 2
    assert "the same scenarios" in capsys.readouterr().err
