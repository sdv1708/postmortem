from __future__ import annotations

from datetime import datetime, timezone

from postmortem.benchmark import Provenance, Scenario, Tier


def make_scenario(
    scenario_id,
    components,
    root_cause="cartservice",
    fault_type="f1",
    tier=Tier.REAL_TELEMETRY,
    **fields,
) -> Scenario:
    return Scenario(
        **fields,
        tier=tier,
        id=scenario_id,
        components=components,
        root_cause_component=root_cause,
        fault_category="code_defect",
        onset_time=datetime(2024, 1, 15, 21, 24, tzinfo=timezone.utc),
        onset_tolerance_s=60,
        provenance=Provenance(
            dataset="RCAEval RE3",
            url="https://zenodo.org/records/14590730",
            license="CC BY 4.0",
            archive="RE3-OB.zip",
            case=f"RE3-OB/{root_cause}_{fault_type}/1",
            fault_type=fault_type,
        ),
    )
