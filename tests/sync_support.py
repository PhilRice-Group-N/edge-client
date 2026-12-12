"""Shared helpers for the sync tests."""

import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import uvicorn
from sqlalchemy.orm import Session

from edge.storage.models import SyncOutbox
from edge.storage.repository import create_session, record_pair
from edge.sync.fake_server import DEFAULT_DEVICE_ID, DEFAULT_TOKEN, FakeSyncServer

DEVICE_ID = DEFAULT_DEVICE_ID


class FakeClock:
    def __init__(self) -> None:
        # A minute ahead of the wall clock: rows queued with the real time are due at once. A fixed
        # date stopped working the moment real time passed it.
        self.now = datetime.now(UTC) + timedelta(minutes=1)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float = 3600) -> None:
        self.now += timedelta(seconds=seconds)


def queue_pair(engine, blobs, *, held: bool = False, rgb: bytes = b"rgb", nir: bytes = b"nir"):
    """Record one synthetic pair and return its outbox row's idempotency key."""
    with Session(engine) as db:
        session = create_session(db, name="Sync", storage_label="sync")
        pair = record_pair(
            db,
            blobs,
            session_id=session.id,
            rgb=rgb,
            nir=nir,
            capture_source="dataset_replay",
            is_synthetic=True,
            held=held,
            captured_at=datetime.now(UTC),
        )
        return f"capture_pair_upload:{pair.id}"


def outbox_row(engine, key: str) -> SyncOutbox:
    with Session(engine, expire_on_commit=False) as db:
        return db.query(SyncOutbox).filter_by(idempotency_key=key).one()


@contextmanager
def serve(server: FakeSyncServer):
    """Serve the fake server over a real loopback socket; yield its base URL."""
    config = uvicorn.Config(server.asgi(), host="127.0.0.1", port=0, log_level="warning")
    runner = uvicorn.Server(config)
    thread = threading.Thread(target=runner.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not runner.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("fake server did not start")
        time.sleep(0.01)
    port = runner.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        runner.should_exit = True
        thread.join(10)


__all__ = ["DEFAULT_TOKEN", "DEVICE_ID", "FakeClock", "outbox_row", "queue_pair", "serve"]
