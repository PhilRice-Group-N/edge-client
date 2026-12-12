"""HTTP client for api-server ``/v1/edge/assets`` and ``/v1/edge/sync`` (EDGE-M2-02 #13).

Aligned with api-server ``5d3fe6b`` (BE-M4-02); that contract is provisional, not frozen.

Every response is reduced to one ``Outcome``. Only a ``201`` (committed) or ``200``
(``acknowledged_replay``) whose receipt echoes this device, the entry's key, digest, pair and
event type, and states that the commit is durable and the asset checksums are verified, is an
``ACK``. Any other ``2xx`` is ``TRANSIENT``, so the entry is retried, never acknowledged early.
"""

from dataclasses import dataclass
from enum import StrEnum

import httpx

from edge.sync.payload import EVENT_TYPE

ASSETS_PATH = "/v1/edge/assets/{sha256}"
SYNC_PATH = "/v1/edge/sync"
ACK_STATUSES = ("committed", "acknowledged_replay")
REJECTED_STATUSES = (400, 403, 413, 415, 422)  # 403 is per entry: device auth only ever sends 401
MAX_SAVED_BODY = 4096
MAGIC = (  # the server sniffs the image and needs a matching Content-Type
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"II*\x00", "image/tiff"),
    (b"MM\x00*", "image/tiff"),
)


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


def media_type(data: bytes) -> str:
    """The image type the server will sniff; anything else is refused there with ``415``."""
    if data.lstrip().startswith((b"<svg", b"<?xml")):  # synthetic placeholders; api-server: 415
        return "image/svg+xml"
    kinds = (kind for magic, kind in MAGIC if data.startswith(magic))
    return next(kinds, "application/octet-stream")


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
        self.device_id = device_id
        self._http = httpx.Client(
            base_url=base_url,
            headers={"X-Device-ID": device_id, "X-Device-Token": device_token},
            timeout=httpx.Timeout(timeout, connect=min(timeout, 5.0)),
            transport=transport,
            follow_redirects=False,  # a redirect could carry the device token elsewhere
        )

    def close(self) -> None:
        self._http.close()

    def upload_asset(self, sha256: str, data: bytes, role: str) -> Result:
        """PUT one original as ``rgb`` or ``nir``. Idempotent by digest: a retry may resend it."""
        response = self._send(
            "PUT",
            ASSETS_PATH.format(sha256=sha256),
            params={"role": role},
            content=data,
            headers={"Content-Type": media_type(data)},
        )
        if isinstance(response, Result):
            return response
        if response.status_code in (200, 201):
            return Result(Outcome.ACK, f"asset {sha256} stored", True, response.status_code)
        if response.status_code == 409:  # assets are idempotent by digest: a 409 is invalid
            body = response.text[:MAX_SAVED_BODY]
            return Result(Outcome.REJECTED, f"asset {sha256}: HTTP 409 rejected", True, 409, body)
        return _failure(response, f"asset {sha256}")

    def post_sync(
        self, *, body: str, idempotency_key: str, payload_sha256: str, image_pair_id: str
    ) -> Result:
        """POST the stored body unchanged, so every retry sends identical bytes."""
        response = self._send(
            "POST", SYNC_PATH, content=body.encode(), headers={"Content-Type": "application/json"}
        )
        if isinstance(response, Result):
            return response
        code = response.status_code
        if code not in (200, 201):
            return _failure(response, "sync")
        expected = {
            "device_id": self.device_id,
            "idempotency_key": idempotency_key,
            "payload_sha256": payload_sha256,
            "image_pair_id": image_pair_id,
            "event_type": EVENT_TYPE,
        }
        problem = _ack_problem(response, expected)
        if problem:
            return Result(Outcome.TRANSIENT, f"unverified {code}: {problem}", True, code)
        return Result(Outcome.ACK, response.json()["status"], True, code)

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
    if code in REJECTED_STATUSES:
        return Result(Outcome.REJECTED, f"{what}: HTTP {code} rejected", True, code, body)
    if code == 401:  # the body is not kept: it is about the credential, not the entry
        return Result(Outcome.UNAUTHORIZED, f"{what}: HTTP {code} device unauthorized", True, code)
    return Result(Outcome.TRANSIENT, f"{what}: HTTP {code}", True, code)


def _ack_problem(response: httpx.Response, expected: dict[str, str]) -> str:
    try:
        body = response.json()
    except ValueError:
        return "body is not JSON"
    if not isinstance(body, dict):
        return "body is not an object"
    if body.get("status") not in ACK_STATUSES:
        return f"status {body.get('status')!r}"
    for field, value in expected.items():
        # The server returns UUIDs in lowercase; the device id may have been enrolled otherwise.
        if str(body.get(field)).lower() != value.lower():
            return f"{field} not echoed"
    if body.get("durable_commit_verified") is not True:
        return "durable commit not verified"
    if body.get("assets_checksum_verified") is not True:
        return "asset checksums not verified"
    return ""
