# Local Container Deployment

## Build

```bash
cd trp2
docker build -t clientops-intelligence:0.1.0 .
```

## Run

```bash
docker volume create clientops-data
docker run --rm -p 8000:8000 \
  --name clientops-intelligence \
  --mount source=clientops-data,target=/data \
  clientops-intelligence:0.1.0
```

Check health:

```bash
curl http://127.0.0.1:8000/health
```

## Deployment controls

- The container runs as a non-root user.
- The SQLite database is stored in a mounted volume.
- No credentials or model-provider keys are baked into the image.
- The demo exposes only local case/event operations; it does not call external client systems.
- Put the API behind an authenticated gateway before any shared environment.
- Add TLS, identity/authorization, rate limiting, request-size limits, secret injection, backups, retention and monitoring before production use.
- SQLite is for local demonstration only. Use managed PostgreSQL, migrations, backup/restore tests and connection pooling for multi-instance deployment.

## Rollback

Stop the container and redeploy the previously approved image tag. Preserve the database volume and take a verified backup before schema migrations. This starter has no automated migration or zero-downtime deployment mechanism.
