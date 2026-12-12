"""Fake ``/v1/edge`` sync server: a test double of api-server BE-M4-02 (EDGE-M1-05 #8, #13).

Not the api-server: it mirrors the wire format of api-server ``5d3fe6b`` without its image
probing, QC or sample registry, and keeps its receipts in SQLite so a client process can be
killed and restarted against the same state. ``tests/test_api_server_sync.py`` runs the same
flows against a real api-server.

- ``PUT /v1/edge/assets/{sha256}?role=rgb|nir`` needs an ``image/*`` type (``415``) and
  recomputes the digest (``422``); ``201`` stores it, ``200`` if it was already stored.
- ``POST /v1/edge/sync`` (``capture_pair_upload`` only) checks the body's keys, recomputes the
  event digest, and checks that the payload's device is the caller (``403``) and its assets
  were uploaded (``422``). A new key gets a durable receipt and ``201 committed``; the same key
  and digest gets ``200 acknowledged_replay`` with the original receipt; the same key with
  another digest commits a quarantine row and gets ``409 idempotency_digest_conflict``.

Device auth follows the approved protocol (OD-17 (a), api-server#17): the token is bound to one
``X-Device-ID``, and a wrong token, a mismatched or missing ID, or a ``revoke()``d credential all
get the same ``401 device_unauthorized``.

Faults (``inject``) are consumed one per matching request. Network faults only exist on the
in-process ``transport()``; over a real socket ``slow_after_commit`` stands in for a timeout.

Run it for manual QA: ``python -m edge.sync.fake_server --db fake-sync.sqlite3 --port 8020``.
"""

import argparse
import hashlib
import json
import re
import sqlite3
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from urllib.parse import parse_qs

import anyio.to_thread
import httpx

from edge.sync.payload import EVENT_TYPE, event_digest

DIGEST = re.compile(r"[0-9a-f]{64}")
ASSET_PATH = re.compile(r"/v1/edge/assets/([^/]+)")
REQUEST_KEYS = {"event_type", "idempotency_key", "payload_sha256", "payload"}
PAYLOAD_KEYS = {
    "session_id", "sample_id", "device_id", "capture_source", "session_started_at",
    "image_pair_id", "frame_index", "captured_at", "pairing_method", "camera_telemetry",
    "rgb_sha256", "nir_sha256",
}  # fmt: skip
# Synthetic: the api-server's device-auth vector token (base64url of bytes 0..31).
DEFAULT_DEVICE_ID = "0b5e1c1a-5f6e-4c1d-9a51-5e7d3c9b2a10"
DEFAULT_TOKEN = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"

NETWORK_FAULTS = {
    "asset_drop",  # connection refused on the next asset PUT; nothing stored
    "sync_drop_before_commit",  # connection reset before the sync is processed
    "sync_timeout_after_commit",  # the receipt commits, then the client times out
}
HTTP_FAULTS = {
    "sync_server_error",  # 503 on the next sync; nothing committed
    "sync_unverified_ack",  # commits, then answers 200 without the verification flags
    "sync_slow_after_commit",  # commits, then sleeps (real-socket timeout)
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (sha256 TEXT PRIMARY KEY, size INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS receipts (
    idempotency_key TEXT PRIMARY KEY, payload_sha256 TEXT NOT NULL, image_pair_id TEXT NOT NULL,
    device_id TEXT NOT NULL, received_at REAL NOT NULL, receipt_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS quarantine (
    id INTEGER PRIMARY KEY AUTOINCREMENT, idempotency_key TEXT NOT NULL,
    expected_payload_sha256 TEXT NOT NULL, received_payload_sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, subject TEXT, status INTEGER);
"""


class FakeSyncServer:
    def __init__(
        self,
        db: str | Path = ":memory:",
        *,
        device_id: str = DEFAULT_DEVICE_ID,
        token: str = DEFAULT_TOKEN,
        slow_seconds: float = 2.0,
    ) -> None:
        self.device_id = device_id
        self.token = token
        self.revoked = False
        self.slow_seconds = slow_seconds
        self.offline = False  # every in-process request fails to connect
        self._slow = False
        self._faults: deque[str] = deque()
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(db), check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        self._db.close()

    def revoke(self) -> None:
        """Revoke the device credential: every later request gets ``401``."""
        self.revoked = True

    def inject(self, *faults: str) -> None:
        unknown = set(faults) - NETWORK_FAULTS - HTTP_FAULTS
        if unknown:
            raise ValueError(f"unknown faults {sorted(unknown)}")
        self._faults.extend(faults)

    # Inspection for tests and QA evidence.

    def receipts(self) -> list[tuple[str, str]]:
        rows = self._db.execute("SELECT idempotency_key, payload_sha256 FROM receipts ORDER BY 1")
        return rows.fetchall()

    def quarantined(self) -> list[tuple[str, str, str]]:
        return self._db.execute(
            "SELECT idempotency_key, expected_payload_sha256, received_payload_sha256"
            " FROM quarantine ORDER BY id"
        ).fetchall()

    def assets(self) -> set[str]:
        return {row[0] for row in self._db.execute("SELECT sha256 FROM assets")}

    def requests(self, kind: str | None = None) -> list[tuple[str, str | None, int | None]]:
        rows = self._db.execute("SELECT kind, subject, status FROM requests ORDER BY id")
        return [row for row in rows if kind is None or row[0] == kind]

    def seed_receipt(self, idempotency_key: str, payload_sha256: str) -> None:
        """Pretend another upload already claimed this key (to provoke a 409)."""
        with self._lock:
            self._db.execute(
                "INSERT INTO receipts VALUES (?, ?, 'seeded', 'seeded', ?, 'seeded')",
                (idempotency_key, payload_sha256, time.time()),
            )

    # Transports.

    def transport(self) -> httpx.MockTransport:
        """In-process transport with network faults, for ``SyncClient(transport=...)``."""

        def handler(request: httpx.Request) -> httpx.Response:
            kind = "sync" if request.url.path == "/v1/edge/sync" else "asset"
            if self.offline:
                raise httpx.ConnectError("fake server offline", request=request)
            if kind == "asset" and self._take("asset_drop"):
                raise httpx.ConnectError("injected asset_drop", request=request)
            if kind == "sync" and self._take("sync_drop_before_commit"):
                raise httpx.ReadError("injected sync_drop_before_commit", request=request)
            timeout_after = kind == "sync" and self._take("sync_timeout_after_commit")
            status, body = self.handle(
                request.method,
                request.url.path,
                request.headers,
                request.read(),
                request.url.query.decode(),
            )
            if timeout_after:
                raise httpx.ReadTimeout("injected sync_timeout_after_commit", request=request)
            return httpx.Response(status, json=body)

        return httpx.MockTransport(handler)

    def asgi(self):
        """ASGI app over a real socket (uvicorn), used by the process-kill tests."""

        async def app(scope, receive, send):
            if scope["type"] != "http":
                return
            body = b""
            while True:
                message = await receive()
                body += message.get("body", b"")
                if not message.get("more_body"):
                    break
            headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
            status, payload = await anyio.to_thread.run_sync(
                self.handle,
                scope["method"],
                scope["path"],
                httpx.Headers(headers),
                body,
                scope["query_string"].decode(),
            )
            data = json.dumps(payload).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            await send({"type": "http.response.body", "body": data})

        return app

    # Behavior.

    def handle(
        self, method: str, path: str, headers: httpx.Headers, body: bytes, query: str = ""
    ) -> tuple[int, dict]:
        with self._lock:
            self._slow = False
            result = self._route(method, path, headers, body, query)
            slow, self._slow = self._slow, False
        if slow:  # after the commit and outside the lock, like a server stalled mid-response
            time.sleep(self.slow_seconds)
        return result

    def _route(
        self, method: str, path: str, headers: httpx.Headers, body: bytes, query: str
    ) -> tuple[int, dict]:
        if (
            self.revoked
            or headers.get("x-device-token") != self.token
            or headers.get("x-device-id") != self.device_id
        ):
            return self._log("auth", None, 401, {"error": "device_unauthorized"})
        if method == "PUT" and (match := ASSET_PATH.fullmatch(path)):
            role = parse_qs(query).get("role", [""])[0]
            return self._put_asset(match.group(1), role, headers.get("content-type", ""), body)
        if method == "POST" and path == "/v1/edge/sync":
            return self._sync(headers["x-device-id"], body)
        return self._log("other", path, 404, {"error": "not_found"})

    def _put_asset(
        self, declared: str, role: str, content_type: str, body: bytes
    ) -> tuple[int, dict]:
        if not DIGEST.fullmatch(declared) or role not in ("rgb", "nir"):
            return self._log("asset", declared, 422, _error("validation_error"))
        if not content_type.startswith("image/"):
            return self._log("asset", declared, 415, _error("unsupported_media_type"))
        if hashlib.sha256(body).hexdigest() != declared:
            return self._log("asset", declared, 422, _error("hash_mismatch"))
        cursor = self._db.execute(
            "INSERT OR IGNORE INTO assets VALUES (?, ?)", (declared, len(body))
        )
        status = 201 if cursor.rowcount else 200
        return self._log("asset", declared, status, {"sha256": declared, "byte_size": len(body)})

    def _sync(self, device_id: str, raw: bytes) -> tuple[int, dict]:
        try:
            body = json.loads(raw)
        except ValueError:
            return self._log("sync", None, 422, _error("validation_error"))
        problem = _validate(body)
        if problem:
            key = body.get("idempotency_key") if isinstance(body, dict) else None
            return self._log("sync", key, 422, _error(problem))
        key, declared, payload = body["idempotency_key"], body["payload_sha256"], body["payload"]
        if event_digest(body["event_type"], payload) != declared:
            return self._log("sync", key, 422, _error("payload_digest_mismatch"))
        if payload["device_id"] != device_id:
            return self._log("sync", key, 403, _error("forbidden"))

        fault = self._take_any("sync_server_error", "sync_unverified_ack", "sync_slow_after_commit")
        if fault == "sync_server_error":
            return self._log("sync", key, 503, _error("injected_server_error"))

        existing = self._db.execute(
            "SELECT payload_sha256, receipt_id FROM receipts WHERE idempotency_key = ?", (key,)
        ).fetchone()
        if existing and existing[0] != declared:
            self._db.execute(
                "INSERT INTO quarantine (idempotency_key, expected_payload_sha256,"
                " received_payload_sha256) VALUES (?, ?, ?)",
                (key, existing[0], declared),
            )
            return self._log(
                "sync",
                key,
                409,
                _error(
                    "idempotency_digest_conflict",
                    idempotency_key=key,
                    expected_payload_sha256=existing[0],
                    received_payload_sha256=declared,
                    disposition="quarantined_for_operator_review",
                ),
            )
        receipt_id = existing[1] if existing else str(uuid.uuid4())
        if not existing:
            digests = [payload["rgb_sha256"], payload["nir_sha256"]]
            if any(d is not None and d not in self.assets() for d in digests):
                return self._log("sync", key, 422, _error("missing_dependency"))
            self._db.execute(
                "INSERT INTO receipts VALUES (?, ?, ?, ?, ?, ?)",
                (key, declared, payload["image_pair_id"], device_id, time.time(), receipt_id),
            )  # autocommit: the receipt is durable before the response is built

        verified = fault != "sync_unverified_ack"
        self._slow = fault == "sync_slow_after_commit"
        return self._log(
            "sync",
            key,
            200 if existing else 201,
            {
                "status": "acknowledged_replay" if existing else "committed",
                "receipt_id": receipt_id,
                "device_id": device_id,
                "idempotency_key": key,
                "payload_sha256": declared,
                "event_type": EVENT_TYPE,
                "image_pair_id": payload["image_pair_id"],
                "run_id": None,
                "durable_commit_verified": verified,
                "assets_checksum_verified": verified,
            },
        )

    def _log(self, kind: str, subject: str | None, status: int, body: dict) -> tuple[int, dict]:
        self._db.execute(
            "INSERT INTO requests (kind, subject, status) VALUES (?, ?, ?)",
            (kind, subject, status),
        )
        return status, body

    def _take(self, fault: str) -> bool:
        with self._lock:
            if self._faults and self._faults[0] == fault:
                self._faults.popleft()
                return True
            return False

    def _take_any(self, *faults: str) -> str | None:
        if self._faults and self._faults[0] in faults:
            return self._faults.popleft()
        return None


def _error(code: str, **details: object) -> dict:
    """api-server's ``ErrorEnvelope`` (without a request id)."""
    return {"error": code, "message": code, "request_id": None, "details": details}


def _has_float(value: object) -> bool:
    if isinstance(value, dict):
        return any(_has_float(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_float(v) for v in value)
    return isinstance(value, float)


def _validate(body: object) -> str:
    if not isinstance(body, dict) or set(body) != REQUEST_KEYS:
        return "validation_error"
    if body["event_type"] != EVENT_TYPE:
        return "unsupported_event_type"
    if not isinstance(body["idempotency_key"], str) or not 1 <= len(body["idempotency_key"]) <= 255:
        return "validation_error"
    if not isinstance(body["payload_sha256"], str) or not DIGEST.fullmatch(body["payload_sha256"]):
        return "validation_error"
    payload = body["payload"]
    if not isinstance(payload, dict) or set(payload) != PAYLOAD_KEYS or _has_float(payload):
        return "validation_error"
    if not isinstance(payload["rgb_sha256"], str) or not DIGEST.fullmatch(payload["rgb_sha256"]):
        return "validation_error"
    return ""


def main(argv: list[str] | None = None) -> int:
    import uvicorn

    parser = argparse.ArgumentParser(description="Fake /v1/edge sync server (test double)")
    parser.add_argument("--db", type=Path, required=True, help="SQLite file for receipts")
    parser.add_argument("--port", type=int, default=8020)
    parser.add_argument("--device-id", default=DEFAULT_DEVICE_ID)
    parser.add_argument("--token", default=DEFAULT_TOKEN)
    args = parser.parse_args(argv)
    server = FakeSyncServer(args.db, device_id=args.device_id, token=args.token)
    uvicorn.run(server.asgi(), host="127.0.0.1", port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
