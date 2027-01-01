"""FastAPI request dependency for verified OIDC principals."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import Header, HTTPException

from clientops.identity import AuthenticatedPrincipal
from clientops.oidc import OIDCAuthenticator


def create_oidc_principal_dependency(
    authenticator: OIDCAuthenticator,
) -> Callable[..., AuthenticatedPrincipal]:
    """Build a request-scoped dependency without exposing bearer tokens to route code."""

    async def require_principal(
        authorization: str | None = Header(default=None, alias="Authorization"),
        tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    ) -> AuthenticatedPrincipal:
        if authorization is None:
            raise HTTPException(
                status_code=401,
                detail="bearer_token_required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        scheme, separator, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not separator or not token.strip():
            raise HTTPException(
                status_code=401,
                detail="invalid_authorization_header",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if tenant_id is None or not tenant_id.strip():
            raise HTTPException(status_code=400, detail="tenant_context_required")
        try:
            return authenticator.authenticate(
                token.strip(), requested_tenant_id=tenant_id.strip(),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="invalid_tenant_context") from exc
        except PermissionError as exc:
            reason = str(exc)
            if reason == "active_tenant_membership_required":
                raise HTTPException(status_code=403, detail="tenant_membership_required") from exc
            if reason == "oidc_signing_key_unavailable":
                raise HTTPException(status_code=503, detail="identity_provider_unavailable") from exc
            raise HTTPException(
                status_code=401,
                detail="invalid_bearer_token",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

    return require_principal
