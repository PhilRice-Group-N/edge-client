"""The sync client sends the stored bytes and acknowledges only a verified durable receipt."""

import json

import httpx
import pytest

from edge.sync.client import Outcome, SyncClient, media_type
from edge.sync.payload import request_body

DEVICE = "10000000-0000-4000-8000-000000000003"
PAIR = "10000000-0000-4000-8000-000000000004"
KEY = f"capture_pair_upload:{PAIR}"
PAYLOAD = {
    "session_id": "10000000-0000-4000-8000-000000000001",
    "sample_id": "10000000-0000-4000-8000-000000000002",
    "device_id": DEVICE,
    "capture_source": "dataset_replay",
    "session_started_at": "2026-12-12T04:00:00Z",
    "image_pair_id": PAIR,
    "frame_index": 0,
    "captured_at": None,
    "pairing_method": "sequential_capture",
    "camera_telemetry": None,
    "rgb_sha256": "2" * 64,
    "nir_sha256": "3" * 64,
}
BODY, DIGEST = request_body(KEY, PAYLOAD)
RECEIPT = {
    "status": "committed",
    "receipt_id": "10000000-0000-4000-8000-000000000005",
    "device_id": DEVICE,
    "idempotency_key": KEY,
    "payload_sha256": DIGEST,
    "event_type": "capture_pair_upload",
    "image_pair_id": PAIR,
    "run_id": None,
    "durable_commit_verified": True,
    "assets_checksum_verified": True,
}
PNG = b"\x89PNG\r\n\x1a\npixels"


def client_for(handler, device_id: str = DEVICE) -> SyncClient:
    return SyncClient(
        "http://127.0.0.1:9",
        device_id=device_id,
        device_token="token",
        transport=httpx.MockTransport(handler),
    )


def post(handler, device_id: str = DEVICE):
    client = client_for(handler, device_id)
    try:
        return client.post_sync(
            body=BODY, idempotency_key=KEY, payload_sha256=DIGEST, image_pair_id=PAIR
        )
    finally:
        client.close()


def test_request_carries_device_headers_and_the_stored_body_unchanged():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(201, json=RECEIPT)

    assert post(handler).outcome is Outcome.ACK
    (request,) = seen
    assert (request.method, request.url.path) == ("POST", "/v1/edge/sync")
    assert request.headers["X-Device-ID"] == DEVICE
    assert request.headers["X-Device-Token"] == "token"
    assert request.content == BODY.encode()
    assert set(json.loads(request.content)) == {
        "event_type",
        "idempotency_key",
        "payload_sha256",
        "payload",
    }


def test_replay_acknowledgement_is_an_ack():
    result = post(lambda r: httpx.Response(200, json=RECEIPT | {"status": "acknowledged_replay"}))
    assert (result.outcome, result.detail, result.status_code) == (
        Outcome.ACK,
        "acknowledged_replay",
        200,
    )


def test_an_uppercase_enrolled_device_id_still_matches_the_lowercase_echo():
    assert post(lambda r: httpx.Response(201, json=RECEIPT), DEVICE.upper()).outcome is Outcome.ACK


@pytest.mark.parametrize(
    "body",
    [
        RECEIPT | {"durable_commit_verified": False},
        RECEIPT | {"assets_checksum_verified": None},
        {k: v for k, v in RECEIPT.items() if k != "durable_commit_verified"},
        RECEIPT | {"device_id": "10000000-0000-4000-8000-0000000000ff"},
        RECEIPT | {"idempotency_key": "someone-else"},
        RECEIPT | {"payload_sha256": "9" * 64},
        RECEIPT | {"image_pair_id": "10000000-0000-4000-8000-0000000000ff"},
        RECEIPT | {"event_type": "run_upload"},
        RECEIPT | {"status": "acknowledged"},  # the pre-v1 fake server's word, not the server's
        ["not", "an", "object"],
    ],
)
@pytest.mark.parametrize("status", [200, 201])
def test_an_unverified_receipt_is_never_an_ack(body, status):
    result = post(lambda r: httpx.Response(status, json=body))
    assert result.outcome is Outcome.TRANSIENT
    assert result.detail.startswith(f"unverified {status}")


@pytest.mark.parametrize(("status", "word"), [(200, "committed"), (201, "acknowledged_replay")])
def test_the_receipt_status_must_match_the_http_status(status, word):
    result = post(lambda r: httpx.Response(status, json=RECEIPT | {"status": word}))
    assert result.outcome is Outcome.TRANSIENT


@pytest.mark.parametrize(
    "body",
    [
        RECEIPT | {"payload_sha256": DIGEST.upper()},
        RECEIPT | {"idempotency_key": KEY.upper()},
        RECEIPT | {"event_type": "CAPTURE_PAIR_UPLOAD"},
        RECEIPT | {"device_id": None},
        RECEIPT | {"image_pair_id": ["10000000-0000-4000-8000-000000000004"]},
    ],
)
def test_non_uuid_echoes_must_match_exactly_and_be_strings(body):
    assert post(lambda r: httpx.Response(201, json=body)).outcome is Outcome.TRANSIENT


def test_non_json_2xx_is_not_an_ack():
    assert post(lambda r: httpx.Response(201, text="OK")).outcome is Outcome.TRANSIENT


def test_204_is_not_an_ack():
    assert post(lambda r: httpx.Response(204)).outcome is Outcome.TRANSIENT


def test_409_is_a_conflict_with_the_server_body_kept():
    body = {"error": "idempotency_digest_conflict", "details": {"idempotency_key": KEY}}
    result = post(lambda r: httpx.Response(409, json=body))
    assert result.outcome is Outcome.CONFLICT
    assert json.loads(result.body) == body


@pytest.mark.parametrize("status", [400, 403, 413, 415, 422])
def test_errors_retrying_cannot_fix_are_rejected(status):
    result = post(lambda r: httpx.Response(status, json={"error": "invalid"}))
    assert (result.outcome, result.status_code) == (Outcome.REJECTED, status)
    assert result.body


def test_401_is_unauthorized_and_keeps_no_body():
    result = post(lambda r: httpx.Response(401, json={"error": "device_unauthorized"}))
    assert (result.outcome, result.status_code, result.body) == (Outcome.UNAUTHORIZED, 401, None)


@pytest.mark.parametrize("status", [404, 429, 500, 502, 503])
def test_other_statuses_are_transient(status):
    result = post(lambda r: httpx.Response(status))
    assert (result.outcome, result.reached_server) == (Outcome.TRANSIENT, True)


@pytest.mark.parametrize(
    ("error", "prefix"),
    [(httpx.ConnectError, "network"), (httpx.ReadError, "network"), (httpx.ReadTimeout, "timeout")],
)
def test_network_failures_are_transient_and_offline(error, prefix):
    def handler(request):
        raise error("injected", request=request)

    result = post(handler)
    assert (result.outcome, result.reached_server) == (Outcome.TRANSIENT, False)
    assert result.detail.startswith(prefix)


def test_redirects_are_not_followed():
    calls = []

    def handler(request):
        calls.append(request.url)
        return httpx.Response(307, headers={"Location": "https://elsewhere.example/v1/edge/sync"})

    assert post(handler).outcome is Outcome.TRANSIENT
    assert len(calls) == 1


@pytest.mark.parametrize("status", [200, 201])
def test_asset_upload_sends_raw_bytes_with_role_and_sniffed_type(status):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(status, json={"sha256": "a" * 64})

    client = client_for(handler)
    result = client.upload_asset("a" * 64, PNG, "nir")
    client.close()
    assert result.outcome is Outcome.ACK
    assert seen[0].url.path == f"/v1/edge/assets/{'a' * 64}"
    assert seen[0].url.params["role"] == "nir"
    assert seen[0].headers["Content-Type"] == "image/png"
    assert seen[0].content == PNG


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        (PNG, "image/png"),
        (b"\xff\xd8\xff\xe0jpeg", "image/jpeg"),
        (b"II*\x00tiff", "image/tiff"),
        (b"MM\x00*tiff", "image/tiff"),
        (b"  <svg xmlns='x'/>", "image/svg+xml"),
        (b"plain bytes", "application/octet-stream"),
    ],
)
def test_media_type_is_sniffed_from_the_bytes(data, kind):
    assert media_type(data) == kind


@pytest.mark.parametrize("status", [409, 413, 415, 422])
def test_asset_errors_are_rejected(status):
    client = client_for(lambda r: httpx.Response(status, json={"error": "invalid"}))
    result = client.upload_asset("a" * 64, PNG, "rgb")
    client.close()
    assert (result.outcome, result.status_code) == (Outcome.REJECTED, status)
    assert result.body


def test_asset_403_pauses_sync_instead_of_failing_the_entry():
    client = client_for(lambda r: httpx.Response(403, json={"error": "forbidden"}))
    result = client.upload_asset("a" * 64, PNG, "rgb")
    client.close()
    assert (result.outcome, result.status_code, result.body) == (Outcome.UNAUTHORIZED, 403, None)


def test_list_samples_returns_one_page():
    seen = []
    page = {"items": [{"sample_id": PAYLOAD["sample_id"]}], "next_after": None}

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=page)

    client = client_for(handler)
    assert client.list_samples(after="c1", limit=5) == page
    client.close()
    assert seen[0].url.path == "/v1/edge/samples"
    assert dict(seen[0].url.params) == {"limit": "5", "after": "c1"}
    assert seen[0].headers["X-Device-ID"] == DEVICE


def test_only_network_and_timeout_failures_are_transport_failures():
    def drop(request):
        raise httpx.ConnectError("injected", request=request)

    assert post(drop).transport_failed is True
    assert post(lambda r: httpx.Response(503)).transport_failed is False
