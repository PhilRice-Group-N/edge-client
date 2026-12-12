"""HTTP client for ``/v1/edge/sync`` and ``/v1/edge/assets`` (EDGE-M1-05 #8).

Built against the documented contract and the fake server, not a frozen api-server OpenAPI. The
asset route comes from the backend roadmap (WG-9) and the response envelopes are illustrative;
EDGE-M2-02 #13 aligns both with the real server.

Every response is reduced to one ``Outcome``. Only a ``200`` that echoes the entry's key and
digest and states that the commit is durable and the asset checksums are verified is an ``ACK``.
A ``200`` without that proof is ``TRANSIENT``, so the entry is retried, never acknowledged early.
"""

import json
from dataclasses import dataclass
from enum import StrEnum

import httpx

ASSETS_PATH = "/v1/edge/assets/{sha256}"
SYNC_PATH = "/v1/edge/sync"
ACK_STATUSES = ("acknowledged", "acknowledged_replay")
MAX_SAVED_BODY = 4096


class Outcome(StrEnum):
    ACK = "ack"  # durable server commit verified
    CONFLICT = "conflict"  # 409: same key, different digest; quarantine and stop
    REJECTED = "rejected"  # 400/422: the request is invalid; retrying cannot help
    UNAUTHORIZED = "unauthorized"  # 401/403: credential revoked, expired or wrong; pause sync
    TRANSIENT = "transient"  # anything else: retry with the same key and digest


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    detail: str
    reached_server: bool  # False when the network failed before any HTTP response
    status_code: int | None = None
    body: str | None = None  # the server's 409/422 body, truncated, for operator review
    transport_failed: bool = False  # timeout or network error: the server may be unreachable


def sync_body(payload: str, payload_sha256: str) -> bytes:
    """The request body: the stored canonical payload plus the digest that covers it.

    The output depends only on the stored row, so every retry sends identical bytes.
    """
    document = json.loads(payload)
    document["payload_sha256"] = payload_sha256
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode()


def canonical_payload(document: dict) -> str:
    """What ``payload_sha256`` covers: the body without the digest, sorted and compact."""
    unsigned = {key: value for key, value in document.items() if key != "payload_sha256"}
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":"))


class SyncClient:
    def __init__(
        self,
        base_url: str,
        *,
        device_id: str,
        device_token: str,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url,
            headers={"X-Device-ID": device_id, "X-Device-Token": device_token},
            timeout=httpx.Timeout(timeout, connect=min(timeout, 5.0)),
            transport=transport,
            follow_redirects=False,  # a redirect could carry the device token elsewhere
        )

    def close(self) -> None:
        self._http.close()

    def upload_asset(self, sha256: str, data: bytes) -> Result:
        """PUT one original. Idempotent by digest, so a retry may resend it safely."""
        response = self._send(
            "PUT",
            ASSETS_PATH.format(sha256=sha256),
            content=data,
            headers={"Content-Type": "application/octet-stream"},
        )
        if isinstance(response, Result):
            return response
        if response.status_code in (200, 201, 204):
            return Result(Outcome.ACK, f"asset {sha256} stored", True, response.status_code)
        if response.status_code == 409:  # assets are idempotent by digest: a 409 is invalid
            body = response.text[:MAX_SAVED_BODY]
            return Result(Outcome.REJECTED, f"asset {sha256}: HTTP 409 rejected", True, 409, body)
        return _failure(response, f"asset {sha256}")

    def post_sync(self, *, idempotency_key: str, payload: str, payload_sha256: str) -> Result:
        response = self._send(
            "POST",
            SYNC_PATH,
            content=sync_body(payload, payload_sha256),
            headers={"Content-Type": "application/json"},
        )
        if isinstance(response, Result):
            return response
        if response.status_code != 200:
            return _failure(response, "sync")
        problem = _ack_problem(response, idempotency_key, payload_sha256)
        if problem:
            return Result(Outcome.TRANSIENT, f"unverified 200: {problem}", True, 200)
        return Result(Outcome.ACK, response.json()["status"], True, 200)

    def _send(self, method: str, path: str, **kwargs) -> httpx.Response | Result:
        try:
            return self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            # The server may have committed before the timeout; the retry's replay settles it.
            detail = f"timeout: {type(exc).__name__}"
            return Result(Outcome.TRANSIENT, detail, False, transport_failed=True)
        except httpx.TransportError as exc:
            detail = f"network: {type(exc).__name__}"
            return Result(Outcome.TRANSIENT, detail, False, transport_failed=True)


def _failure(response: httpx.Response, what: str) -> Result:
    code = response.status_code
    body = response.text[:MAX_SAVED_BODY]
    if code == 409:
        return Result(Outcome.CONFLICT, f"{what}: HTTP 409 conflict", True, code, body)
    if code in (400, 422):
        return Result(Outcome.REJECTED, f"{what}: HTTP {code} rejected", True, code, body)
    if code in (401, 403):  # the body is not kept: it is about the credential, not the entry
        return Result(Outcome.UNAUTHORIZED, f"{what}: HTTP {code} device unauthorized", True, code)
    return Result(Outcome.TRANSIENT, f"{what}: HTTP {code}", True, code)


def _ack_problem(response: httpx.Response, idempotency_key: str, payload_sha256: str) -> str:
    try:
        body = response.json()
    except ValueError:
        return "body is not JSON"
    if not isinstance(body, dict):
        return "body is not an object"
    if body.get("status") not in ACK_STATUSES:
        return f"status {body.get('status')!r}"
    if body.get("idempotency_key") != idempotency_key:
        return "idempotency_key not echoed"
    if body.get("payload_sha256") != payload_sha256:
        return "payload_sha256 not echoed"
    if body.get("durable_commit_verified") is not True:
        return "durable commit not verified"
    if body.get("assets_checksum_verified") is not True:
        return "asset checksums not verified"
    return ""
