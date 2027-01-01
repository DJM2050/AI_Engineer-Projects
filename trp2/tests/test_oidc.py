from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from clientops.oidc import OIDCAuthenticator, OIDCSettings

TENANT = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
ISSUER = "https://identity.example.test/"
AUDIENCE = "clientops-api"


class FakeSigningKey:
    def __init__(self, key):
        self.key = key


class FakeKeyResolver:
    def __init__(self, key):
        self.key = key

    def get_signing_key_from_jwt(self, token):
        return FakeSigningKey(self.key)


class FakeMembershipResolver:
    def __init__(self, allowed_subject="user-123", allowed_tenant=TENANT):
        self.allowed_subject = allowed_subject
        self.allowed_tenant = allowed_tenant
        self.calls = []

    def require_membership(self, subject, tenant_id):
        self.calls.append((subject, tenant_id))
        if (subject, tenant_id) != (self.allowed_subject, self.allowed_tenant):
            raise PermissionError("active_tenant_membership_required")


@pytest.fixture
def signing_keys():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key()


@pytest.fixture
def authenticator(signing_keys):
    private_key, public_key = signing_keys
    membership = FakeMembershipResolver()
    settings = OIDCSettings(ISSUER, AUDIENCE, "https://identity.example.test/.well-known/jwks.json")
    return (
        OIDCAuthenticator(
            settings, membership, signing_key_resolver=FakeKeyResolver(public_key),
        ),
        private_key,
        membership,
    )


def issue_token(private_key, **overrides):
    now = datetime.now(UTC)
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "user-123",
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "scope": "cases:read cases:project",
    }
    claims.update(overrides)
    return jwt.encode(claims, private_key, algorithm="RS256")


def test_oidc_authenticator_verifies_token_and_resolves_active_tenant_membership(authenticator):
    provider, private_key, membership = authenticator
    principal = provider.authenticate(
        issue_token(private_key), requested_tenant_id=TENANT.upper(),
    )
    assert principal.subject == "user-123"
    assert principal.tenant_id == TENANT
    assert principal.scopes == frozenset({"cases:read", "cases:project"})
    assert membership.calls == [("user-123", TENANT)]


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "https://attacker.example.test/"},
        {"aud": "another-service"},
        {"exp": datetime.now(UTC) - timedelta(minutes=1)},
    ],
)
def test_oidc_authenticator_rejects_invalid_issuer_audience_or_expiry(authenticator, claims):
    provider, private_key, membership = authenticator
    with pytest.raises(PermissionError, match="invalid_oidc_token"):
        provider.authenticate(issue_token(private_key, **claims), requested_tenant_id=TENANT)
    assert membership.calls == []


def test_oidc_authenticator_rejects_invalid_signature(authenticator, signing_keys):
    provider, _, membership = authenticator
    other_private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = issue_token(other_private_key)
    with pytest.raises(PermissionError, match="invalid_oidc_token"):
        provider.authenticate(token, requested_tenant_id=TENANT)
    assert membership.calls == []


def test_oidc_authenticator_rejects_membership_outside_requested_tenant(authenticator):
    provider, private_key, membership = authenticator
    token = issue_token(private_key)
    with pytest.raises(PermissionError, match="active_tenant_membership_required"):
        provider.authenticate(
            token, requested_tenant_id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        )
    assert membership.calls == [
        ("user-123", "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"),
    ]


def test_oidc_authenticator_rejects_blank_token_and_invalid_tenant(authenticator):
    provider, _, membership = authenticator
    with pytest.raises(PermissionError, match="bearer_token_required"):
        provider.authenticate(" ", requested_tenant_id=TENANT)
    with pytest.raises(ValueError, match="valid_tenant_uuid_required"):
        provider.authenticate("token", requested_tenant_id="tenant-from-header")
    assert membership.calls == []


def test_oidc_settings_reject_symmetric_algorithms_and_excessive_leeway():
    with pytest.raises(ValueError, match="oidc_asymmetric_algorithm_allowlist_required"):
        OIDCSettings(ISSUER, AUDIENCE, "https://identity.example.test/jwks", algorithms=("HS256",))
    with pytest.raises(ValueError, match="oidc_leeway_out_of_range"):
        OIDCSettings(ISSUER, AUDIENCE, "https://identity.example.test/jwks", leeway_seconds=301)


def test_oidc_authenticator_requires_authorized_party_for_multiple_audiences(authenticator):
    provider, private_key, membership = authenticator
    token = issue_token(private_key, aud=[AUDIENCE, "another-service"])
    with pytest.raises(PermissionError, match="invalid_oidc_authorized_party"):
        provider.authenticate(token, requested_tenant_id=TENANT)
    assert membership.calls == []


def test_oidc_authenticator_accepts_multiple_audiences_with_matching_authorized_party(authenticator):
    provider, private_key, membership = authenticator
    token = issue_token(
        private_key, aud=[AUDIENCE, "another-service"], azp=AUDIENCE,
    )
    principal = provider.authenticate(token, requested_tenant_id=TENANT)
    assert principal.subject == "user-123"
    assert membership.calls == [("user-123", TENANT)]
