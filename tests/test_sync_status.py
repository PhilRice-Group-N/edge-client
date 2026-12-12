"""GET /local/sync/status and the sync settings."""

import socket
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from edge.app import create_app
from edge.settings import Settings
from edge.sync.fake_server import FakeSyncServer
from tests.sync_support import DEFAULT_TOKEN, DEVICE_ID, queue_pair, serve


def app_client(tmp_path, **settings):
    settings = {"kiosk_dist_dir": tmp_path / "missing", "data_dir": tmp_path / "data"} | settings
    return TestClient(create_app(Settings(**settings)), base_url="http://127.0.0.1")


def storage_of(client):
    return client.app.state.engine, client.app.state.blobs


def wait_for(client, predicate, seconds=10):
    deadline = time.monotonic() + seconds
    while not predicate(body := client.get("/local/sync/status").json()):
        assert time.monotonic() < deadline, body
        time.sleep(0.05)
    return body


def unused_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_reports_held_and_queued_work_and_never_inference(tmp_path):
    with app_client(tmp_path) as client:
        engine, blobs = storage_of(client)
        queue_pair(engine, blobs, held=True, rgb=b"r1", nir=b"n1")
        queue_pair(engine, blobs, held=False, rgb=b"r2", nir=b"n2")

        response = client.get("/local/sync/status")

    assert response.status_code == 200
    assert "X-GrainVision-Fixture" not in response.headers  # real state, not a fixture
    body = response.json()
    assert body["sync"] == "disabled"
    assert body["inference"] == "none"
    assert body["counts"] == {
        "held": 1,
        "queued": 1,
        "acknowledged": 0,
        "quarantinedConflict": 0,
        "failed": 0,
    }
    assert body["attention"] == []


def sync_settings(url, **extra):
    return {
        "sync_url": url,
        "sync_device_id": DEVICE_ID,
        "sync_device_token": DEFAULT_TOKEN,
    } | extra


def submit_one_pair(client) -> None:
    body = {"operatorName": "Op", "name": "Plot 4", "variety": "NSIC Rc 222"}
    session_id = client.post("/local/sessions", json=body).json()["id"]
    assert client.post(f"/local/sessions/{session_id}/pairs", json={}).status_code == 201
    assert client.post(f"/local/sessions/{session_id}/submit").json()["queuedPairs"] == 1


def test_while_offline_the_queued_state_is_visible(tmp_path):
    url = f"http://127.0.0.1:{unused_loopback_port()}"  # nothing listens: connection refused
    with app_client(tmp_path, **sync_settings(url, sync_backoff_base_seconds=60)) as client:
        submit_one_pair(client)  # the submit wakes the worker
        body = wait_for(client, lambda b: b["connection"] == "offline")

    assert body["sync"] == "enabled"
    assert body["counts"]["queued"] == 1
    assert body["counts"]["acknowledged"] == 0
    assert body["lastError"].startswith("network")
    assert body["nextAttemptAt"] is not None
    assert body["inference"] == "none"


def test_submit_wakes_the_worker_and_the_pair_syncs_end_to_end(tmp_path):
    server = FakeSyncServer(tmp_path / "server.sqlite3")
    try:
        with serve(server) as url, app_client(tmp_path, **sync_settings(url)) as client:
            assert client.app.state.sync_worker.idle_seconds == 30
            started = time.monotonic()
            submit_one_pair(client)
            body = wait_for(client, lambda b: b["counts"]["acknowledged"] == 1, seconds=20)
            assert time.monotonic() - started < 15  # woken, not found by the 30 s idle poll

            client.post("/local/training/pairs")  # training pairs are queued unheld
            body = wait_for(client, lambda b: b["counts"]["acknowledged"] == 2, seconds=20)
        assert body["counts"]["queued"] == 0
        assert body["connection"] == "online"
        assert len(server.receipts()) == 2
    finally:
        server.close()


def test_status_is_in_the_schema_outside_the_edge_services_mapping(client):
    route = client.get("/local/openapi.json").json()["paths"]["/local/sync/status"]["get"]
    assert route["operationId"] == "local_syncStatus"
    assert "x-edge-services" not in route


SYNC = {"sync_device_id": DEVICE_ID, "sync_device_token": "t"}


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8020",
        "http://localhost:8020/",
        "http://[::1]:8020",
        "https://api.example.org",
    ],
)
def test_accepts_https_or_loopback_http(url):
    assert not Settings(sync_url=url, **SYNC).sync_url.endswith("/")


@pytest.mark.parametrize(
    "url",
    [
        "http://192.168.1.10:8000",  # a token in clear text on the LAN
        "ftp://127.0.0.1",
        "https://user:pw@api.example.org",
        "https://api.example.org/?token=x",
        "not a url",
    ],
)
def test_rejects_unsafe_sync_urls(url):
    with pytest.raises(ValidationError):
        Settings(sync_url=url, **SYNC)


@pytest.mark.parametrize("missing", ["sync_device_id", "sync_device_token"])
def test_sync_requires_a_device_identity(missing):
    values = {k: v for k, v in SYNC.items() if k != missing}
    with pytest.raises(ValidationError):
        Settings(sync_url="http://127.0.0.1:8020", **values)


def test_device_token_never_appears_in_errors_or_repr():
    settings = Settings(sync_url="http://127.0.0.1:8020", **SYNC | {"sync_device_token": "s3cr3t"})
    assert "s3cr3t" not in repr(settings)
    with pytest.raises(ValidationError) as info:
        Settings(sync_url="http://10.0.0.1", **SYNC | {"sync_device_token": "s3cr3t"})
    assert "s3cr3t" not in str(info.value)
