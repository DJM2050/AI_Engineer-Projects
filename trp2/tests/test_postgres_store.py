import pytest

from clientops.domain import EventType, new_event
from clientops.postgres_store import PostgresEventStore


def test_postgres_store_requires_connection_string():
    with pytest.raises(ValueError, match="postgres_connection_string_required"):
        PostgresEventStore("")


def test_postgres_append_rejects_invalid_tenant_before_connecting():
    store = PostgresEventStore("postgresql://not-used")
    event = new_event("case-1", EventType.CASE_CREATED, {"customer_ref": "case-1"}, "idem-1")
    with pytest.raises(ValueError, match="badly formed hexadecimal UUID|valid UUID"):
        store.append("not-a-uuid", "actor-1", event)


def test_postgres_append_requires_actor_before_connecting():
    store = PostgresEventStore("postgresql://not-used")
    event = new_event("case-1", EventType.CASE_CREATED, {"customer_ref": "case-1"}, "idem-2")
    with pytest.raises(ValueError, match="authenticated_actor_required"):
        store.append("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", " ", event)
