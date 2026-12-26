from __future__ import annotations

import io
import json
import re

import pytest

from postmortem.evidence import EvidenceStore
from postmortem.investigation import (
    Hypothesis,
    Inconclusive,
    InvestigationTools,
    Limits,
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
INVALID = ToolCall(name="hypothesis_propose", input={**PROPOSE.input, "component": "cache"})


def turn(*calls: ToolCall, text: str = "") -> ModelTurn:
    return ModelTurn(text=text, tool_calls=calls)


@pytest.fixture
def make_tools(tmp_path):
    stores = []

    def make(log: bytes = LOG) -> InvestigationTools:
        store = EvidenceStore(tmp_path / f"store{len(stores)}")
        stores.append(store)
        store.ingest("api.log", io.BytesIO(log))
        return InvestigationTools(store, components=["api"])

    yield make
    for store in stores:
        store.__exit__()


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
    seen = []

    class Model(ScriptedModel):
        def next_turn(self, prefix, steps):
            seen.append(steps)
            return super().next_turn(prefix, steps)

    trajectory = investigate(Model([turn(INVALID), turn(PROPOSE)]), tools)

    assert seen[0] == ()
    assert seen[1][0].results[0].is_error
    assert "component" in seen[1][0].results[0].text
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


def test_a_turn_with_no_tool_call_ends_as_inconclusive(tools):
    trajectory = investigate(ScriptedModel([turn(SEARCH), turn(text="I am done.")]), tools)

    assert len(trajectory.steps) == 2
    assert isinstance(trajectory.result, Inconclusive)
    assert "no tool call" in trajectory.result.reason


def test_a_script_that_is_too_short_says_so(tools):
    with pytest.raises(ScriptEndedError, match="1 turn"):
        investigate(ScriptedModel([turn(SEARCH)]), tools)


def test_the_prefix_does_not_change_and_the_steps_only_grow(tools):
    prefixes, histories = [], []

    class Model(ScriptedModel):
        def next_turn(self, prefix, steps):
            prefixes.append(prefix.model_dump_json().encode())
            histories.append([step.model_dump_json() for step in steps])
            return super().next_turn(prefix, steps)

    turns = [turn(SEARCH), turn(INVALID), turn(FETCH, SEARCH), turn(PROPOSE)]
    investigate(Model(turns), tools)

    assert len(prefixes) == 4
    assert len(set(prefixes)) == 1
    prefix = json.loads(prefixes[0])
    assert prefix["system"]
    assert prefix["tools"] == [tool.model_dump() for tool in tools.definitions]
    for earlier, later in zip(histories, histories[1:]):
        assert later[: len(earlier)] == earlier and len(later) == len(earlier) + 1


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
    ],
    ids=["concluded", "call limit", "time limit", "late turn", "no call"],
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
    texts = []

    class Model(ScriptedModel):
        def next_turn(self, prefix, steps):
            texts.append(prefix.system)
            return super().next_turn(prefix, steps)

    investigate(Model([turn(PROPOSE)]), tools, Limits(tool_calls=7, seconds=120))

    assert re.search(r"7 tool calls and 2 minutes", texts[0])
