# OIDC authentication and tenant membership

## Implemented authentication boundary

`src/clientops/oidc.py` provides two components:

- `OIDCAuthenticator` verifies a signed JWT using the configured JWKS endpoint, asymmetric
  algorithm allowlist, exact issuer and audience, required expiry/issued-at/subject claims and
  bounded clock leeway. It extracts scopes only after cryptographic validation.
- `PostgresMembershipResolver` sets transaction-local `app.subject_id` and queries the active
  tenant-membership registry under its subject-scoped RLS policy. The requested tenant identifier
  is not trusted by itself.

The result is an `AuthenticatedPrincipal` that existing policy, repository and worker boundaries
can consume. A tenant claim in the token is not used as a substitute for the server-side membership
check.

## Configuration

Construct `OIDCSettings` from deployment configuration; do not hardcode issuer, audience or JWKS
values in source. The issuer and JWKS endpoints must use HTTPS. The default algorithm is RS256.
The allowlist supports selected RSA, RSA-PSS and ECDSA signing algorithms only; symmetric and
`none` algorithms are rejected.

Install the optional dependency with:

```bash
python -m pip install -e ".[auth,postgres]"
```

Example construction:

```python
settings = OIDCSettings(
    issuer=os.environ["OIDC_ISSUER"],
    audience=os.environ["OIDC_AUDIENCE"],
    jwks_url=os.environ["OIDC_JWKS_URL"],
)
authenticator = OIDCAuthenticator(
    settings,
    PostgresMembershipResolver(os.environ["CLIENTOPS_DATABASE_URL"]),
)
principal = authenticator.authenticate(
    bearer_token,
    requested_tenant_id=tenant_id_from_route_or_header,
)
```

The tenant ID from a route or header is only a requested tenant context. It is accepted only when
the verified JWT subject has an active row in `tenant_memberships`. The membership table's RLS
policy uses the transaction-local verified subject set by the resolver.

## Token validation

The verifier requires `exp`, `iat`, `sub`, `iss` and `aud`; checks signature, issuer, audience,
expiry and not-before when present; enforces the authorized-party claim when a token has multiple
audiences; rejects oversized tokens; and limits clock leeway to at most five minutes. The scope claim defaults to `scope` (space-delimited string) and can be configured
for providers that use a list-valued claim such as `scp`.

JWKS key retrieval uses PyJWT's `PyJWKClient` with a 300-second JWKS-set cache and without a
per-key LRU cache, so rotated key sets are re-read after the cache window. Configure the
provider's key-rotation overlap and emergency-revocation procedures as part of deployment; do not
pin a single public key in application source.

## Tests and remaining integration work

Unit tests use generated RSA keys to verify valid tokens, invalid signatures, issuer/audience/expiry
rejection, tenant mismatch, scope extraction and insecure algorithm rejection. PostgreSQL 16 CI
tests exercise active subject membership and cross-tenant denial using the non-owner runtime role.

A FastAPI request dependency is also implemented in `src/clientops/auth_dependencies.py`. It
extracts Bearer credentials and `X-Tenant-ID`, returns only the verified principal to route code,
and maps invalid credentials to 401, missing membership to 403, provider/JWKS outages to 503 and
invalid tenant context to 400. The separate `src/clientops/postgres_api.py` factory applies the dependency to tenant-scoped case
creation and event-read routes backed by `PostgresEventStore`, plus policy-gated action proposals,
separated approval and outbox handoff when the durable approval store and action runtime are
provided. PostgreSQL 16 CI exercises the OIDC-protected case and approval lifecycle end to end.
The existing local SQLite demo routes remain an unauthenticated development reference. Production
still requires provider-specific configuration, deployment wiring, vendor connectors, worker
operations, monitoring and independent security review.
Before production, add provider-specific claim mapping, key-rotation/availability tests, rate
limits, security logging without token contents, and an independent authentication review.
