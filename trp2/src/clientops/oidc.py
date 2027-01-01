"""OIDC JWT verification and server-side tenant membership resolution."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlsplit
from uuid import UUID

from clientops.identity import AuthenticatedPrincipal


class MembershipResolver(Protocol):
    def require_membership(self, subject: str, tenant_id: str) -> None:
        """Raise PermissionError unless subject has active membership in tenant."""


class SigningKeyResolver(Protocol):
    def get_signing_key_from_jwt(self, token: str) -> Any:
        """Return an object exposing the public signing key as .key."""


@dataclass(frozen=True)
class OIDCSettings:
    issuer: str
    audience: str
    jwks_url: str
    algorithms: tuple[str, ...] = ("RS256",)
    leeway_seconds: int = 30
    scope_claim: str = "scope"

    def __post_init__(self) -> None:
        if not all(value.strip() for value in (self.issuer, self.audience, self.jwks_url)):
            raise ValueError("oidc_issuer_audience_and_jwks_url_required")
        issuer_url = urlsplit(self.issuer)
        jwks_url = urlsplit(self.jwks_url)
        if (
            issuer_url.scheme != "https" or not issuer_url.netloc
            or jwks_url.scheme != "https" or not jwks_url.netloc
        ):
            raise ValueError("oidc_issuer_and_jwks_must_use_https")
        object.__setattr__(self, "algorithms", tuple(self.algorithms))
        supported_algorithms = {
            "RS256", "RS384", "RS512", "PS256", "PS384", "PS512",
            "ES256", "ES384", "ES512",
        }
        if not self.algorithms or not set(self.algorithms).issubset(supported_algorithms):
            raise ValueError("oidc_asymmetric_algorithm_allowlist_required")
        if self.leeway_seconds < 0 or self.leeway_seconds > 300:
            raise ValueError("oidc_leeway_out_of_range")
        if not self.scope_claim.strip():
            raise ValueError("oidc_scope_claim_required")


class OIDCAuthenticator:
    """Verify a JWT against configured issuer/audience/JWKS and resolve tenant membership.

    The requested tenant is not trusted as an identity claim: it is accepted only after
    the verified subject is found in the database's active tenant-membership registry.
    """

    def __init__(
        self,
        settings: OIDCSettings,
        membership_resolver: MembershipResolver,
        *,
        signing_key_resolver: SigningKeyResolver | None = None,
    ) -> None:
        self.settings = settings
        self.membership_resolver = membership_resolver
        if signing_key_resolver is None:
            try:
                import jwt
            except ImportError as exc:
                raise RuntimeError("install clientops-intelligence[auth]") from exc
            signing_key_resolver = jwt.PyJWKClient(
                settings.jwks_url, cache_keys=False, lifespan=300,
            )
        self.signing_key_resolver = signing_key_resolver

    @staticmethod
    def _tenant(value: str) -> str:
        try:
            return str(UUID(value))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("valid_tenant_uuid_required") from exc

    def authenticate(self, token: str, *, requested_tenant_id: str) -> AuthenticatedPrincipal:
        if not isinstance(token, str) or not token.strip():
            raise PermissionError("bearer_token_required")
        token = token.strip()
        if len(token) > 16_384:
            raise PermissionError("bearer_token_invalid_length")
        tenant_id = self._tenant(requested_tenant_id)
        try:
            signing_key = self.signing_key_resolver.get_signing_key_from_jwt(token).key
        except Exception as exc:
            raise PermissionError("oidc_signing_key_unavailable") from exc

        try:
            import jwt

            claims = jwt.decode(
                token,
                signing_key,
                algorithms=list(self.settings.algorithms),
                issuer=self.settings.issuer,
                audience=self.settings.audience,
                leeway=self.settings.leeway_seconds,
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
        except ImportError as exc:
            raise RuntimeError("install clientops-intelligence[auth]") from exc
        except jwt.PyJWTError as exc:
            raise PermissionError("invalid_oidc_token") from exc

        audiences = claims.get("aud")
        authorized_party = claims.get("azp")
        if (
            isinstance(audiences, list) and len(audiences) > 1
            and authorized_party != self.settings.audience
        ) or (
            authorized_party is not None and authorized_party != self.settings.audience
        ):
            raise PermissionError("invalid_oidc_authorized_party")

        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject.strip():
            raise PermissionError("invalid_oidc_subject")
        raw_scopes = claims.get(self.settings.scope_claim, "")
        if isinstance(raw_scopes, str):
            scopes = frozenset(scope.strip() for scope in raw_scopes.split())
        elif isinstance(raw_scopes, list) and all(
            isinstance(scope, str) and scope.strip() for scope in raw_scopes
        ):
            scopes = frozenset(scope.strip() for scope in raw_scopes)
        else:
            raise PermissionError("invalid_oidc_scope_claim")

        self.membership_resolver.require_membership(subject, tenant_id)
        return AuthenticatedPrincipal(subject.strip(), tenant_id, scopes)


class PostgresMembershipResolver:
    """Resolve active tenant membership using the subject-scoped RLS policy."""

    def __init__(self, conninfo: str) -> None:
        if not conninfo:
            raise ValueError("postgres_connection_string_required")
        self.conninfo = conninfo

    def require_membership(self, subject: str, tenant_id: str) -> None:
        if not subject or not subject.strip():
            raise PermissionError("authenticated_subject_required")
        tenant = OIDCAuthenticator._tenant(tenant_id)
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError("install clientops-intelligence[postgres]") from exc
        with psycopg.connect(self.conninfo) as conn, conn.transaction():
            conn.execute(
                "SELECT set_config(%s, %s, true)", ("app.subject_id", subject.strip()),
            )
            row = conn.execute(
                """SELECT tenant_id FROM tenant_memberships
                   WHERE tenant_id=%s AND subject_id=%s AND status='active'""",
                (tenant, subject.strip()),
            ).fetchone()
        if row is None:
            raise PermissionError("active_tenant_membership_required")
