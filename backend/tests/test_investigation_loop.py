from __future__ import annotations

import io
import json
import tempfile
from contextlib import ExitStack

import pytest
from pydantic import ValidationError

from postmortem.evidence import EvidenceStore
from postmortem.investigation import (
    ErrorCode,
    Failed,
    Hypothesis,
    Inconclusive,
    InvestigationTools,
    Limits,
    ModelCall,
    ModelTurn,
    ReplayError,
    ScriptedModel,
    ScriptEndedError,
    ToolCall,
    Trajectory,
    investigate,
    replay,
)

LOG = b"""\
2026-05-09T14:00:00Z INFO  checkout started
2026-05-09T14:00:01Z ERROR payment failed
"""

SEARCH = ToolCall(
    name="lines_search",
    input={"pattern": "ERROR", "source": None, "start": None, "end": None, "cursor": None},
)
FETCH = ToolCall(
    name="lines_fetch", input={"source": "api.log", "first": 1, "last": 2, "cursor": None}
)
PROPOSE = ToolCall(
    name="hypothesis_propose",
    input={
        "component": "api",
        "fault_category": "code_defect",
        "onset_time": "2026-05-09T14:00:01Z",
        "statement": "The payment call fails.",
        "cited_lines": [{"source": "api.log", "line": 2}],
    },
)
MALFORMED = ToolCall(name="lines_search", input='{"pattern": "ERR')
INVALID = ToolCall(name="hypothesis_propose", input={**PROPOSE.input, "component": "cache"})


def turn(*calls: ToolCall, text: str = "") -> ModelTurn:
    return ModelTurn(text=text, tool_calls=calls)


@pytest.fixture
def make_tools(tmp_path):
    with ExitStack() as stores:

        def make(log: bytes = LOG) -> InvestigationTools:
            folder = tempfile.mkdtemp(dir=tmp_path)
            store = stores.enter_context(EvidenceStore(folder))
            store.ingest("api.log", io.BytesIO(log))
            return InvestigationTools(store, components=["api"])

        yield make


@pytest.fixture
def tools(make_tools):
    return make_tools()


class SlowModel:
    """Each turn takes the same number of seconds on the clock of the test."""

    def __init__(self, turns, seconds: float) -> None:
        self.script, self.seconds, self.now = ScriptedModel(turns), seconds, 100.0

    def next_turn(self, prefix, steps):
        self.now += self.seconds
        return self.script.next_turn(prefix, steps)

    def clock(self) -> float:
        return self.now


class SlowTools:
    """Each tool call takes the same number of seconds on the clock of the test."""

    def __init__(self, tools: InvestigationTools, model: SlowModel, seconds: float) -> None:
        self.tools, self.model, self.seconds = tools, model, seconds
        self.definitions, self.features = tools.definitions, tools.features
        self.findings = tools.findings

    def run(self, call: ToolCall):
        self.model.now += self.seconds
        return self.tools.run(call)


class RecordingModel(ScriptedModel):
    """Keeps the prefix and the Steps of each request."""

    def __init__(self, turns) -> None:
        super().__init__(turns)
        self.requests = []

    def next_turn(self, prefix, steps):
        self.requests.append((prefix.model_dump_json(), steps))
        return super().next_turn(prefix, steps)


def no_turn(attempts: int) -> ModelTurn:
    """What the retries give when each attempt failed."""
    call = ModelCall(
        model="small", latency_s=60, error_code=ErrorCode.TIMEOUT, error_message="No data."
    )
    return ModelTurn(
        model_calls=[call.model_copy(update={"attempt": n + 1}) for n in range(attempts)]
    )


def calls_run(trajectory: Trajectory) -> int:
    return sum(len(step.results) for step in trajectory.steps)


def test_a_script_searches_fetches_and_concludes_on_real_evidence(tools):
    model = ScriptedModel([turn(SEARCH, text="Look for errors."), turn(FETCH), turn(PROPOSE)])

    trajectory = investigate(model, tools)

    assert [step.turn.tool_calls[0].name for step in trajectory.steps] == [
        "lines_search",
        "lines_fetch",
        "hypothesis_propose",
    ]
    assert trajectory.steps[0].turn.text == "Look for errors."
    assert "api.log:2: 2026-05-09T14:00:01Z ERROR payment failed" in (
        trajectory.steps[0].results[0].text
    )
    assert isinstance(trajectory.result, Hypothesis)
    assert trajectory.result.component == "api"


def test_the_model_sees_the_error_of_an_invalid_hypothesis_and_can_fix_it(tools):
    model = RecordingModel([turn(INVALID), turn(PROPOSE)])

    trajectory = investigate(model, tools)

    (_, first), (_, second) = model.requests
    assert first == ()
    assert second[0].results[0].is_error
    assert "component" in second[0].results[0].text
    assert isinstance(trajectory.result, Hypothesis)


def test_a_script_that_never_concludes_ends_at_40_tool_calls(tools):
    trajectory = investigate(ScriptedModel([turn(SEARCH)] * 100), tools)

    assert len(trajectory.steps) == calls_run(trajectory) == 40
    assert isinstance(trajectory.result, Inconclusive)
    assert "40 tool calls" in trajectory.result.reason


def test_calls_in_one_turn_and_rejected_calls_count_toward_the_limit(tools):
    turns = [turn(SEARCH, INVALID)] * 2 + [turn(SEARCH, FETCH, PROPOSE)]

    trajectory = investigate(ScriptedModel(turns), tools, Limits(tool_calls=5))

    assert calls_run(trajectory) == 5
    assert len(trajectory.steps[-1].results) == 1
    assert "5 tool calls" in trajectory.result.reason


def test_a_hypothesis_in_the_last_allowed_call_is_accepted(tools):
    model = ScriptedModel([turn(SEARCH), turn(PROPOSE)])

    trajectory = investigate(model, tools, Limits(tool_calls=2))

    assert isinstance(trajectory.result, Hypothesis)


def test_calls_after_the_conclusion_do_not_run(tools):
    trajectory = investigate(ScriptedModel([turn(PROPOSE, SEARCH)]), tools)

    assert calls_run(trajectory) == 1


def test_an_investigation_ends_at_10_minutes(tools):
    model = SlowModel([turn(SEARCH)] * 30, seconds=60)

    trajectory = investigate(model, tools, clock=model.clock)

    assert len(trajectory.steps) == 10
    assert trajectory.steps[-1].ended_s == 600
    assert isinstance(trajectory.result, Inconclusive)
    assert "10 minutes" in trajectory.result.reason


def test_a_turn_that_arrives_after_the_time_limit_runs_no_tool(tools):
    model = SlowModel([turn(PROPOSE)], seconds=601)

    trajectory = investigate(model, tools, clock=model.clock)

    assert calls_run(trajectory) == 0
    assert "10 minutes" in trajectory.result.reason


def test_the_time_limit_stops_the_calls_that_remain_in_a_turn(make_tools):
    model = SlowModel([turn(SEARCH, SEARCH, SEARCH, PROPOSE)], seconds=0)

    recorded = investigate(model, SlowTools(make_tools(), model, 250), clock=model.clock)

    assert recorded.steps[0].times_s == (0, 250, 500, 750)
    assert calls_run(recorded) == 3
    assert "10 minutes" in recorded.result.reason
    assert replay(recorded, make_tools()) == recorded


def test_a_turn_with_no_tool_call_ends_as_inconclusive(tools):
    trajectory = investigate(ScriptedModel([turn(SEARCH), turn(text="I am done.")]), tools)

    assert len(trajectory.steps) == 2
    assert isinstance(trajectory.result, Inconclusive)
    assert "no tool call" in trajectory.result.reason


def test_a_failure_is_not_inconclusive_when_the_time_is_also_over(tools):
    model = SlowModel([no_turn(1)], seconds=601)

    trajectory = investigate(model, tools, clock=model.clock)

    assert trajectory.result == Failed(
        code=ErrorCode.TIMEOUT, reason="The model call failed. Attempts: 1. Last error: No data."
    )


def test_malformed_calls_count_across_steps(tools):
    turns = [turn(MALFORMED, SEARCH, MALFORMED), turn(SEARCH), turn(MALFORMED), turn(PROPOSE)]

    trajectory = investigate(ScriptedModel(turns), tools, Limits(malformed_calls=3))

    assert len(trajectory.steps) == 3
    assert trajectory.result.code is ErrorCode.MALFORMED_TOOL_CALLS


def test_no_call_runs_after_the_last_malformed_call(tools):
    trajectory = investigate(ScriptedModel([turn(*[MALFORMED] * 30)]), tools)

    assert calls_run(trajectory) == 5
    assert isinstance(trajectory.result, Failed)


def test_a_rejected_input_is_not_a_malformed_call(tools):
    turns = [turn(INVALID)] * 9 + [turn(PROPOSE)]

    assert isinstance(investigate(ScriptedModel(turns), tools).result, Hypothesis)


def test_a_script_that_is_too_short_says_so(tools):
    with pytest.raises(ScriptEndedError, match="1 turn"):
        investigate(ScriptedModel([turn(SEARCH)]), tools)


def test_the_prefix_does_not_change_and_the_steps_only_grow(tools):
    model = RecordingModel([turn(SEARCH), turn(INVALID), turn(FETCH, SEARCH), turn(PROPOSE)])

    trajectory = investigate(model, tools)

    prefixes, histories = zip(*model.requests)
    assert len(prefixes) == 4
    assert len(set(prefixes)) == 1
    prefix = json.loads(prefixes[0])
    assert prefix["system"]
    assert prefix["tools"] == [tool.model_dump() for tool in tools.definitions]
    assert list(histories) == [trajectory.steps[:count] for count in range(4)]


def test_the_prefix_is_the_same_for_the_same_evidence(make_tools):
    assert make_tools().definitions == make_tools().definitions


@pytest.mark.parametrize(
    ("turns", "limits", "seconds"),
    [
        ([turn(SEARCH, INVALID), turn(FETCH), turn(PROPOSE)], Limits(), 1.2345),
        ([turn(SEARCH, FETCH)] * 5, Limits(tool_calls=5), 0.1),
        ([turn(SEARCH)] * 30, Limits(), 60),
        ([turn(SEARCH)] * 2, Limits(), 301),
        ([turn(text="I am done.")], Limits(), 1),
        ([turn(SEARCH), no_turn(5)], Limits(), 1),
        ([turn(MALFORMED)] * 2, Limits(malformed_calls=2), 1),
    ],
    ids=["concluded", "call limit", "time limit", "late turn", "no call", "no turn", "malformed"],
)
def test_a_saved_trajectory_replays_to_the_same_steps_and_result(
    make_tools, tmp_path, turns, limits, seconds
):
    model = SlowModel(turns, seconds)
    recorded = investigate(model, make_tools(), limits, model.clock)
    recorded.save(tmp_path / "trajectory.json")

    loaded = Trajectory.load(tmp_path / "trajectory.json")
    replayed = replay(loaded, make_tools())

    assert loaded == recorded
    assert replayed.steps == recorded.steps
    assert replayed.result == recorded.result


def test_a_replay_names_the_first_step_that_differs(make_tools):
    first_line = ToolCall(name="lines_fetch", input={**FETCH.input, "last": 1})
    recorded = investigate(
        ScriptedModel([turn(first_line), turn(SEARCH), turn(PROPOSE)]), make_tools()
    )

    with pytest.raises(ReplayError, match="Step 2"):
        replay(recorded, make_tools(LOG.replace(b"payment", b"refund")))


def test_a_replay_of_a_changed_record_fails(make_tools):
    recorded = investigate(ScriptedModel([turn(SEARCH), turn(PROPOSE)]), make_tools())

    cut = recorded.model_copy(update={"steps": recorded.steps[:1]})
    with pytest.raises(ReplayError, match="last recorded Step"):
        replay(cut, make_tools())
    other = recorded.model_copy(update={"result": Inconclusive(reason="No.")})
    with pytest.raises(ReplayError, match="result"):
        replay(other, make_tools())


def test_the_system_text_states_the_limits(tools):
    model = RecordingModel([turn(PROPOSE)])

    investigate(model, tools, Limits(tool_calls=7, seconds=120))

    assert "7 tool calls and 2 minutes" in json.loads(model.requests[0][0])["system"]


def nested(depth: int) -> list:
    value: list = []
    for _ in range(depth):
        value = [value]
    return value


@pytest.mark.parametrize(
    "value", [float("nan"), "\ud83d", nested(300)], ids=["nan", "text", "deep"]
)
def test_a_turn_that_a_file_cannot_hold_is_rejected_before_it_runs(value):
    with pytest.raises(ValidationError):
        turn(ToolCall(name="lines_search", input={"pattern": value}))


def test_a_turn_text_that_a_file_cannot_hold_is_rejected():
    with pytest.raises(ValidationError):
        turn(text="\ud83d")
