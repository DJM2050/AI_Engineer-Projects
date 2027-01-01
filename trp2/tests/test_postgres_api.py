from fastapi.testclient import TestClient

from clientops.domain import CaseEvent
from clientops.identity import AuthenticatedPrincipal
from clientops.postgres_api import create_postgres_app

TENANT_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
TENANT_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


class FakeAuthenticator:
    def __init__(self, scopes):
        self.scopes = frozenset(scopes)

    def authenticate(self, token, *, requested_tenant_id):
        if token != "valid-test-token":
            raise PermissionError("invalid_oidc_token")
        return AuthenticatedPrincipal("user-123", requested_tenant_id, self.scopes)


class FakePostgresEventStore:
    def __init__(self):
        self.events = {}
        self.idempotency = {}

    def append(self, tenant_id, actor_id, event: CaseEvent):
        key = (tenant_id, event.idempotency_key)
        existing = self.idempotency.get(key)
        if existing is not None:
            if (
                existing.case_id != event.case_id
                or existing.event_type != event.event_type
                or existing.payload != event.payload
            ):
                raise ValueError("idempotency_key_reused_for_different_command")
            return False
        self.idempotency[key] = event
        self.events.setdefault((tenant_id, event.case_id), []).append(event)
        return True

    def list_events(self, tenant_id, case_id):
        return list(self.events.get((tenant_id, case_id), []))


def client_for(scopes):
    store = FakePostgresEventStore()
    app = create_postgres_app(FakeAuthenticator(scopes), store)
    return TestClient(app), store


def headers(tenant, *, token="valid-test-token"):
    return {
        "Authorization": f"Bearer {token}",
        "X-Tenant-ID": tenant,
        "Idempotency-Key": "case-create-0001",
    }


def payload(summary="Synthetic onboarding request"):
    return {
        "customer_ref": "SYNTH-ACCT-1001",
        "request_type": "onboarding",
        "summary": summary,
    }


def test_postgres_api_requires_verified_identity_and_case_write_scope():
    client, _ = client_for({"cases:read"})
    response = client.post(
        "/cases", headers=headers(TENANT_A), json=payload(),
    )
    assert response.status_code == 403, response.text

    response = client.post(
        "/cases",
        headers=headers(TENANT_A, token="invalid"),
        json=payload(),
    )
    assert response.status_code == 401


def test_postgres_api_creates_and_reads_tenant_scoped_case():
    client, store = client_for({"cases:write", "cases:read"})
    response = client.post(
        "/cases", headers=headers(TENANT_A), json=payload(),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["created"] is True
    assert body["case"]["status"] == "open"
    assert body["case"]["customer_ref"] == "SYNTH-ACCT-1001"
    assert store.events[(TENANT_A, body["case_id"])][0].case_id == body["case_id"]

    read = client.get(
        f"/cases/{body['case_id']}/events",
        headers={"Authorization": "Bearer valid-test-token", "X-Tenant-ID": TENANT_A},
    )
    assert read.status_code == 200
    assert read.json()["case"]["status"] == "open"
    assert len(read.json()["events"]) == 1


def test_postgres_api_idempotency_is_stable_across_retries_and_tenant_scoped():
    client, store = client_for({"cases:write", "cases:read"})
    first = client.post("/cases", headers=headers(TENANT_A), json=payload())
    replayed = client.post("/cases", headers=headers(TENANT_A), json=payload())
    other_tenant = client.post("/cases", headers=headers(TENANT_B), json=payload())

    assert first.status_code == 201, first.text
    assert replayed.status_code == 201, replayed.text
    assert other_tenant.status_code == 201, other_tenant.text
    assert first.json()["case_id"] == replayed.json()["case_id"]
    assert replayed.json()["created"] is False
    assert other_tenant.status_code == 201
    assert other_tenant.json()["case_id"] != first.json()["case_id"]
    assert len(store.events) == 2


def test_postgres_api_rejects_idempotency_key_reuse_with_changed_payload():
    client, _ = client_for({"cases:write"})
    first = client.post("/cases", headers=headers(TENANT_A), json=payload())
    assert first.status_code == 201, first.text
    changed = client.post(
        "/cases", headers=headers(TENANT_A), json=payload("Different request"),
    )
    assert changed.status_code == 409
