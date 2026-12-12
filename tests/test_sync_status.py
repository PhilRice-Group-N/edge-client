"""GET /local/sync/status and the sync settings."""

import socket
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from edge import identity
from edge.app import create_app
from edge.settings import Settings
from edge.sync.fake_server import FakeSyncServer
from tests.sync_support import DEFAULT_TOKEN, DEVICE_ID, SAMPLE_ID, queue_pair, serve

SAMPLE = str(SAMPLE_ID)


def enroll(data_dir, token=DEFAULT_TOKEN):
    identity.save(data_dir, identity.Credential.parse(DEVICE_ID, token))


def app_client(tmp_path, *, enrolled=True, **settings):
    settings = {
        "kiosk_dist_dir": tmp_path / "missing",
        "data_dir": tmp_path / "data",
        "training_sample_id": SAMPLE,
    } | settings
    if enrolled:
        enroll(settings["data_dir"])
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
    assert body["device"] == "registered"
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
    return {"sync_url": url} | extra


def submit_one_pair(client) -> None:
    body = {"operatorName": "Op", "name": "Plot 4", "variety": "NSIC Rc 222", "sampleId": SAMPLE}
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


def test_status_maps_to_the_kiosk_sync_status_method(client):
    route = client.get("/local/openapi.json").json()["paths"]["/local/sync/status"]["get"]
    assert route["operationId"] == "sync_status"
    assert route["x-edge-services"] == "sync.status"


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
    assert not Settings(sync_url=url).sync_url.endswith("/")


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
        Settings(sync_url=url)


def test_without_an_enrolled_device_sync_stays_off_and_captures_stay_queued(tmp_path):
    url = f"http://127.0.0.1:{unused_loopback_port()}"
    with app_client(tmp_path, enrolled=False, **sync_settings(url)) as client:
        submit_one_pair(client)
        body = client.get("/local/sync/status").json()
    assert (body["device"], body["sync"], body["counts"]["queued"]) == (
        "unregistered",
        "disabled",
        1,
    )


def test_a_broken_credential_file_keeps_the_service_up_with_sync_off(tmp_path, caplog):
    path = identity.credential_path(tmp_path / "data")
    path.parent.mkdir(parents=True)
    path.write_text('{"device_id": "x", "token": "leaky-secret"}')
    if identity.POSIX:
        path.chmod(0o600)
    with app_client(tmp_path, enrolled=False, sync_url="http://127.0.0.1:1") as client:
        assert client.get("/local/sync/status").json()["device"] == "unregistered"
    assert "not a valid device credential" in caplog.text
    assert "leaky-secret" not in caplog.text


def test_revocation_pauses_sync_without_data_loss_until_re_enrollment(tmp_path, caplog):
    server = FakeSyncServer(tmp_path / "server.sqlite3")
    try:
        with serve(server) as url:
            server.revoke()
            with app_client(tmp_path, **sync_settings(url)) as client:
                submit_one_pair(client)
                body = wait_for(client, lambda b: b["device"] == "unauthorized")
                assert body["counts"]["queued"] == 1  # kept, not failed or deleted
                assert body["lastError"].endswith("device unauthorized")
                client.app.state.sync_worker.wake()
                time.sleep(0.3)
                assert len(server.requests("auth")) == 1  # paused: no retry on a dead credential

            # The server issues a new credential; the operator enrolls it and restarts the service.
            server.revoked = False
            server.token = "BBECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
            enroll(tmp_path / "data", server.token)
            settings = sync_settings(url, sync_backoff_base_seconds=0.01)
            with app_client(tmp_path, enrolled=False, **settings) as client:
                assert client.get("/local/sync/status").json()["device"] == "registered"
                body = wait_for(client, lambda b: b["counts"]["acknowledged"] == 1, seconds=20)
        assert len(server.receipts()) == 1
        assert DEFAULT_TOKEN not in caplog.text and server.token not in caplog.text
    finally:
        server.close()
