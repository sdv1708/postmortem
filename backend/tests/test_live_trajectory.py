"""The recorded live Investigation, checked with no API key and no provider."""

from __future__ import annotations

import tarfile
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from postmortem.app import create_app
from postmortem.config import Settings
from postmortem.investigation import Trajectory
from postmortem.investigation.__main__ import main

LIVE = Path(__file__).parent / "fixtures/live"
NAME = "re3-0102058886"


@pytest.fixture
def logs(tmp_path) -> list[str]:
    with tarfile.open(LIVE / f"{NAME}.tar.xz") as archive:
        archive.extractall(tmp_path, filter="data")
    return [str(path) for path in sorted(tmp_path.glob("*.log"))]


def test_the_live_trajectory_replays_on_its_evidence(logs, capsys, monkeypatch):
    monkeypatch.setenv("POSTMORTEM_LLM_API_KEY", "")

    code = main(["replay", str(LIVE / f"{NAME}.json"), *logs])

    out, err = capsys.readouterr()
    assert (code, err) == (0, "")
    assert "The replay gives the recorded Steps and result." in out
    assert "5 model calls, USD 0.001899075" in out


def test_the_trace_api_returns_the_live_trajectory_with_its_model_calls():
    settings = Settings(
        database_url="sqlite://",
        api_token=None,
        dev_bypass=True,
        cors_origins=(),
        trajectory_dir=LIVE,
    )
    with TestClient(create_app(settings)) as client:
        body = client.get(f"/api/investigations/{NAME}").json()

    assert body["status"] == "concluded"
    calls = [call for step in body["steps"] for call in step["turn"]["model_calls"]]
    assert sum(Decimal(call["cost_usd"]) for call in calls) == Decimal("0.001899075")
    # The file is older than the error fields of a model call, so the API adds them.
    saved = Trajectory.load(LIVE / f"{NAME}.json").model_dump(mode="json")
    assert body["steps"] == saved["steps"]
