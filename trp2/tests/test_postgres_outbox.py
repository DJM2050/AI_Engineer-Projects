from datetime import timedelta

import pytest

from clientops.identity import AuthenticatedPrincipal
from clientops.postgres_outbox import PostgresOutboxWorker


def principal(scopes=frozenset({"outbox:lease", "outbox:deliver"})):
    return AuthenticatedPrincipal(
        subject="worker-1",
        tenant_id="11111111-1111-4111-8111-111111111111",
        scopes=scopes,
    )


def test_worker_requires_connection_string():
    with pytest.raises(ValueError, match="connection_string"):
        PostgresOutboxWorker("")
    with pytest.raises(ValueError, match="destination_allowlist"):
        PostgresOutboxWorker("postgresql://local", allowed_destinations=frozenset())


def test_lease_batch_rejects_invalid_worker_and_batch_size_before_database_access():
    worker = PostgresOutboxWorker("postgresql://local")
    with pytest.raises(ValueError, match="worker_or_batch_size"):
        worker.lease_batch(principal(), worker_id="", batch_size=10)
    with pytest.raises(ValueError, match="worker_or_batch_size"):
        worker.lease_batch(principal(), worker_id="worker-a", batch_size=101)
    with pytest.raises(ValueError, match="lease_duration"):
        worker.lease_batch(
            principal(), worker_id="worker-a", lease_duration=timedelta(seconds=0),
        )
    with pytest.raises(ValueError, match="max_attempts"):
        worker.lease_batch(principal(), worker_id="worker-a", max_attempts=0)


def test_failure_policy_rejects_invalid_retry_configuration():
    worker = PostgresOutboxWorker("postgresql://local")
    with pytest.raises(ValueError, match="retry_policy"):
        worker.mark_failed(
            principal(), worker_id="worker-a", outbox_id="00000000-0000-4000-8000-000000000000",
            error="timeout", max_attempts=0,
        )
