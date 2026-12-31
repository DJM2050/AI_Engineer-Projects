import pytest

from clientops.identity import AuthenticatedPrincipal


def test_principal_normalizes_verified_tenant_uuid():
    principal = AuthenticatedPrincipal(
        subject="user-123",
        tenant_id="AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA",
        scopes=frozenset({"cases:read", "cases:write"}),
    )
    assert principal.tenant_id == "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
    principal.require("cases:write")


def test_principal_rejects_missing_subject():
    with pytest.raises(ValueError, match="authenticated_subject_required"):
        AuthenticatedPrincipal("", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", frozenset())


def test_principal_rejects_non_uuid_tenant():
    with pytest.raises(ValueError, match="valid_verified_tenant_uuid_required"):
        AuthenticatedPrincipal("user-123", "tenant-from-header", frozenset())


def test_principal_rejects_missing_scope():
    principal = AuthenticatedPrincipal(
        "user-123", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", frozenset({"cases:read"})
    )
    with pytest.raises(PermissionError, match="required_scope_missing"):
        principal.require("cases:write")
