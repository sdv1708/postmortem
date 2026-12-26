from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from postmortem.benchmark import Provenance, Scenario, ScenarioSet, Tier

FIELDS = {
    "id": "re3-0123456789",
    "tier": Tier.REAL_TELEMETRY,
    "components": ("cartservice", "frontend"),
    "root_cause_component": "cartservice",
    "fault_category": "code_defect",
    "onset_time": datetime(2024, 1, 15, 21, 24, tzinfo=timezone.utc),
    "onset_tolerance_s": 60,
    "provenance": Provenance(
        dataset="RCAEval RE3",
        url="https://zenodo.org/records/14590730",
        license="CC BY 4.0",
        archive="RE3-OB.zip",
        case="RE3-OB/cartservice_f1/1",
        fault_type="f1",
    ),
}


def test_a_scenario_file_loads_as_the_scenario_that_was_saved(tmp_path):
    scenario = Scenario(**FIELDS, gold_lines=({"source": "cartservice.log", "line": 7},))

    scenario.save(tmp_path / "truth" / "scenario.json")

    assert Scenario.load(tmp_path / "truth" / "scenario.json") == scenario
    assert b"\r" not in (tmp_path / "truth" / "scenario.json").read_bytes()


def test_gold_lines_are_optional():
    assert Scenario(**FIELDS).gold_lines is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("root_cause_component", "paymentservice"),
        ("fault_category", "f1"),
        ("onset_time", datetime(2024, 1, 15, 21, 24)),
        ("onset_tolerance_s", 0),
        ("components", ()),
    ],
)
def test_a_scenario_that_no_answer_can_match_is_rejected(field, value):
    with pytest.raises(ValidationError):
        Scenario(**{**FIELDS, field: value})


def test_a_scenario_set_names_each_scenario_one_time(tmp_path):
    path = tmp_path / "set.json"
    path.write_text('{"name": "dev", "description": "d", "scenario_ids": ["a", "a"]}')

    with pytest.raises(ValidationError, match="more than one time"):
        ScenarioSet.load(path)
