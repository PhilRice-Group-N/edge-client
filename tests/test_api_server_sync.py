"""Edge sync end to end against a real local api-server (EDGE-M2-02 #13 acceptance).

Skipped unless a seeded api-server is running; ``scripts/e2e_sync.py`` starts one in Docker,
seeds it and runs this file. The server's rows are read straight from its SQLite database
(``GV_EDGE_IT_API_DB``), inside ``GV_EDGE_IT_DOCKER_CONTAINER`` when that is set.

Acceptance: pairs appear server-side under the right device and sample; an identical replay
returns 200 with no duplicate; a 409 is quarantined on both sides; an interrupted upload is never
acknowledged, and a disconnect then reconnect delivers exactly one receipt; the device can list
the registered samples, and a pair under an unknown sample fails visibly (422
``missing_dependency``).
"""

import json
import os
import random
import subprocess
import sys
from datetime import UTC, datetime
from uuid import UUID, uuid4

import anyio
import anyio.to_thread
import cv2
import httpx
import numpy as np
import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from edge.sessions import TRAINING_SESSION_ID, training_session
from edge.storage.models import CaptureSession, ImagePair, SyncOutbox
from edge.storage.repository import create_session, record_pair
from edge.sync.client import SyncClient
from edge.sync.payload import capture_pair_payload, request_body
from edge.sync.worker import Backoff, OutboxWorker
from tests.sync_support import FakeClock, free_port, outbox_row, serve

URL = os.environ.get("GV_EDGE_IT_API_URL")
DB = os.environ.get("GV_EDGE_IT_API_DB")
CONTAINER = os.environ.get("GV_EDGE_IT_DOCKER_CONTAINER")
pytestmark = pytest.mark.skipif(
    not (URL and DB and os.environ.get("GV_EDGE_IT_SAMPLE_ID")),
    reason="needs a seeded local api-server (scripts/e2e_sync.py)",
)
QUERY = (
    "import json,sqlite3,sys;c=sqlite3.connect(sys.argv[1]);"
    "print(json.dumps([list(r) for r in c.execute(sys.argv[2],json.loads(sys.argv[3]))]))"
)


def env(name: str) -> str:
    return os.environ[f"GV_EDGE_IT_{name}"]


def server_rows(sql: str, *params) -> list[list]:
    """Read the api-server's own database; UUIDs there are 32-character hex strings."""
    args = ["python", "-c", QUERY, DB, sql, json.dumps(params)]
    command = ["docker", "exec", CONTAINER, *args] if CONTAINER else [sys.executable, *args[1:]]
    return json.loads(subprocess.run(command, capture_output=True, check=True, text=True).stdout)


def hex_id(value) -> str:
    return UUID(str(value)).hex


class Recorder(httpx.HTTPTransport):
    """The real transport, keeping each request's method, path and status."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[tuple[str, str, int]] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = super().handle_request(request)
        self.seen.append((request.method, request.url.path, response.status_code))
        return response

    def sync_statuses(self) -> list[int]:
        return [status for _, path, status in self.seen if path == "/v1/edge/sync"]


def png(image: np.ndarray) -> bytes:
    return cv2.imencode(".png", image)[1].tobytes()


def capture(
    engine, blobs, *, training: bool = False, sample: UUID | None = None
) -> tuple[str, ImagePair]:
    """Store one synthetic pair (new pixels, so new assets) queued for sync."""
    rng = np.random.default_rng()
    with Session(engine, expire_on_commit=False) as db:
        if training:
            session_id, sample = training_session(db).id, UUID(env("TRAINING_SAMPLE_ID"))
        else:
            sample = sample or UUID(env("SAMPLE_ID"))
            session_id = create_session(db, name="E2E", storage_label="e2e", sample_id=sample).id
        pair = record_pair(
            db,
            blobs,
            session_id=session_id,
            sample_id=sample,
            rgb=png(rng.integers(0, 256, (16, 16, 3), dtype=np.uint8)),
            nir=png(rng.integers(0, 256, (16, 16), dtype=np.uint8)),
            capture_source="dataset_replay",
            is_synthetic=True,
            held=False,
            captured_at=datetime.now(UTC),
            exposure_us=10_000,
            analogue_gain=1.0,
            position=1,
        )
    return f"capture_pair_upload:{pair.id}", pair


def make_worker(storage, url: str, clock, *, timeout: float = 10.0):
    engine, blobs = storage
    transport = Recorder()
    client = SyncClient(
        url,
        device_id=env("DEVICE_ID"),
        device_token=env("DEVICE_TOKEN"),
        timeout=timeout,
        transport=transport,
    )
    worker = OutboxWorker(engine, blobs, client, clock=clock, rng=random.Random(13))
    worker.backoff = Backoff(1, 1)
    return worker, transport


def release(engine, key: str, **values) -> None:
    """Make the row due again, as after a kill between the server commit and the local ack."""
    with Session(engine) as db:
        db.execute(
            update(SyncOutbox)
            .where(SyncOutbox.idempotency_key == key)
            .values(status="pending", acknowledged_at=None, **values)
        )
        db.commit()


def inbox(key: str) -> list[list]:
    return server_rows(
        "SELECT device_id, payload_sha256, image_pair_id FROM sync_inbox WHERE idempotency_key = ?",
        key,
    )


@pytest.fixture
def clock():
    return FakeClock()


def test_a_pair_lands_under_the_device_and_an_identical_replay_returns_200(storage, clock):
    engine, blobs = storage
    key, pair = capture(engine, blobs)
    worker, transport = make_worker(storage, URL, clock)
    try:
        assert worker.run_once() is True
        row = outbox_row(engine, key)
        assert row.status == "acknowledged", row.last_error
        assert transport.sync_statuses() == [201]
        assert [method for method, _, _ in transport.seen] == ["PUT", "PUT", "POST"]

        device, sample = hex_id(env("DEVICE_ID")), hex_id(env("SAMPLE_ID"))
        assert inbox(key) == [[device, row.payload_sha256, pair.id.hex]]
        assert server_rows(
            "SELECT p.ingested_via, p.ingested_by_device_id, s.sample_id, s.created_by_device_id,"
            " p.rgb_sha256, p.nir_sha256 FROM image_pairs p JOIN capture_sessions s"
            " ON s.id = p.session_id WHERE p.id = ?",
            pair.id.hex,
        ) == [["edge_sync", device, sample, device, pair.rgb_sha256, pair.nir_sha256]]

        release(engine, key, next_attempt_at=clock.now)
        assert worker.run_once() is True
        assert outbox_row(engine, key).status == "acknowledged"
        assert transport.sync_statuses() == [201, 200]  # acknowledged_replay
        assert len(inbox(key)) == 1  # no duplicate receipt
        assert server_rows("SELECT count(*) FROM image_pairs WHERE id = ?", pair.id.hex) == [[1]]
    finally:
        worker.client.close()


def test_a_changed_payload_under_the_same_key_is_quarantined_on_both_sides(storage, clock):
    engine, blobs = storage
    key, pair = capture(engine, blobs)
    worker, transport = make_worker(storage, URL, clock)
    try:
        worker.run_once()
        acknowledged = outbox_row(engine, key)
        assert acknowledged.status == "acknowledged", acknowledged.last_error

        # Same key, different content, e.g. a restored backup that re-recorded the pair.
        with Session(engine) as db:
            stored = db.get_one(ImagePair, pair.id)
            session = db.get_one(CaptureSession, stored.session_id)
            payload = capture_pair_payload(session, stored, env("DEVICE_ID"))
        payload["camera_telemetry"]["illumination"] = "changed"
        body, digest = request_body(key, payload)
        release(engine, key, payload=body, payload_sha256=digest, next_attempt_at=clock.now)

        worker.run_once()
        row = outbox_row(engine, key)
        assert row.status == "quarantined_conflict"
        assert json.loads(row.server_response)["error"] == "idempotency_digest_conflict"
        assert server_rows(
            "SELECT device_id, expected_payload_sha256, received_payload_sha256, resolution"
            " FROM sync_conflicts WHERE idempotency_key = ?",
            key,
        ) == [[hex_id(env("DEVICE_ID")), acknowledged.payload_sha256, digest, "pending"]]
        clock.advance(10**6)
        assert worker.run_once() is False  # halted locally
        assert transport.sync_statuses() == [201, 409]
        assert inbox(key)[0][1] == acknowledged.payload_sha256  # the server kept the original
    finally:
        worker.client.close()


def stalling_proxy(upstream: str, stall: dict):
    """Forward to the api-server; hold the next ``stall['sync']`` sync responses past the client
    timeout, so the server commits but the edge never hears back (a cut connection)."""
    http = httpx.Client(base_url=upstream, timeout=30)

    async def app(scope, receive, send):
        if scope["type"] != "http":
            return
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        headers = [
            (k.decode(), v.decode())
            for k, v in scope["headers"]
            if k.lower() not in (b"host", b"content-length")
        ]

        def forward() -> httpx.Response:
            return http.request(
                scope["method"],
                scope["path"],
                params=scope["query_string"].decode(),
                headers=headers,
                content=body,
            )

        response = await anyio.to_thread.run_sync(forward)
        if scope["path"] == "/v1/edge/sync" and stall["sync"]:
            stall["sync"] -= 1
            await anyio.sleep(stall["seconds"])
        await send(
            {
                "type": "http.response.start",
                "status": response.status_code,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": response.content})

    return app, http


def test_disconnect_and_an_interrupted_upload_never_ack_and_reconnect_delivers_once(storage, clock):
    engine, blobs = storage
    key, pair = capture(engine, blobs)

    # 1. Disconnected: nothing listens, the entry stays queued and the edge reports offline.
    worker, _ = make_worker(storage, f"http://127.0.0.1:{free_port()}", clock)
    try:
        worker.run_once()
    finally:
        worker.client.close()
    row = outbox_row(engine, key)
    assert (row.status, worker.connection) == ("pending", "offline")
    assert row.last_error.startswith("network")
    assert inbox(key) == []

    # 2. The connection is cut after the server commits: the edge must not acknowledge.
    stall = {"sync": 1, "seconds": 6}
    proxy, upstream = stalling_proxy(URL, stall)
    try:
        with serve(proxy) as proxy_url:
            clock.advance()
            worker, transport = make_worker(storage, proxy_url, clock, timeout=2)
            try:
                worker.run_once()
            finally:
                worker.client.close()
    finally:
        upstream.close()
    row = outbox_row(engine, key)
    assert row.status == "pending"  # interrupted: never acknowledged
    assert row.last_error.startswith("timeout")
    assert len(inbox(key)) == 1  # yet the server did commit

    # 3. Reconnected: the same bytes are resent and the server's replay settles it.
    clock.advance()
    worker, transport = make_worker(storage, URL, clock)
    try:
        worker.run_once()
    finally:
        worker.client.close()
    row = outbox_row(engine, key)
    assert row.status == "acknowledged"
    assert transport.sync_statuses() == [200]  # acknowledged_replay
    assert inbox(key) == [[hex_id(env("DEVICE_ID")), row.payload_sha256, pair.id.hex]]
    assert server_rows("SELECT count(*) FROM image_pairs WHERE id = ?", pair.id.hex) == [[1]]


def test_training_pairs_land_in_a_device_owned_session_under_the_training_sample(storage, clock):
    engine, blobs = storage
    key, pair = capture(engine, blobs, training=True)
    worker, _ = make_worker(storage, URL, clock)
    try:
        worker.run_once()
    finally:
        worker.client.close()
    assert outbox_row(engine, key).status == "acknowledged", outbox_row(engine, key).last_error
    (session,) = server_rows(
        "SELECT s.id, s.sample_id, s.created_by_device_id FROM image_pairs p"
        " JOIN capture_sessions s ON s.id = p.session_id WHERE p.id = ?",
        pair.id.hex,
    )
    assert session[0] != TRAINING_SESSION_ID.hex  # never the id every device shares
    assert session[1:] == [hex_id(env("TRAINING_SAMPLE_ID")), hex_id(env("DEVICE_ID"))]


def test_the_device_lists_the_seeded_samples():
    client = SyncClient(URL, device_id=env("DEVICE_ID"), device_token=env("DEVICE_TOKEN"))
    try:
        listed, after = set(), None
        while True:
            page = client.list_samples(after=after)
            listed |= {UUID(item["sample_id"]) for item in page["items"]}
            if not (after := page["next_after"]):
                break
    finally:
        client.close()
    assert {UUID(env("SAMPLE_ID")), UUID(env("TRAINING_SAMPLE_ID"))} <= listed


def test_an_unknown_sample_fails_visibly_with_missing_dependency(storage, clock):
    engine, blobs = storage
    key, pair = capture(engine, blobs, sample=uuid4())  # never registered on the server
    worker, transport = make_worker(storage, URL, clock)
    try:
        worker.run_once()
    finally:
        worker.client.close()
    row = outbox_row(engine, key)
    assert row.status == "failed"
    assert transport.sync_statuses() == [422]
    assert json.loads(row.server_response)["error"] == "missing_dependency"
    assert inbox(key) == []
    assert server_rows("SELECT count(*) FROM image_pairs WHERE id = ?", pair.id.hex) == [[0]]
