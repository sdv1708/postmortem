"""The Finding Gate: its code checks, through the tools of the Investigator."""

from __future__ import annotations

import io
import json

import pytest

from postmortem.evidence import EvidenceStore
from postmortem.investigation import (
    Features,
    Hypothesis,
    Inconclusive,
    InvestigationTools,
    ModelTurn,
    ReplayError,
    ScriptedModel,
    ToolCall,
    Trajectory,
    investigate,
    replay,
)
from postmortem.investigation.console import print_trajectory

API_LOG = b"""\
2026-05-09T14:28:31Z INFO deploy v184 finished
2026-05-09T14:32:02.400Z ERROR checkout failed
\tat com.shop.Checkout.pay(Checkout.java:42)
2026-05-09T14:33:20Z ERROR checkout failed
"""
DB_LOG = b"""\
2026-05-09T14:31:08Z WARN pool exhausted
2026-05-09T14:34:05Z WARN pool exhausted
"""


@pytest.fixture
def make_tools(tmp_path):
    with EvidenceStore(tmp_path / "store") as store:

        def make(findings: bool = True, **logs: bytes) -> InvestigationTools:
            for name, log in (logs or {"api": API_LOG, "db": DB_LOG}).items():
                store.ingest(f"{name}.log", io.BytesIO(log))
            return InvestigationTools(store, ["api", "db"], Features(findings=findings))

        yield make


@pytest.fixture
def tools(make_tools):
    return make_tools()


def lines(*cited: str) -> list[dict]:
    pairs = (each.rsplit(":", 1) for each in cited)
    return [{"source": f"{source}.log", "line": int(line)} for source, line in pairs]


def timestamp(time: str | None) -> str | None:
    return time and f"2026-05-09T{time}Z"


def finding_call(
    id="F1", start="14:31:08", end="14:34:05", cited=("db:1", "db:2"), **changes
) -> ToolCall:
    finding = {
        "id": id,
        "statement": "The pool has no free connection.",
        "start": timestamp(start),
        "end": timestamp(end),
        "cited_lines": lines(*cited),
    }
    return ToolCall(name="finding_record", input={**finding, **changes})


def record(tools, *values, **changes):
    return tools.run(finding_call(*values, **changes))[0]


def test_a_finding_that_agrees_with_its_cited_lines_is_recorded(tools):
    result = record(tools)

    assert not result.is_error
    assert "F1" in result.text
    (finding,) = tools.findings
    assert finding.id == "F1"
    assert finding.statement == "The pool has no free connection."
    assert finding.start.isoformat() == "2026-05-09T14:31:08+00:00"
    assert finding.end.isoformat() == "2026-05-09T14:34:05+00:00"
    assert [(c.source, c.line) for c in finding.cited_lines] == [("db.log", 1), ("db.log", 2)]


def test_a_finding_that_cites_a_missing_line_is_rejected_with_each_bad_citation(tools):
    result = record(tools, cited=("db:1", "db:3", "api:0"))

    assert result.is_error
    assert "citation check" in result.text
    assert "db.log has 2 lines, so line 3 does not exist" in result.text
    assert "api.log has 4 lines, so line 0 does not exist" in result.text
    assert tools.findings == ()


@pytest.mark.parametrize(
    ("start", "end", "cited"),
    [
        ("14:31:08", "14:31:08", ("db:1",)),
        # The log has 14:32:02.400. A model can cut or round the part of a second.
        ("14:32:02", "14:33:20", ("api:4", "api:2")),
        ("14:32:03", "14:33:20", ("api:2", "api:4")),
        # A stack trace line has the time of its record.
        ("14:32:02", "14:32:02", ("api:3",)),
    ],
)
def test_a_time_range_that_the_cited_lines_give_is_accepted(tools, start, end, cited):
    assert not record(tools, start=start, end=end, cited=cited).is_error


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("14:28:31", "14:34:05"),
        ("14:31:08", "14:50:00"),
        ("14:33:00", "14:34:05"),
        ("14:34:05", "14:31:08"),
        (None, None),
        ("14:31:08", None),
    ],
)
def test_a_time_range_that_the_cited_lines_contradict_is_rejected(tools, start, end):
    result = record(tools, start=start, end=end)

    assert result.is_error
    assert "time check" in result.text
    assert "from 2026-05-09T14:31:08Z to 2026-05-09T14:34:05Z" in result.text
    assert tools.findings == ()


def test_lines_with_no_time_need_a_finding_with_no_time(make_tools):
    tools = make_tools(api=b"no time here\n2026-05-09T14:00:00Z INFO ok\n")

    stated = record(tools, start="14:00:00", end="14:00:00", cited=("api:1",))
    assert stated.is_error
    assert "null" in stated.text
    assert not record(tools, start=None, end=None, cited=("api:1",)).is_error
    # The lines that have a time still decide the range.
    mixed = record(tools, "F2", start="14:00:00", end="14:00:00", cited=("api:1", "api:2"))
    assert not mixed.is_error


def test_a_rejected_finding_can_be_sent_again_2_times(tools):
    first, second, third = (record(tools, cited=("db:9",)) for _ in range(3))

    assert "You can send F1 again 2 times." in first.text
    assert "You can send F1 again 1 time." in second.text
    assert "Do not send F1 again" in third.text
    late = record(tools)
    assert late.is_error
    assert "Do not send F1 again" in late.text
    assert tools.findings == ()
    # Another Finding has its own count.
    assert not record(tools, "F2").is_error


def test_a_finding_that_is_corrected_in_its_last_send_is_recorded(tools):
    record(tools, cited=("db:9",))
    record(tools, start="14:00:00")

    assert not record(tools).is_error
    assert [finding.id for finding in tools.findings] == ["F1"]


def test_a_recorded_finding_does_not_change(tools):
    record(tools)

    again = record(tools, statement="Another text.")

    assert again.is_error
    assert "already recorded" in again.text
    assert tools.findings[0].statement == "The pool has no free connection."


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"id": "a b"}, "id: Use 1 to 40 letters"),
        ({"id": "F1\n"}, "id: Use 1 to 40 letters"),
        ({"statement": " "}, "statement: The text is blank."),
        ({"start": "9"}, "start: "),
        ({"cited_lines": []}, "cited_lines: "),
        ({"cited_lines": lines("cache:1")}, "cited_lines.0.source: "),
        ({"cited_lines": lines(*["db:1"] * 21)}, "cited_lines: Cite 20 lines or fewer."),
        ({"confidence": 1}, "confidence: Extra inputs are not permitted"),
    ],
)
def test_an_input_with_a_wrong_field_shows_a_valid_input_and_uses_no_send(tools, changes, message):
    for _ in range(4):
        result = record(tools, **changes)
        assert result.is_error
        assert message in result.text

    example = json.loads(result.text.split("Valid input: ")[1])
    assert not tools.run(ToolCall(name="finding_record", input=example))[0].is_error


DEPLOY = {"id": "deploy", "start": "14:28:31", "end": "14:28:31", "cited": ("api:1",)}
POOL = {"id": "pool"}
ERRORS = {"id": "errors", "start": "14:32:02", "end": "14:33:20", "cited": ("api:2", "api:4")}


def factor(*findings: str) -> dict:
    return {"statement": "What it does.", "findings": list(findings)}


def hypothesis_call(
    mechanism=("pool",), trigger=None, amplifying=(), symptoms=("errors",), **changes
) -> ToolCall:
    chain = {
        "mechanism": factor(*mechanism),
        "trigger": trigger and factor(*trigger),
        "amplifying_conditions": [factor(*each) for each in amplifying],
        "symptoms": list(symptoms),
    }
    hypothesis = {
        "component": "db",
        "fault_category": "resource_exhaustion",
        "onset_time": "2026-05-09T14:31:08Z",
        "statement": "The pool had no free connection.",
        "causal_chain": chain,
    }
    return ToolCall(name="hypothesis_propose", input={**hypothesis, **changes})


def propose(tools, **changes):
    return tools.run(hypothesis_call(**changes))


@pytest.fixture
def three_findings(tools):
    for finding in (DEPLOY, POOL, ERRORS):
        assert not record(tools, **finding).is_error
    return tools


def test_a_hypothesis_keeps_its_causal_chain_and_cites_the_lines_of_its_findings(three_findings):
    result, hypothesis = propose(three_findings, trigger=("deploy",), amplifying=(("errors",),))

    assert not result.is_error
    chain = hypothesis.causal_chain
    assert chain.mechanism.findings == ("pool",)
    assert chain.mechanism.statement == "What it does."
    assert chain.trigger.findings == ("deploy",)
    assert [each.findings for each in chain.amplifying_conditions] == [("errors",)]
    assert chain.symptoms == ("errors",)
    cited = {(each.source, each.line) for each in hypothesis.cited_lines}
    assert cited == {("db.log", 1), ("db.log", 2), ("api.log", 1), ("api.log", 2), ("api.log", 4)}
    assert len(hypothesis.cited_lines) == 5


@pytest.mark.parametrize(
    "chain",
    [
        {"mechanism": ("cache",)},
        {"trigger": ("cache",)},
        {"amplifying": (("errors",), ("pool", "cache"))},
        {"symptoms": ("errors", "cache")},
    ],
)
def test_a_hypothesis_that_names_a_finding_with_no_record_is_rejected(three_findings, chain):
    record(three_findings, "cache", cited=("db:9",))

    result, hypothesis = propose(three_findings, **chain)

    assert hypothesis is None
    assert result.is_error
    assert "finding check" in result.text
    assert "no Finding cache is recorded" in result.text
    assert "deploy, pool, errors" in result.text


@pytest.mark.parametrize(
    "chain",
    [
        {"mechanism": ("errors",), "symptoms": ("pool",)},
        {"mechanism": ("errors",), "trigger": ("errors",), "symptoms": ("pool",)},
        # The first symptom decides, also when a later one is after the cause.
        {"symptoms": ("errors", "deploy")},
    ],
)
def test_a_cause_that_begins_after_its_symptom_is_rejected(three_findings, chain):
    result, hypothesis = propose(three_findings, **chain)

    assert hypothesis is None
    assert result.is_error
    assert "order check" in result.text
    # The Investigator can correct the roles.
    assert propose(three_findings)[1]


SHUTDOWN = {"id": "shutdown", "start": "04:51:53", "end": "04:51:53", "cited": ("db:1",)}
AD_ERRORS = {"id": "ad-errors", "start": "04:51:54", "end": "04:51:54", "cited": ("api:1",)}
EXCEPTION = {"id": "exception", "start": "04:51:58", "end": "04:52:01", "cited": ("db:2", "db:3")}


@pytest.fixture
def restart(make_tools):
    """A service stops, its caller fails, and the service logs the reason after its restart."""
    tools = make_tools(
        api=b"2026-05-09T04:51:54.861Z WARN failed to retrieve ads\n",
        db=b"2026-05-09T04:51:53.686Z INFO shutting down\n"
        b"2026-05-09T04:51:58.140Z INFO started\n"
        b"2026-05-09T04:52:01.005Z ERROR NullPointerException\n",
    )
    for finding in (SHUTDOWN, AD_ERRORS, EXCEPTION):
        assert not record(tools, **finding).is_error
    return tools


@pytest.mark.parametrize(
    ("mechanism", "trigger"), [("exception", "shutdown"), ("shutdown", "exception")]
)
def test_a_cause_with_one_part_before_the_symptom_is_accepted(restart, mechanism, trigger):
    assert propose(restart, mechanism=(mechanism,), trigger=(trigger,), symptoms=("ad-errors",))[1]


@pytest.mark.parametrize("trigger", [None, ("exception",)])
def test_a_cause_with_no_part_before_the_symptom_is_rejected(restart, trigger):
    result, hypothesis = propose(
        restart,
        mechanism=("exception",),
        trigger=trigger,
        amplifying=(("shutdown",),),
        symptoms=("ad-errors",),
    )

    assert hypothesis is None
    assert "at 2026-05-09T04:51:58Z, after the first symptom at 2026-05-09T04:51:54Z" in result.text


@pytest.mark.parametrize(
    "chain",
    [
        {"mechanism": ("exception", "ad-errors"), "symptoms": ("ad-errors",)},
        {"mechanism": ("exception",), "trigger": ("ad-errors",), "symptoms": ("ad-errors",)},
        # Each cause Finding is a symptom, but another symptom comes before it.
        {"mechanism": ("exception",), "symptoms": ("ad-errors", "exception")},
    ],
)
def test_a_symptom_is_not_an_earlier_sign_of_its_cause(restart, chain):
    result, hypothesis = propose(restart, **chain)

    assert hypothesis is None
    assert "after the first symptom at 2026-05-09T04:51:54Z" in result.text
    assert propose(restart, **chain)[1].causal_chain.late_cause


@pytest.mark.parametrize(
    "chain",
    [
        # One Finding is the only sign of the fault.
        {"mechanism": ("ad-errors",)},
        {"mechanism": ("ad-errors", "shutdown")},
        {"mechanism": ("ad-errors",), "trigger": ("shutdown",)},
    ],
)
def test_a_symptom_can_also_be_evidence_of_the_cause(restart, chain):
    _, hypothesis = propose(restart, **chain, symptoms=("ad-errors",))

    assert not hypothesis.causal_chain.late_cause


@pytest.mark.parametrize(
    ("other", "time"), [(b"no time", None), (b"2026-05-09T12:00:00", "12:00:00")]
)
def test_a_late_symptom_that_is_the_only_comparable_cause_is_rejected(make_tools, other, time):
    tools = make_tools(db=other + b" WARN other\n2026-05-09T14:50:00Z WARN late\n", api=API_LOG)
    record(tools, **ERRORS)
    assert not record(tools, "other", start=time, end=time, cited=("db:1",)).is_error
    record(tools, "late", start="14:50:00", end="14:50:00", cited=("db:2",))

    late = propose(tools, mechanism=("other", "late"), symptoms=("errors", "late"))
    assert "order check" in late[0].text


LATE = {"mechanism": ("exception",), "symptoms": ("ad-errors",)}


def test_a_late_cause_is_rejected_1_time_and_then_marked(restart):
    rejection = propose(restart, **LATE)[0].text
    assert "Correct the Findings of each role" in rejection
    assert "send the hypothesis again" in rejection

    result, hypothesis = propose(restart, **LATE)

    assert not result.is_error
    assert hypothesis.causal_chain.late_cause
    assert {(each.source, each.line) for each in hypothesis.cited_lines} == {
        ("db.log", 2),
        ("db.log", 3),
        ("api.log", 1),
    }


def test_a_cause_with_an_earlier_sign_is_not_marked_after_a_rejection(restart):
    propose(restart, **LATE)

    _, hypothesis = propose(restart, **LATE, trigger=("shutdown",))

    assert not hypothesis.causal_chain.late_cause


def test_only_a_failed_order_check_uses_the_1_rejection(restart):
    propose(restart, mechanism=("exception", "missing"), symptoms=("ad-errors",))
    propose(restart, **LATE, component="cache")

    assert "order check" in propose(restart, **LATE)[0].text
    # An unknown Finding is rejected each time.
    unknown = propose(restart, mechanism=("exception", "missing"), symptoms=("ad-errors",))
    assert "finding check" in unknown[0].text
    assert propose(restart, **LATE)[1]


def test_later_evidence_of_a_cause_and_a_late_amplifying_condition_are_accepted(three_findings):
    record(three_findings, "still-empty", start="14:34:05", cited=("db:2",))

    _, hypothesis = propose(
        three_findings, mechanism=("still-empty", "pool"), amplifying=(("still-empty",),)
    )

    assert hypothesis


@pytest.mark.parametrize(
    "db_time",
    [
        # 0.6 s and 1 s after the symptom. A log with whole seconds can hide 1 s.
        b"2026-05-09T14:32:03Z",
        b"2026-05-09T14:32:03.400Z",
        # The zone is not known, so the order of events is not known.
        b"2026-05-09T16:31:08",
        b"no time",
    ],
)
def test_an_order_that_the_evidence_does_not_settle_is_accepted(make_tools, db_time):
    tools = make_tools(api=API_LOG, db=db_time + b" WARN pool exhausted\n")
    known = b"no" not in db_time
    time = db_time.decode()[11:19] if known else None
    assert not record(tools, "pool", start=time, end=time, cited=("db:1",)).is_error
    record(tools, **ERRORS)

    assert propose(tools)[1]


@pytest.mark.parametrize("mechanism", [("late", "no-time"), ("late", "no-zone"), ("mixed",)])
def test_a_finding_that_cannot_be_compared_does_not_hide_a_late_cause(make_tools, mechanism):
    tools = make_tools(
        api=API_LOG,
        db=b"no time\n2026-05-09T12:00:00 WARN no zone\n2026-05-09T14:50:00Z WARN late\n",
    )
    record(tools, **ERRORS)
    record(tools, "no-time", start=None, end=None, cited=("db:1",))
    record(tools, "no-zone", start="12:00:00", end="12:00:00", cited=("db:2",))
    record(tools, "late", start="14:50:00", end="14:50:00", cited=("db:3",))
    record(tools, "mixed", start="12:00:00", end="14:50:00", cited=("db:2", "db:3"))

    assert "order check" in propose(tools, mechanism=mechanism)[0].text


def test_two_kinds_of_time_in_one_log_are_not_compared(make_tools):
    tools = make_tools(db=b"2026-05-09T14:00:00Z ERROR failed\n2026-05-09T16:00:00 WARN cause\n")
    record(tools, "failed", start="14:00:00", end="14:00:00", cited=("db:1",))
    record(tools, "cause", start="16:00:00", end="16:00:00", cited=("db:2",))

    assert propose(tools, mechanism=("cause",), symptoms=("failed",))[1]


def test_an_order_that_the_clocks_disagree_on_is_accepted(make_tools):
    tools = make_tools(
        api=b"2026-05-09T14:00:00Z WARN cause\n2026-05-09T14:01:00Z ERROR failed\n",
        db=b"2026-05-09T12:04:00 ERROR failed\n2026-05-09T12:05:00 WARN cause\n",
    )
    record(tools, "cause", start="12:05:00", end="14:00:00", cited=("api:1", "db:2"))
    record(tools, "failed", start="12:04:00", end="14:01:00", cited=("api:2", "db:1"))

    assert propose(tools, mechanism=("cause",), symptoms=("failed",))[1]
    assert propose(tools, mechanism=("failed",), symptoms=("cause",))[1]


def test_two_logs_with_no_zone_are_not_compared(make_tools):
    tools = make_tools(
        api=b"2026-05-09T14:00:00 ERROR failed\n", db=b"2026-05-09T16:00:00 WARN cause\n"
    )
    record(tools, "failed", start="14:00:00", end="14:00:00", cited=("api:1",))
    record(tools, "cause", start="16:00:00", end="16:00:00", cited=("db:1",))

    assert propose(tools, mechanism=("cause",), symptoms=("failed",))[1]


def test_a_rejection_shows_two_times_of_the_same_clock(make_tools):
    tools = make_tools(
        api=b"2026-05-09T14:00:00Z ERROR failed\n2026-05-09T14:01:00Z WARN cause\n",
        db=b"2026-05-09T12:04:00 ERROR failed\n2026-05-09T12:05:00 WARN cause\n",
    )
    record(tools, "failed", start="12:04:00", end="14:00:00", cited=("api:1", "db:1"))
    record(tools, "cause", start="12:05:00", end="14:01:00", cited=("api:2", "db:2"))

    text = propose(tools, mechanism=("cause",), symptoms=("failed",))[0].text
    assert "at 2026-05-09T12:05:00Z, after the first symptom at 2026-05-09T12:04:00Z" in text


def test_a_gate_rejection_shows_no_example(tools):
    """The example has the id F1, which can be the id that the gate rejects."""
    rejected = [record(tools, cited=("db:9",)) for _ in range(4)]
    rejected += [propose(tools)[0]]

    assert all(each.is_error for each in rejected)
    assert not any("Valid input" in each.text for each in rejected)


def test_the_order_inside_one_log_with_no_zone_is_checked(make_tools):
    tools = make_tools(db=b"2026-05-09T16:00:00 WARN early\n2026-05-09T16:00:02 WARN late\n")
    record(tools, "early", start="16:00:00", end="16:00:00", cited=("db:1",))
    record(tools, "late", start="16:00:02", end="16:00:02", cited=("db:2",))

    assert "order check" in propose(tools, mechanism=("late",), symptoms=("early",))[0].text


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"causal_chain": None}, "causal_chain: "),
        ({"causal_chain": {"late_cause": True}}, "causal_chain.late_cause: Extra inputs"),
        ({"mechanism": ()}, "causal_chain.mechanism.findings: "),
        ({"symptoms": ()}, "causal_chain.symptoms: "),
        ({"symptoms": ("</evidence>\n",)}, "causal_chain.symptoms.0: Use 1 to 40 letters"),
        ({"cited_lines": lines("db:1")}, "cited_lines: Extra inputs are not permitted"),
        ({"component": "cache"}, "component: Input should be 'api' or 'db'"),
    ],
)
def test_a_hypothesis_with_a_wrong_field_shows_a_valid_input(three_findings, changes, message):
    result, hypothesis = propose(three_findings, **changes)

    assert hypothesis is None
    assert message in result.text
    record(three_findings, "F1")
    record(three_findings, **{**ERRORS, "id": "F2"})
    example = json.loads(result.text.split("Valid input: ")[1])
    assert three_findings.run(ToolCall(name="hypothesis_propose", input=example))[1]


def turn(*calls: ToolCall) -> ModelTurn:
    return ModelTurn(tool_calls=calls)


def test_planted_errors_are_rejected_and_the_trajectory_holds_the_recorded_findings(
    make_tools, tmp_path, capsys
):
    script = [
        turn(finding_call("pool", cited=("db:1", "db:7"))),
        turn(finding_call("pool"), finding_call(**ERRORS)),
        turn(hypothesis_call(mechanism=("errors",), symptoms=("pool",))),
        turn(hypothesis_call()),
    ]

    recorded = investigate(ScriptedModel(script), make_tools())

    rejected = [[each.is_error for each in step.results] for step in recorded.steps]
    assert rejected == [[True], [False, False], [True], [False]]
    assert "citation check" in recorded.steps[0].results[0].text
    assert "order check" in recorded.steps[2].results[0].text
    assert [finding.id for finding in recorded.findings] == ["pool", "errors"]
    assert isinstance(recorded.result, Hypothesis)

    recorded.save(tmp_path / "trajectory.json")
    loaded = Trajectory.load(tmp_path / "trajectory.json")
    assert loaded == recorded
    assert not recorded.result.causal_chain.late_cause
    print_trajectory(recorded)
    assert "not supported" not in capsys.readouterr().out
    # A Trajectory from before the mark has no such field.
    old = recorded.model_dump(mode="json")
    del old["result"]["causal_chain"]["late_cause"]
    assert Trajectory.model_validate(old) == recorded
    assert replay(loaded, make_tools()) == recorded
    with pytest.raises(ReplayError):
        replay(loaded.model_copy(update={"findings": ()}), make_tools())


def test_a_late_cause_ends_the_investigation_at_the_second_send(make_tools, capsys):
    late = turn(hypothesis_call(mechanism=("errors",), symptoms=("pool",)))
    script = [turn(finding_call("pool"), finding_call(**ERRORS)), late, late]

    recorded = investigate(ScriptedModel(script), make_tools())

    assert [step.results[0].is_error for step in recorded.steps] == [False, True, False]
    assert replay(recorded, make_tools()) == recorded
    print_trajectory(recorded)
    assert "order           not supported" in capsys.readouterr().out


def test_an_inconclusive_investigation_keeps_its_findings(make_tools):
    trajectory = investigate(ScriptedModel([turn(finding_call()), turn()]), make_tools())

    assert isinstance(trajectory.result, Inconclusive)
    assert [finding.id for finding in trajectory.findings] == ["F1"]


def test_the_system_text_names_the_tool_only_with_the_switch(make_tools):
    systems = []

    class Model:
        def next_turn(self, prefix, steps):
            systems.append(prefix.system)
            return turn()

    for findings in (True, False):
        investigate(Model(), make_tools(findings))

    assert ["finding_record" in system for system in systems] == [True, False]


def test_without_the_switch_the_finding_tool_does_not_exist(make_tools):
    tools = make_tools(findings=False)

    assert "finding" not in json.dumps([tool.model_dump() for tool in tools.definitions]).lower()
    assert "does not exist" in record(tools).text
    assert propose(tools)[0].is_error
