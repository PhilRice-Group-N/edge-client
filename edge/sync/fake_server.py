"""Fake ``/v1/edge`` sync server: a test double of the documented behaviors (EDGE-M1-05 #8).

Not the api-server. It follows the contracts' edge sync replay and conflict example and the
WG-9 roadmap rows, and keeps its receipts in SQLite so a client process can be killed and
restarted against the same state.

- ``PUT /v1/edge/assets/{sha256}`` recomputes the digest; a mismatch is ``422``.
- ``POST /v1/edge/sync`` (``capture_pair_upload`` only) recomputes the canonical digest and
  checks the asset list and that each asset was uploaded (``422`` otherwise). A new key gets a
  durable receipt and ``200 acknowledged``; the same key and digest gets ``200
  acknowledged_replay`` with no new receipt; the same key with another digest commits a
  quarantine row and gets ``409 idempotency_digest_conflict``.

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
from collections import deque
from pathlib import Path

import anyio.to_thread
import httpx

from edge.sync.client import canonical_payload

DIGEST = re.compile(r"[0-9a-f]{64}")
ASSET_PATH = re.compile(r"/v1/edge/assets/([^/]+)")
ASSET_KINDS = ["rgb_original", "nir_original"]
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
    device_id TEXT NOT NULL, received_at REAL NOT NULL);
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
                "INSERT INTO receipts VALUES (?, ?, 'seeded', 'seeded', ?)",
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
                request.method, request.url.path, request.headers, request.read()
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
                self.handle, scope["method"], scope["path"], httpx.Headers(headers), body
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
        self, method: str, path: str, headers: httpx.Headers, body: bytes
    ) -> tuple[int, dict]:
        with self._lock:
            self._slow = False
            result = self._route(method, path, headers, body)
            slow, self._slow = self._slow, False
        if slow:  # after the commit and outside the lock, like a server stalled mid-response
            time.sleep(self.slow_seconds)
        return result

    def _route(
        self, method: str, path: str, headers: httpx.Headers, body: bytes
    ) -> tuple[int, dict]:
        if (
            self.revoked
            or headers.get("x-device-token") != self.token
            or headers.get("x-device-id") != self.device_id
        ):
            return self._log("auth", None, 401, {"error": "device_unauthorized"})
        if method == "PUT" and (match := ASSET_PATH.fullmatch(path)):
            return self._put_asset(match.group(1), body)
        if method == "POST" and path == "/v1/edge/sync":
            return self._sync(headers["x-device-id"], body)
        return self._log("other", path, 404, {"error": "not_found"})

    def _put_asset(self, declared: str, body: bytes) -> tuple[int, dict]:
        if not DIGEST.fullmatch(declared):
            return self._log("asset", declared, 422, {"error": "invalid_digest"})
        if hashlib.sha256(body).hexdigest() != declared:
            return self._log("asset", declared, 422, {"error": "asset_hash_mismatch"})
        self._db.execute("INSERT OR IGNORE INTO assets VALUES (?, ?)", (declared, len(body)))
        return self._log("asset", declared, 200, {"sha256": declared, "stored": True})

    def _sync(self, device_id: str, raw: bytes) -> tuple[int, dict]:
        try:
            body = json.loads(raw)
        except ValueError:
            return self._log("sync", None, 422, {"error": "invalid_json"})
        if not isinstance(body, dict):
            return self._log("sync", None, 422, {"error": "invalid_body"})
        key = body.get("idempotency_key")
        problem = _validate(body)
        if problem:
            return self._log("sync", key, 422, {"error": problem, "idempotency_key": key})
        declared = body["payload_sha256"]
        if hashlib.sha256(canonical_payload(body).encode()).hexdigest() != declared:
            return self._log("sync", key, 422, {"error": "payload_digest_mismatch"})

        fault = self._take_any("sync_server_error", "sync_unverified_ack", "sync_slow_after_commit")
        if fault == "sync_server_error":
            return self._log("sync", key, 503, {"error": "injected_server_error"})

        existing = self._db.execute(
            "SELECT payload_sha256 FROM receipts WHERE idempotency_key = ?", (key,)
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
                {
                    "error": "idempotency_digest_conflict",
                    "idempotency_key": key,
                    "expected_payload_sha256": existing[0],
                    "received_payload_sha256": declared,
                    "disposition": "quarantined_for_operator_review",
                },
            )
        if not existing:
            missing = [a["sha256"] for a in body["assets"] if a["sha256"] not in self.assets()]
            if missing:
                return self._log("sync", key, 422, {"error": "missing_asset", "assets": missing})
            self._db.execute(
                "INSERT INTO receipts VALUES (?, ?, ?, ?, ?)",
                (key, declared, body["image_pair_id"], device_id, time.time()),
            )  # autocommit: the receipt is durable before the response is built

        verified = fault != "sync_unverified_ack"
        self._slow = fault == "sync_slow_after_commit"
        return self._log(
            "sync",
            key,
            200,
            {
                "status": "acknowledged_replay" if existing else "acknowledged",
                "idempotency_key": key,
                "payload_sha256": declared,
                "durable_commit_verified": verified,
                "assets_checksum_verified": verified,
                "image_pair_id": body["image_pair_id"],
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


def _validate(body: dict) -> str:
    if body.get("event_type") != "capture_pair_upload":
        return "unsupported_event_type"
    if not isinstance(body.get("idempotency_key"), str) or not body["idempotency_key"]:
        return "missing_idempotency_key"
    if not isinstance(body.get("payload_sha256"), str) or not DIGEST.fullmatch(
        body["payload_sha256"]
    ):
        return "invalid_payload_sha256"
    if not isinstance(body.get("image_pair_id"), str):
        return "missing_image_pair_id"
    if body.get("run_id", "absent") is not None:
        return "run_id_must_be_null"
    assets = body.get("assets")
    if (
        not isinstance(assets, list)
        or not all(isinstance(a, dict) for a in assets)
        or [a.get("kind") for a in assets] != ASSET_KINDS
        or not all(
            isinstance(a.get("sha256"), str) and DIGEST.fullmatch(a["sha256"]) for a in assets
        )
    ):
        return "invalid_asset_list"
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
