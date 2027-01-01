import pytest

from clientops.identity import AuthenticatedPrincipal
from clientops.outbox_dispatcher import DispatchSummary
from clientops.worker_service import OutboxWorkerService


TENANT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


class FakeDispatcher:
    def __init__(self, summaries):
        self.summaries = list(summaries)
        self.calls = []

    def dispatch_batch(self, worker, principal, **kwargs):
        self.calls.append((worker, principal, kwargs))
        if self.summaries:
            return self.summaries.pop(0)
        return DispatchSummary(0, 0, 0, 0, 0)


class FakeStopSignal:
    def __init__(self, stop_after_waits):
        self.stop_after_waits = stop_after_waits
        self.waits = 0

    def is_set(self):
        return self.waits >= self.stop_after_waits

    def wait(self, timeout=None):
        self.waits += 1
        return self.is_set()


def principal(scopes):
    return AuthenticatedPrincipal("worker-1", TENANT, frozenset(scopes))


class FakePrincipalProvider:
    def __init__(self, value):
        self.value = value

    def current_principal(self):
        return self.value


def test_worker_service_runs_bounded_dispatch_batch():
    expected = DispatchSummary(2, 1, 1, 0, 0)
    dispatcher = FakeDispatcher([expected])
    service = OutboxWorkerService(
        object(), dispatcher, FakePrincipalProvider(principal({"outbox:lease", "outbox:deliver"})),
        worker_id="worker-1", batch_size=2, max_attempts=3,
    )
    assert service.run_once() == expected
    assert dispatcher.calls[0][2] == {
        "worker_id": "worker-1", "batch_size": 2, "max_attempts": 3,
    }


def test_worker_service_requires_both_worker_scopes():
    service = OutboxWorkerService(
        object(), FakeDispatcher([]), FakePrincipalProvider(principal({"outbox:lease"})),
        worker_id="worker-1",
    )
    with pytest.raises(PermissionError, match="required_scope_missing"):
        service.run_once()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"worker_id": ""},
        {"worker_id": "worker-1", "batch_size": 0},
        {"worker_id": "worker-1", "batch_size": 101},
        {"worker_id": "worker-1", "max_attempts": 0},
        {"worker_id": "worker-1", "poll_interval": 0},
    ],
)
def test_worker_service_rejects_invalid_runtime_configuration(kwargs):
    with pytest.raises(ValueError):
        OutboxWorkerService(
            object(), FakeDispatcher([]),
            FakePrincipalProvider(principal({"outbox:lease", "outbox:deliver"})),
            **kwargs,
        )


def test_worker_service_waits_when_idle_and_exits_on_stop_signal():
    dispatcher = FakeDispatcher([
        DispatchSummary(0, 0, 0, 0, 0),
        DispatchSummary(0, 0, 0, 0, 0),
    ])
    service = OutboxWorkerService(
        object(), dispatcher, FakePrincipalProvider(principal({"outbox:lease", "outbox:deliver"})),
        worker_id="worker-1", poll_interval=0.25,
    )
    stop = FakeStopSignal(stop_after_waits=2)
    totals = service.run_forever(stop)
    assert totals.batches == 2
    assert totals.leased == 0
    assert stop.waits == 2
