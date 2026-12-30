"""Read recorded Trajectory files through the API."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from postmortem.app import create_app
from postmortem.config import Settings

RECORDED = Path(__file__).parent / "fixtures/trajectories"


@pytest.fixture
def folder(tmp_path) -> Path:
    return tmp_path / "trajectories"


@pytest.fixture
def client(tmp_path, folder):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/test.db",
        api_token="test-token",
        dev_bypass=False,
        cors_origins=(),
        trajectory_dir=folder,
    )
    with TestClient(create_app(settings), headers={"Authorization": "Bearer test-token"}) as client:
        yield client


@pytest.fixture
def recorded(folder) -> Path:
    shutil.copytree(RECORDED, folder)
    os.utime(folder / "findings.json", (1_700_000_000, 1_700_000_000))
    os.utime(folder / "deploy-ambiguity.json", (1_800_000_000, 1_800_000_000))
    os.utime(folder / "no-conclusion.json", (1_800_000_060, 1_800_000_060))
    os.utime(folder / "rate-limited.json", (1_800_000_120, 1_800_000_120))
    return folder


def test_the_list_gives_the_status_result_and_totals_newest_first(client, recorded):
    saved = json.loads((recorded / "no-conclusion.json").read_text(encoding="utf-8"))

    body = client.get("/api/investigations").json()

    assert body["unreadable"] == []
    failed, inconclusive, concluded, _ = body["investigations"]
    assert (failed["id"], failed["status"]) == ("rate-limited", "failed")
    assert failed["result"]["code"] == "rate_limited"
    assert "Please try again in 20s." in failed["result"]["reason"]
    assert (failed["step_count"], failed["tool_call_count"]) == (3, 3)
    assert inconclusive == {
        "id": "no-conclusion",
        "saved_at": "2027-01-15T08:01:00Z",
        "status": "inconclusive",
        "result": {"reason": "The model stopped: its last turn has no tool call."},
        "step_count": 2,
        "tool_call_count": 1,
        "duration_s": saved["steps"][-1]["times_s"][-1],
    }
    assert concluded["id"] == "deploy-ambiguity"
    assert concluded["status"] == "concluded"
    assert concluded["result"]["component"] == "db-pool"
    assert (concluded["step_count"], concluded["tool_call_count"]) == (4, 5)
    assert "steps" not in concluded


def test_the_detail_gives_the_recorded_steps_result_and_limits(client, recorded):
    body = client.get("/api/investigations/deploy-ambiguity").json()

    saved = json.loads((recorded / "deploy-ambiguity.json").read_text(encoding="utf-8"))
    assert body["steps"] == saved["steps"]
    assert body["result"] == {**saved["result"], "causal_chain": None}
    assert body["limits"] == saved["limits"]
    assert body["duration_s"] == saved["steps"][-1]["times_s"][-1]
    assert (body["step_count"], body["tool_call_count"]) == (4, 5)


def test_the_detail_gives_the_findings_and_the_causal_chain(client, recorded):
    body = client.get("/api/investigations/findings").json()

    saved = json.loads((recorded / "findings.json").read_text(encoding="utf-8"))
    assert [finding["id"] for finding in body["findings"]] == ["F2", "F1", "F3"]
    assert body["findings"] == saved["findings"]
    assert body["result"]["causal_chain"] == saved["result"]["causal_chain"]
    # A Trajectory from before the Finding tool has none.
    older = client.get("/api/investigations/deploy-ambiguity").json()
    assert older["findings"] == []


def test_the_detail_of_a_failed_investigation_gives_each_attempt(client, recorded):
    body = client.get("/api/investigations/rate-limited").json()

    attempts = [
        [(call["attempt"], call["error_code"]) for call in step["turn"]["model_calls"]]
        for step in body["steps"]
    ]
    limited = "rate_limited"
    assert attempts == [
        [(1, None)],
        [(1, limited), (2, None)],
        [(1, limited), (2, limited), (3, "provider_error"), (4, limited), (5, limited)],
    ]


def test_a_call_that_did_not_run_is_not_counted(client, recorded):
    path = recorded / "deploy-ambiguity.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["steps"][1]["results"].pop()
    path.write_text(json.dumps(saved), encoding="utf-8")

    assert client.get("/api/investigations/deploy-ambiguity").json()["tool_call_count"] == 4


def test_a_missing_folder_is_an_empty_list(client):
    assert client.get("/api/investigations").json() == {"investigations": [], "unreadable": []}


@pytest.mark.parametrize(
    "text",
    [
        "{",
        '{"limits": {}, "steps": [], "result": {"reason": "No Step."}}',
        '{"limits": {}, "steps": [{"turn": {}, "results": [], "times_s": [Infinity]}],'
        ' "result": {"reason": "No end time."}}',
    ],
)
def test_a_file_that_is_not_a_trajectory_does_not_hide_the_others(client, recorded, text):
    (recorded / "broken.json").write_text(text, encoding="utf-8")

    body = client.get("/api/investigations").json()
    detail = client.get("/api/investigations/broken")

    assert len(body["investigations"]) == 4
    assert body["unreadable"] == ["broken.json"]
    assert detail.status_code == 422
    assert "broken.json" in detail.json()["detail"]


@pytest.mark.parametrize("name", ["missing", "..%2Fsecret", "..%5Csecret", "deploy-ambiguity.json"])
def test_an_id_outside_the_list_is_not_found(client, recorded, name):
    shutil.copy(recorded / "no-conclusion.json", recorded.parent / "secret.json")

    assert client.get(f"/api/investigations/{name}").status_code == 404


def test_the_endpoints_need_the_token(client, recorded):
    for path in ("/api/investigations", "/api/investigations/deploy-ambiguity"):
        assert client.get(path, headers={"Authorization": ""}).status_code == 401
