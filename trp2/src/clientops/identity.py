"""Trusted identity context contract for API and persistence boundaries."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Identity established by a trusted authentication layer.

    Construct this only after token signature, issuer, audience, expiry and
    tenant membership have been verified. This class does not authenticate tokens.
    """

    subject: str
    tenant_id: str
    scopes: frozenset[str]

    def __post_init__(self) -> None:
        if not self.subject or not self.subject.strip():
            raise ValueError("authenticated_subject_required")
        try:
            normalized = str(UUID(self.tenant_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("valid_verified_tenant_uuid_required") from exc
        object.__setattr__(self, "tenant_id", normalized)
        if not isinstance(self.scopes, frozenset):
            object.__setattr__(self, "scopes", frozenset(self.scopes))

    def require(self, scope: str) -> None:
        if scope not in self.scopes:
            raise PermissionError("required_scope_missing")


class PrincipalProvider:
    """Port implemented by a real OIDC/JWT middleware integration.

    Implementations must verify cryptographic token validity and resolve tenant
    membership server-side. Never trust a tenant id supplied only by the caller.
    """

    def current_principal(self) -> AuthenticatedPrincipal:
        raise NotImplementedError
