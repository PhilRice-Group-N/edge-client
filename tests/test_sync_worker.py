"""Outbox worker against the fake server: QA-API-05 faults, replay and conflict."""

import hashlib
import json
import random
import time
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from edge.storage.models import ImagePair, SyncOutbox
from edge.sync.client import SyncClient
from edge.sync.fake_server import FakeSyncServer
from edge.sync.status import queue_status
from edge.sync.worker import Backoff, OutboxWorker
from tests.sync_support import DEFAULT_TOKEN, DEVICE_ID, PNG, FakeClock, outbox_row, queue_pair


@pytest.fixture
def server():
    server = FakeSyncServer()
    yield server
    server.close()


@pytest.fixture
def clock():
    return FakeClock()


def make_worker(storage, transport, clock):
    engine, blobs = storage
    client = SyncClient(
        "http://fake.invalid",
        device_id=DEVICE_ID,
        device_token=DEFAULT_TOKEN,
        transport=transport,
    )
    return OutboxWorker(engine, blobs, client, clock=clock, rng=random.Random(8))


@pytest.fixture
def worker(storage, server, clock):
    worker = make_worker(storage, server.transport(), clock)
    yield worker
    worker.client.close()


def sync_requests(server):
    return [status for _, _, status in server.requests("sync")]


def test_uploads_assets_then_acknowledges_on_a_durable_201(storage, server, worker):
    engine, blobs = storage
    key = queue_pair(engine, blobs)

    assert worker.run_once() is True

    row = outbox_row(engine, key)
    assert (row.status, row.retry_count, row.last_error) == ("acknowledged", 1, None)
    assert row.acknowledged_at is not None
    assert server.receipts() == [(key, row.payload_sha256)]
    assert server.assets() == {hashlib.sha256(PNG + data).hexdigest() for data in (b"rgb", b"nir")}
    kinds = [kind for kind, _, _ in server.requests()]
    assert kinds == ["asset", "asset", "sync"]  # assets before the event
    assert worker.connection == "online"
    assert worker.run_once() is False


def test_held_rows_are_never_sent(storage, server, worker):
    engine, blobs = storage
    queue_pair(engine, blobs, held=True)
    assert worker.run_once() is False
    assert server.requests() == []


def test_attempt_is_committed_before_any_network_io(storage, server, clock):
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    seen = []
    inner = server.transport()

    def spy(request):
        row = outbox_row(engine, key)  # a separate connection: only committed state is visible
        seen.append((row.retry_count, row.last_attempt_at, row.next_attempt_at))
        return inner.handle_request(request)

    worker = make_worker(storage, httpx.MockTransport(spy), clock)
    worker.run_once()
    worker.client.close()
    retry_count, last_attempt_at, next_attempt_at = seen[0]
    assert (retry_count, last_attempt_at) == (1, clock.now)
    assert next_attempt_at > clock.now


def test_offline_keeps_the_entry_queued_and_visible_then_resumes(storage, server, worker, clock):
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    server.offline = True

    worker.run_once()

    row = outbox_row(engine, key)
    assert (row.status, row.retry_count) == ("pending", 1)
    assert row.last_error.startswith("network")
    assert worker.connection == "offline"
    with Session(engine) as db:
        assert queue_status(db)["counts"]["queued"] == 1
    assert worker.run_once() is False  # backed off: not due yet

    server.offline = False
    clock.advance()
    worker.run_once()
    assert outbox_row(engine, key).status == "acknowledged"
    assert worker.connection == "online"
    assert len(server.receipts()) == 1


def test_timeout_after_server_commit_is_not_acknowledged_until_the_replay(
    storage, server, worker, clock
):
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    server.inject("sync_timeout_after_commit")

    worker.run_once()

    row = outbox_row(engine, key)
    assert row.status == "pending"  # the server committed, but no verified ack arrived
    assert row.last_error.startswith("timeout")
    assert server.receipts() == [(key, row.payload_sha256)]

    clock.advance()
    worker.run_once()

    row = outbox_row(engine, key)
    assert row.status == "acknowledged"
    assert server.receipts() == [(key, row.payload_sha256)]  # no duplicate
    assert sync_requests(server) == [201, 200]  # committed, then acknowledged_replay


def test_replay_resends_byte_identical_requests(storage, server, clock):
    engine, blobs = storage
    queue_pair(engine, blobs)
    bodies = []
    inner = server.transport()

    def spy(request):
        if request.url.path == "/v1/edge/sync":
            bodies.append(request.read())
        return inner.handle_request(request)

    server.inject("sync_timeout_after_commit")
    worker = make_worker(storage, httpx.MockTransport(spy), clock)
    worker.run_once()
    clock.advance()
    worker.run_once()
    worker.client.close()
    assert len(bodies) == 2 and bodies[0] == bodies[1]


@pytest.mark.parametrize(
    ("fault", "receipts_after_first"),
    [
        ("sync_drop_before_commit", 0),
        ("asset_drop", 0),
        ("sync_server_error", 0),
        ("sync_unverified_ack", 1),
    ],
)
def test_interrupted_attempts_retry_to_exactly_one_receipt(
    storage, server, worker, clock, fault, receipts_after_first
):
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    server.inject(fault)

    worker.run_once()
    assert outbox_row(engine, key).status == "pending"
    assert len(server.receipts()) == receipts_after_first

    clock.advance()
    worker.run_once()
    row = outbox_row(engine, key)
    assert (row.status, row.retry_count) == ("acknowledged", 2)
    assert len(server.receipts()) == 1


def test_asset_drop_never_reaches_the_sync_endpoint(storage, server, worker):
    engine, blobs = storage
    queue_pair(engine, blobs)
    server.inject("asset_drop")
    worker.run_once()
    assert server.requests("sync") == []


def test_digest_conflict_quarantines_and_halts(storage, server, worker, clock):
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    server.seed_receipt(key, "9" * 64)  # the key was already used with another digest

    worker.run_once()

    row = outbox_row(engine, key)
    assert row.status == "quarantined_conflict"
    assert (
        json.loads(row.server_response)["details"]["disposition"]
        == "quarantined_for_operator_review"
    )
    assert server.quarantined() == [(key, "9" * 64, row.payload_sha256)]

    clock.advance(10**6)
    assert worker.run_once() is False  # retries halt
    assert sync_requests(server) == [409]
    with Session(engine) as db:
        status = queue_status(db)
    assert status["counts"]["quarantined_conflict"] == 1
    assert status["attention"][0]["idempotency_key"] == key


def test_validation_error_becomes_a_visible_failed_state(storage, server, worker, clock):
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    row = outbox_row(engine, key)
    digest = "7" * 64
    document = {"event_type": "run_upload", "idempotency_key": key, "payload_sha256": digest}
    payload = json.dumps(document | {"payload": {}})  # an event type the server does not take
    with Session(engine) as db:
        db.execute(
            update(SyncOutbox)
            .where(SyncOutbox.id == row.id)
            .values(payload=payload, payload_sha256=digest)
        )
        db.commit()

    worker.run_once()

    row = outbox_row(engine, key)
    assert row.status == "failed"
    assert json.loads(row.server_response)["error"] == "unsupported_event_type"
    clock.advance(10**6)
    assert worker.run_once() is False
    with Session(engine) as db:
        assert queue_status(db)["counts"]["failed"] == 1


def test_a_missing_local_blob_fails_visibly_without_uploading(storage, server, worker):
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    path = blobs.path(hashlib.sha256(PNG + b"nir").hexdigest())
    path.chmod(0o600)
    path.unlink()

    worker.run_once()

    row = outbox_row(engine, key)
    assert row.status == "failed"
    assert row.last_error.endswith("is missing")
    assert server.requests("sync") == []


def test_a_pair_without_a_sample_fails_at_sync_and_keeps_its_data(storage, server, worker):
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    with Session(engine) as db:  # captured offline before any sample was chosen
        db.execute(update(ImagePair).values(sample_id=None))
        db.commit()

    worker.run_once()

    row = outbox_row(engine, key)
    assert (row.status, row.payload) == ("failed", None)
    assert row.last_error == "cannot build payload: the pair has no sample"
    assert server.requests() == []
    assert blobs.path(hashlib.sha256(PNG + b"rgb").hexdigest()).exists()


def test_due_entries_go_oldest_first(storage, server, worker, clock):
    engine, blobs = storage
    first = queue_pair(engine, blobs, rgb=b"r1", nir=b"n1")
    second = queue_pair(engine, blobs, rgb=b"r2", nir=b"n2")
    worker.run_once()
    assert outbox_row(engine, first).status == "acknowledged"
    assert outbox_row(engine, second).status == "pending"


def test_backoff_grows_exponentially_with_bounded_jitter():
    backoff = Backoff(base_seconds=2, cap_seconds=60)
    rng = random.Random(1)
    for attempt in range(1, 12):
        ceiling = min(60, 2 * 2 ** (attempt - 1))
        for _ in range(50):
            assert ceiling / 2 <= backoff.delay(attempt, rng) <= ceiling
    delays = {round(backoff.delay(3, rng), 6) for _ in range(20)}
    assert len(delays) > 1  # jittered


def test_successive_failures_push_the_next_attempt_further_out(storage, server, worker, clock):
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    server.offline = True
    gaps = []
    for _ in range(6):
        clock.advance(10**4)
        worker.run_once()
        row = outbox_row(engine, key)
        gaps.append((row.next_attempt_at - clock.now).total_seconds())
    assert outbox_row(engine, key).retry_count == 6
    assert gaps == sorted(gaps)
    assert server.receipts() == []


def test_background_thread_syncs_after_a_wake_and_stops_cleanly(storage, server, clock):
    engine, blobs = storage
    worker = make_worker(storage, server.transport(), lambda: datetime.now(UTC))
    worker.start()
    try:
        key = queue_pair(engine, blobs)
        worker.wake()
        deadline = time.monotonic() + 10
        while outbox_row(engine, key).status != "acknowledged":
            assert time.monotonic() < deadline, "worker did not acknowledge"
            time.sleep(0.02)
    finally:
        worker.stop()
        worker.client.close()
    assert len(server.receipts()) == 1


def test_backoff_does_not_overflow_after_very_many_attempts():
    backoff = Backoff(base_seconds=2.0, cap_seconds=300.0)  # floats, as settings supply
    rng = random.Random(0)
    for attempt in (1024, 1025, 10**6):
        assert 150 <= backoff.delay(attempt, rng) <= 300


def test_an_entry_far_past_a_thousand_attempts_still_advances(storage, server, worker, clock):
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    with Session(engine) as db:
        db.execute(update(SyncOutbox).values(retry_count=1100))
        db.commit()
    worker.run_once()
    row = outbox_row(engine, key)
    assert (row.status, row.retry_count) == ("acknowledged", 1101)


def test_a_briefly_unreadable_blob_is_retried_not_failed(storage, server, worker, clock):
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    real = type(blobs.path("a" * 64)).read_bytes
    calls = []

    def locked_once(path):
        calls.append(path)
        if len(calls) == 1:
            raise PermissionError("locked by a scanner")
        return real(path)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(type(blobs.path("a" * 64)), "read_bytes", locked_once)
        worker.run_once()
        row = outbox_row(engine, key)
        assert row.status == "pending"
        assert "unreadable" in row.last_error
        assert server.requests() == []

        clock.advance()
        worker.run_once()
    assert outbox_row(engine, key).status == "acknowledged"


def test_an_idle_database_error_does_not_kill_the_thread(storage, server):
    engine, blobs = storage
    worker = make_worker(storage, server.transport(), lambda: datetime.now(UTC))
    worker.backoff = Backoff(0.01, 0.01)
    real_idle_wait = worker._idle_wait
    failures = []

    def flaky_idle_wait():
        if not failures:
            failures.append(1)
            raise OperationalError("SELECT", {}, Exception("database is locked"))
        return real_idle_wait()

    worker._idle_wait = flaky_idle_wait
    worker.start()
    try:
        deadline = time.monotonic() + 10
        while not failures:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        key = queue_pair(engine, blobs)
        worker.wake()
        while outbox_row(engine, key).status != "acknowledged":
            assert time.monotonic() < deadline, "the worker thread died"
            time.sleep(0.02)
    finally:
        worker.stop()
        worker.client.close()


def test_a_slow_timeout_backs_off_from_when_the_attempt_ended(storage, server, clock):
    engine, blobs = storage
    key = queue_pair(engine, blobs)

    def slow_then_timeout(request):
        clock.advance(30)  # a 30 s read timeout outlasts the 1-2 s first backoff
        raise httpx.ReadTimeout("injected", request=request)

    worker = make_worker(storage, httpx.MockTransport(slow_then_timeout), clock)
    try:
        worker.run_once()
        row = outbox_row(engine, key)
        assert row.status == "pending"
        assert row.next_attempt_at > clock.now  # backed off from completion, with jitter
        assert worker.run_once() is False  # no immediate retry
    finally:
        worker.client.close()


def test_a_local_read_error_does_not_mark_the_server_offline(storage, server, worker):
    engine, blobs = storage
    queue_pair(engine, blobs)
    worker.run_once()
    assert worker.connection == "online"
    key = queue_pair(engine, blobs, rgb=b"r9", nir=b"n9")
    blobs.path(hashlib.sha256(PNG + b"n9").hexdigest()).chmod(0o600)
    blobs.path(hashlib.sha256(PNG + b"n9").hexdigest()).unlink()
    worker.run_once()
    assert outbox_row(engine, key).status == "failed"
    assert worker.connection == "online"


def test_a_revoked_credential_pauses_the_thread_without_polling(storage, server):
    # Regression: the paused row stays due, so idle polling for it spun at 100% CPU.
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    server.revoke()
    worker = make_worker(storage, server.transport(), lambda: datetime.now(UTC))
    worker.backoff = Backoff(0.01, 0.01)  # the paused row is past due almost at once
    real_idle_wait = worker._idle_wait
    idle_polls = []
    worker._idle_wait = lambda: idle_polls.append(1) or real_idle_wait()
    worker.start()
    try:
        deadline = time.monotonic() + 10
        while not worker.unauthorized:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        time.sleep(0.3)  # many backoff periods
        worker.wake()
        time.sleep(0.1)
        assert idle_polls == []
        assert len(server.requests("auth")) == 1
        assert outbox_row(engine, key).status == "pending"
    finally:
        worker.stop()
        worker.client.close()
    assert worker._thread is None  # stop() still ends the paused thread
