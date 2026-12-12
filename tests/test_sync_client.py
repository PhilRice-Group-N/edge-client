"""The sync client sends stable bytes and acknowledges only a verified durable 200."""

import hashlib
import json

import httpx
import pytest

from edge.sync.client import Outcome, SyncClient, canonical_payload, sync_body

KEY = "capture_pair_upload:abc"
PAYLOAD = json.dumps(
    {
        "assets": [
            {"kind": "rgb_original", "sha256": "2" * 64},
            {"kind": "nir_original", "sha256": "3" * 64},
        ],
        "event_type": "capture_pair_upload",
        "idempotency_key": KEY,
        "image_pair_id": "abc",
        "run_id": None,
    },
    sort_keys=True,
    separators=(",", ":"),
)
DIGEST = hashlib.sha256(PAYLOAD.encode()).hexdigest()
VERIFIED = {
    "status": "acknowledged",
    "idempotency_key": KEY,
    "payload_sha256": DIGEST,
    "durable_commit_verified": True,
    "assets_checksum_verified": True,
    "image_pair_id": "abc",
}


def client_for(handler) -> SyncClient:
    return SyncClient(
        "http://127.0.0.1:9",
        device_id="dev_syn_01",
        device_token="token",
        transport=httpx.MockTransport(handler),
    )


def post(handler):
    client = client_for(handler)
    try:
        return client.post_sync(idempotency_key=KEY, payload=PAYLOAD, payload_sha256=DIGEST)
    finally:
        client.close()


def test_body_is_identical_on_every_retry_and_the_digest_covers_the_rest():
    first, second = sync_body(PAYLOAD, DIGEST), sync_body(PAYLOAD, DIGEST)
    assert first == second
    document = json.loads(first)
    assert document["payload_sha256"] == DIGEST
    assert document["run_id"] is None
    assert hashlib.sha256(canonical_payload(document).encode()).hexdigest() == DIGEST


def test_request_carries_device_headers_and_the_stored_body():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=VERIFIED)

    assert post(handler).outcome is Outcome.ACK
    (request,) = seen
    assert (request.method, request.url.path) == ("POST", "/v1/edge/sync")
    assert request.headers["X-Device-ID"] == "dev_syn_01"
    assert request.headers["X-Device-Token"] == "token"
    assert request.content == sync_body(PAYLOAD, DIGEST)


def test_replay_acknowledgement_is_an_ack():
    result = post(lambda r: httpx.Response(200, json=VERIFIED | {"status": "acknowledged_replay"}))
    assert (result.outcome, result.detail) == (Outcome.ACK, "acknowledged_replay")


@pytest.mark.parametrize(
    "body",
    [
        VERIFIED | {"durable_commit_verified": False},
        VERIFIED | {"assets_checksum_verified": None},
        {k: v for k, v in VERIFIED.items() if k != "durable_commit_verified"},
        VERIFIED | {"idempotency_key": "someone-else"},
        VERIFIED | {"payload_sha256": "9" * 64},
        VERIFIED | {"status": "queued"},
        ["not", "an", "object"],
    ],
)
def test_unverified_200_is_never_an_ack(body):
    result = post(lambda r: httpx.Response(200, json=body))
    assert result.outcome is Outcome.TRANSIENT
    assert result.detail.startswith("unverified 200")


def test_non_json_200_is_not_an_ack():
    assert post(lambda r: httpx.Response(200, text="OK")).outcome is Outcome.TRANSIENT


def test_409_is_a_conflict_with_the_server_body_kept():
    body = {"error": "idempotency_digest_conflict", "idempotency_key": KEY}
    result = post(lambda r: httpx.Response(409, json=body))
    assert result.outcome is Outcome.CONFLICT
    assert json.loads(result.body) == body


@pytest.mark.parametrize("status", [400, 422])
def test_validation_errors_are_rejected(status):
    result = post(lambda r: httpx.Response(status, json={"error": "invalid"}))
    assert (result.outcome, result.status_code) == (Outcome.REJECTED, status)
    assert result.body


@pytest.mark.parametrize("status", [401, 403])
def test_auth_failures_are_unauthorized_and_keep_no_body(status):
    result = post(lambda r: httpx.Response(status, json={"error": "device_unauthorized"}))
    assert (result.outcome, result.status_code, result.body) == (Outcome.UNAUTHORIZED, status, None)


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


def test_asset_upload_sends_raw_bytes_to_the_digest_path():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"stored": True})

    client = client_for(handler)
    result = client.upload_asset("a" * 64, b"pixels")
    client.close()
    assert result.outcome is Outcome.ACK
    assert seen[0].url.path == f"/v1/edge/assets/{'a' * 64}"
    assert seen[0].content == b"pixels"


def test_asset_409_is_rejected_not_a_conflict():
    client = client_for(lambda r: httpx.Response(409, json={"error": "conflict"}))
    result = client.upload_asset("a" * 64, b"pixels")
    client.close()
    assert (result.outcome, result.status_code) == (Outcome.REJECTED, 409)
    assert result.body


def test_only_network_and_timeout_failures_are_transport_failures():
    def drop(request):
        raise httpx.ConnectError("injected", request=request)

    assert post(drop).transport_failed is True
    assert post(lambda r: httpx.Response(503)).transport_failed is False
