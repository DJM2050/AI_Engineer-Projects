from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from clientops.auth_dependencies import create_oidc_principal_dependency
from clientops.identity import AuthenticatedPrincipal

TENANT = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


class FakeAuthenticator:
    def __init__(self):
        self.calls = []

    def authenticate(self, token, *, requested_tenant_id):
        self.calls.append((token, requested_tenant_id))
        if token == "invalid":
            raise PermissionError("invalid_oidc_token")
        if token == "denied":
            raise PermissionError("active_tenant_membership_required")
        if token == "unavailable":
            raise PermissionError("oidc_signing_key_unavailable")
        if token == "bad-tenant":
            raise ValueError("valid_tenant_uuid_required")
        return AuthenticatedPrincipal(
            "user-123", requested_tenant_id, frozenset({"cases:read"}),
        )


def client_for(authenticator):
    app = FastAPI()
    principal_dependency = create_oidc_principal_dependency(authenticator)

    @app.get("/protected")
    async def protected(
        principal: Annotated[AuthenticatedPrincipal, Depends(principal_dependency)],
    ):
        return {"subject": principal.subject, "tenant_id": principal.tenant_id}

    return TestClient(app)


def test_fastapi_dependency_returns_verified_principal_without_exposing_token():
    authenticator = FakeAuthenticator()
    response = client_for(authenticator).get(
        "/protected",
        headers={"Authorization": "Bearer signed-token", "X-Tenant-ID": TENANT},
    )
    assert response.status_code == 200
    assert response.json() == {"subject": "user-123", "tenant_id": TENANT}
    assert authenticator.calls == [("signed-token", TENANT)]


def test_fastapi_dependency_requires_bearer_authorization_and_tenant_context():
    client = client_for(FakeAuthenticator())
    assert client.get("/protected").status_code == 401
    assert client.get(
        "/protected", headers={"Authorization": "Basic credentials", "X-Tenant-ID": TENANT},
    ).status_code == 401
    assert client.get(
        "/protected", headers={"Authorization": "Bearer token"},
    ).status_code == 400


def test_fastapi_dependency_maps_invalid_token_membership_and_provider_errors():
    client = client_for(FakeAuthenticator())
    headers = {"X-Tenant-ID": TENANT}
    assert client.get(
        "/protected", headers={**headers, "Authorization": "Bearer invalid"},
    ).status_code == 401
    assert client.get(
        "/protected", headers={**headers, "Authorization": "Bearer denied"},
    ).status_code == 403
    assert client.get(
        "/protected", headers={**headers, "Authorization": "Bearer unavailable"},
    ).status_code == 503


def test_fastapi_dependency_maps_invalid_tenant_context_to_bad_request():
    response = client_for(FakeAuthenticator()).get(
        "/protected",
        headers={"Authorization": "Bearer bad-tenant", "X-Tenant-ID": TENANT},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_tenant_context"
