from fastapi.testclient import TestClient

from clientops import api
from clientops.store import EventStore


def test_api_case_proposal_and_approval_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "store", EventStore(str(tmp_path / "api.db")))
    client = TestClient(api.app)
    created = client.post(
        "/cases",
        headers={"Idempotency-Key": "api-create-001"},
        json={
            "customer_ref": "SYNTH-API-1",
            "request_type": "onboarding",
            "summary": "Synthetic onboarding request",
        },
    )
    assert created.status_code == 201
    assert created.json()["case"]["status"] == "open"

    proposal = client.post(
        "/cases/SYNTH-API-1/actions",
        headers={"Idempotency-Key": "api-proposal-001"},
        json={
            "action_type": "create_ticket",
            "target_system": "mock_support",
            "parameters": {"priority": "normal"},
        },
    )
    assert proposal.status_code == 202
    assert proposal.json() == {
        "status": "awaiting_approval", "side_effect_executed": False
    }

    approved = client.post(
        "/cases/SYNTH-API-1/approve",
        headers={"Idempotency-Key": "api-approve-001"},
        json={"approval_id": "reviewer-approval-001"},
    )
    assert approved.status_code == 200
    assert approved.json()["side_effect_executed"] is False

    history = client.get("/cases/SYNTH-API-1/events")
    assert history.status_code == 200
    assert history.json()["case"]["status"] == "approved"
    assert len(history.json()["events"]) == 3
