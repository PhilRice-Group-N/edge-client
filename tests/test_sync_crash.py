"""Process kill and real-socket timeout: resume with no duplicate and no early acknowledgement.

The fake server runs in this process on a loopback socket; the worker runs in a child that is
killed with ``os._exit`` at each stage of one outbox step. The restarted worker must finish the
entry with exactly one server receipt (QA-API-05).
"""

import random
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from edge.storage import open_storage
from edge.storage.check import check
from edge.sync.client import SyncClient
from edge.sync.fake_server import FakeSyncServer
from edge.sync.worker import Backoff, OutboxWorker
from tests.sync_crash_child import KILLED, STAGES
from tests.sync_support import DEFAULT_TOKEN, DEVICE_ID, outbox_row, queue_pair, serve

CHILD = Path(__file__).with_name("sync_crash_child.py")
ROOT = CHILD.parents[1]
SERVER_COMMITTED = {"after_server_commit", "before_ack_commit"}


def later():
    return datetime.now(UTC) + timedelta(hours=1)  # past any backoff the killed step set


@pytest.fixture
def server(tmp_path):
    server = FakeSyncServer(tmp_path / "server.sqlite3", slow_seconds=6)
    yield server
    server.close()


@pytest.mark.parametrize("stage", STAGES)
def test_kill_mid_sync_resumes_without_duplicates_or_early_ack(tmp_path, server, stage):
    data_dir = tmp_path / "data"
    engine, blobs = open_storage(data_dir)
    key = queue_pair(engine, blobs)
    engine.dispose()

    with serve(server) as url:
        child = subprocess.run(
            [sys.executable, str(CHILD), str(data_dir), url, stage],
            cwd=ROOT,
            capture_output=True,
            timeout=60,
        )
        assert child.returncode == KILLED, child.stderr.decode()

        engine, blobs = open_storage(data_dir)  # the service's startup path
        try:
            row = outbox_row(engine, key)
            assert (row.status, row.retry_count) == ("pending", 1)  # never acknowledged early
            assert row.next_attempt_at > row.last_attempt_at  # already backed off
            assert len(server.receipts()) == (1 if stage in SERVER_COMMITTED else 0)

            client = SyncClient(url, device_id=DEVICE_ID, device_token=DEFAULT_TOKEN, timeout=10)
            worker = OutboxWorker(engine, blobs, client, clock=later)
            try:
                assert worker.run_once() is True
            finally:
                client.close()

            row = outbox_row(engine, key)
            assert (row.status, row.retry_count) == ("acknowledged", 2)
            assert server.receipts() == [(key, row.payload_sha256)]  # exactly one
            assert server.quarantined() == []
            assert all(status in (200, 201) for _, _, status in server.requests())
            with Session(engine) as db:
                assert check(db, blobs)[0] == []
        finally:
            engine.dispose()


def test_real_socket_timeout_after_server_commit_resolves_by_replay(tmp_path, server):
    engine, blobs = open_storage(tmp_path / "data")
    try:
        key = queue_pair(engine, blobs)
        server.inject("sync_slow_after_commit")
        with serve(server) as url:
            # 2 s leaves room for normal requests on a loaded machine; the stall is 6 s.
            client = SyncClient(url, device_id=DEVICE_ID, device_token=DEFAULT_TOKEN, timeout=2)
            clock = [datetime.now(UTC)]
            worker = OutboxWorker(
                engine,
                blobs,
                client,
                clock=lambda: clock[0],
                backoff=Backoff(1, 1),
                rng=random.Random(0),
            )
            try:
                worker.run_once()
                row = outbox_row(engine, key)
                assert row.status == "pending"
                assert row.last_error.startswith("timeout")
                assert len(server.receipts()) == 1  # committed on the server, not acked here

                clock[0] += timedelta(seconds=5)
                worker.run_once()
            finally:
                client.close()
        row = outbox_row(engine, key)
        assert row.status == "acknowledged"
        assert server.receipts() == [(key, row.payload_sha256)]
    finally:
        engine.dispose()
