"""Device auth against a local api-server (EDGE-M2-01 #12 joint verification with api-server#17).

Skipped unless a local api-server is running with provisioned credentials, for example:

    python scripts/provision_device.py issue --device-id $ID --actor-user-id $ADMIN --output t1
    python scripts/provision_device.py issue --device-id $ID2 ... --output t2   # then revoke it
    GV_EDGE_IT_API_URL=http://127.0.0.1:8000 GV_EDGE_IT_DEVICE_ID=$ID \\
    GV_EDGE_IT_DEVICE_TOKEN=$(cat t1) GV_EDGE_IT_REVOKED_DEVICE_ID=$ID2 \\
    GV_EDGE_IT_REVOKED_TOKEN=$(cat t2) pytest tests/test_api_server_auth.py
"""

import base64
import logging
import os
import random
import secrets
import uuid

import httpx
import pytest
from sqlalchemy.orm import Session

from edge import identity
from edge.storage.models import ImagePair
from edge.sync.client import SyncClient
from edge.sync.worker import OutboxWorker
from tests.sync_support import outbox_row, queue_pair

URL = os.environ.get("GV_EDGE_IT_API_URL")
pytestmark = pytest.mark.skipif(not URL, reason="needs a local api-server (GV_EDGE_IT_API_URL)")


def env_credential(prefix: str) -> identity.Credential:
    device_id = os.environ.get(f"GV_EDGE_IT_{prefix}DEVICE_ID")
    token = os.environ.get(f"GV_EDGE_IT_{prefix}TOKEN" if prefix else "GV_EDGE_IT_DEVICE_TOKEN")
    if not device_id or not token:
        pytest.skip(f"GV_EDGE_IT_{prefix}DEVICE_ID and its token are not set")
    return identity.Credential.parse(device_id, token)


def list_samples(credential: identity.Credential, *, device_id: str | None = None):
    """GET /v1/edge/samples: device auth and nothing else, so 200 proves the credential works.

    (An asset PUT without ``?role`` is a 422 whether or not auth passed.)
    """
    headers = {
        "X-Device-ID": device_id or credential.device_id,
        "X-Device-Token": credential.token.get_secret_value(),
    }
    return httpx.get(f"{URL}/v1/edge/samples", params={"limit": 1}, headers=headers, timeout=10)


def random_token() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()


def assert_device_unauthorized(response: httpx.Response) -> None:
    assert response.status_code == 401, response.text
    assert "device_unauthorized" in response.text


def test_the_enrolled_credential_authenticates():
    response = list_samples(env_credential(""))
    assert response.status_code == 200, response.text
    assert "items" in response.json()


def test_a_spoofed_token_is_rejected():
    real = env_credential("")
    assert_device_unauthorized(
        list_samples(identity.Credential.parse(real.device_id, random_token()))
    )


def test_a_mismatched_device_id_is_rejected():
    assert_device_unauthorized(list_samples(env_credential(""), device_id=str(uuid.uuid4())))


def test_a_revoked_credential_is_rejected():
    assert_device_unauthorized(list_samples(env_credential("REVOKED_")))


def test_a_revoked_credential_pauses_sync_without_data_loss(storage, caplog):
    revoked = env_credential("REVOKED_")
    engine, blobs = storage
    key = queue_pair(engine, blobs)
    client = SyncClient(
        URL,
        device_id=revoked.device_id,
        device_token=revoked.token.get_secret_value(),
        timeout=10,
    )
    worker = OutboxWorker(engine, blobs, client, rng=random.Random(12))
    caplog.set_level(logging.DEBUG)
    try:
        assert worker.run_once() is True
        assert worker.unauthorized
        assert worker.run_once() is False  # paused: nothing more is sent
    finally:
        client.close()
    row = outbox_row(engine, key)
    assert (row.status, row.retry_count) == ("pending", 1)
    assert blobs.path(queue_digest(engine, key)).exists()
    assert revoked.token.get_secret_value() not in caplog.text


def queue_digest(engine, key: str) -> str:
    with Session(engine) as db:
        return db.get_one(ImagePair, outbox_row(engine, key).image_pair_id).rgb_sha256
