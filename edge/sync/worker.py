"""Restart-safe SYNC_OUTBOX worker (EDGE-M1-05 #8, ADR-2).

One entry per step, oldest due first:

1. Commit the attempt (``retry_count + 1``, ``last_attempt_at`` and the next backoff in
   ``next_attempt_at``) *before* any network I/O. A kill mid-request leaves the row ``pending``
   and already backed off, so a crash loop cannot hammer the server. The first claim also
   builds and stores the request body (``edge.sync.payload``) in that commit; a pair that
   cannot be mapped (no sample) becomes ``failed`` there, before anything is sent.
2. Re-verify both originals against their digests, upload them, then ``POST /v1/edge/sync``
   with the stored payload, unchanged, so every retry reuses the same key and digest.
3. Commit the outcome: ``acknowledged`` only on a verified ``201``/``200`` receipt;
   ``quarantined_conflict`` on ``409`` and ``failed`` on ``400``/``403``/``413``/``415``/``422``
   (both halt retries and keep the server's body); anything else leaves the row ``pending``
   with ``last_error``.

A ``401`` (revoked, expired or wrong credential, EDGE-M2-01 #12) leaves the row
``pending`` like a transient failure and pauses the worker: it claims nothing more until the
device is enrolled again and the service restarts, so no attempt is spent on a dead credential.

There is no recovery step at startup: a kill after the server committed but before step 3
is resolved by the next attempt, which the server answers with ``acknowledged_replay``. Local
data is never deleted here. Run one worker per data directory.
"""

import hashlib
import logging
import random
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

from edge.storage.blobs import BlobStore
from edge.storage.models import CaptureSession, ImagePair, SyncOutbox
from edge.sync.client import Outcome, Result, SyncClient
from edge.sync.payload import capture_pair_payload, request_body

logger = logging.getLogger(__name__)

Connection = Literal["unknown", "online", "offline"]


@dataclass(frozen=True)
class Backoff:
    """Exponential backoff with "equal jitter": the delay is in ``[ceiling/2, ceiling]``.

    Half the window is fixed so the wait still grows after a run of unlucky draws, and the
    random half spreads devices that reconnect at the same moment.
    """

    base_seconds: float = 2.0
    cap_seconds: float = 300.0

    def delay(self, attempt: int, rng: random.Random) -> float:
        # Clamp the exponent: 2**1024 overflows a float, and any cap is reached long before 2**64.
        exponent = min(max(attempt - 1, 0), 64)
        ceiling = min(self.cap_seconds, self.base_seconds * 2.0**exponent)
        return ceiling / 2 + rng.uniform(0, ceiling / 2)


@dataclass(frozen=True)
class _Claim:
    id: object
    idempotency_key: str
    body: str
    payload_sha256: str
    image_pair_id: str
    assets: tuple[tuple[str, str], ...]  # (role, sha256)
    attempt: int  # retry_count after this claim


class OutboxWorker:
    def __init__(
        self,
        engine: Engine,
        blobs: BlobStore,
        client: SyncClient,
        *,
        backoff: Backoff | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        rng: random.Random | None = None,
        idle_seconds: float = 30.0,
        hybrid_model_artifact_id: str | None = None,
    ) -> None:
        self.engine = engine
        self.blobs = blobs
        self.client = client
        self.backoff = backoff or Backoff()
        self.clock = clock
        self.rng = rng or random.Random()
        self.idle_seconds = idle_seconds
        self.hybrid_model_artifact_id = hybrid_model_artifact_id
        self.connection: Connection = "unknown"
        self.last_error: str | None = None
        self.unauthorized = False  # paused until re-enrollment and restart
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # Thread lifecycle.

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("worker already started")
        self._thread = threading.Thread(target=self._loop, name="sync-outbox", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """Stop after the current step. A step cut short by exit is safe, as after a kill."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def wake(self) -> None:
        """Look for due entries now, e.g. after the operator submits a session."""
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            if self.unauthorized:  # paused rows stay due: polling for them would spin
                self._stop.wait()
                break
            try:
                if self.run_once():
                    continue
                wait = self._idle_wait()
            except Exception:  # keep the worker alive (e.g. "database is locked"); rows stay put
                logger.exception("sync outbox step failed")
                self._stop.wait(self.backoff.base_seconds)
                continue
            self._wake.wait(wait)
            self._wake.clear()

    def _idle_wait(self) -> float:
        with Session(self.engine) as db:
            due = db.scalar(
                select(func.min(SyncOutbox.next_attempt_at)).where(
                    SyncOutbox.status == "pending", SyncOutbox.next_attempt_at.is_not(None)
                )
            )
        if due is None:
            return self.idle_seconds
        return min(max((due - self.clock()).total_seconds(), 0.0), self.idle_seconds)

    # One step.

    def run_once(self) -> bool:
        """Process the oldest due entry. Return False when nothing is due or sync is paused."""
        if self.unauthorized:
            return False
        claim = self._claim()
        if claim is None:
            return False
        result = self._upload(claim)
        self._record(claim, result)
        if result.outcome is Outcome.ACK and self.hybrid_model_artifact_id:
            self._enqueue_hybrid(claim.image_pair_id)
        return True

    def _enqueue_hybrid(self, image_pair_id: str) -> None:
        assert self.hybrid_model_artifact_id is not None
        key = f"hybrid:{image_pair_id}:{self.hybrid_model_artifact_id}"
        try:
            receipt = self.client.enqueue_run(
                image_pair_id=image_pair_id,
                model_artifact_id=self.hybrid_model_artifact_id,
                idempotency_key=key,
            )
            logger.info(
                "hybrid run enqueued: run_id=%s job_id=%s pair_id=%s model=%s",
                receipt.get("run_id"),
                receipt.get("job_id"),
                image_pair_id,
                self.hybrid_model_artifact_id,
            )
        except Exception:
            logger.warning("hybrid run enqueue failed for pair %s", image_pair_id, exc_info=True)

    def _claim(self) -> _Claim | None:
        now = self.clock()
        with Session(self.engine) as db:
            while True:
                row = db.scalars(
                    select(SyncOutbox)
                    .where(
                        SyncOutbox.status == "pending",
                        SyncOutbox.next_attempt_at.is_not(None),
                        SyncOutbox.next_attempt_at <= now,
                    )
                    .order_by(SyncOutbox.next_attempt_at, SyncOutbox.created_at)
                    .limit(1)
                ).first()
                if row is None:
                    return None
                pair = db.get_one(ImagePair, row.image_pair_id)
                if row.payload is None:  # first claim: fix the body before any byte is sent
                    session = db.get_one(CaptureSession, pair.session_id)
                    try:
                        payload = capture_pair_payload(session, pair, self.client.device_id)
                    except ValueError as exc:
                        row.status, row.last_error = "failed", f"cannot build payload: {exc}"
                        db.commit()
                        logger.warning("sync %s failed: %s", row.idempotency_key, row.last_error)
                        continue
                    row.payload, row.payload_sha256 = request_body(row.idempotency_key, payload)
                break
            row.retry_count += 1
            row.last_attempt_at = now
            delay = self.backoff.delay(row.retry_count, self.rng)
            row.next_attempt_at = now + timedelta(seconds=delay)
            claim = _Claim(
                row.id,
                row.idempotency_key,
                row.payload,
                row.payload_sha256,
                str(pair.id),
                (("rgb", pair.rgb_sha256), ("nir", pair.nir_sha256)),
                row.retry_count,
            )
            db.commit()  # the attempt is durable before any byte leaves the device
        logger.info("sync attempt for %s", claim.idempotency_key)
        return claim

    def _upload(self, claim: _Claim) -> Result:
        for role, digest in claim.assets:
            try:
                data = self.blobs.path(digest).read_bytes()
            except FileNotFoundError:
                return Result(Outcome.REJECTED, f"local blob {digest} is missing", False)
            except OSError as exc:  # e.g. a scanner briefly locking the file: retry later
                return Result(Outcome.TRANSIENT, f"local blob {digest} unreadable: {exc}", False)
            if hashlib.sha256(data).hexdigest() != digest:
                return Result(Outcome.REJECTED, f"local blob {digest} fails its digest", False)
            result = self.client.upload_asset(digest, data, role)
            if result.outcome is not Outcome.ACK:
                return result
        return self.client.post_sync(
            body=claim.body,
            idempotency_key=claim.idempotency_key,
            payload_sha256=claim.payload_sha256,
            image_pair_id=claim.image_pair_id,
        )

    def _record(self, claim: _Claim, result: Result) -> None:
        now = self.clock()
        if result.reached_server:
            self.connection = "online"
        elif result.transport_failed:
            self.connection = "offline"
        values: dict = {"last_error": None if result.outcome is Outcome.ACK else result.detail}
        if result.outcome in (Outcome.TRANSIENT, Outcome.UNAUTHORIZED):
            # The claim's backoff started before the I/O; a 30 s timeout can outlast it. Count the
            # wait from now so a retry is never immediate and keeps its jitter.
            delay = self.backoff.delay(claim.attempt, self.rng)
            values["next_attempt_at"] = now + timedelta(seconds=delay)
        elif result.outcome is Outcome.ACK:
            values |= {"status": "acknowledged", "acknowledged_at": now}
        elif result.outcome is Outcome.CONFLICT:
            values |= {"status": "quarantined_conflict", "server_response": result.body}
        elif result.outcome is Outcome.REJECTED:
            values |= {"status": "failed", "server_response": result.body}
        self.last_error = values["last_error"]
        if result.outcome is Outcome.UNAUTHORIZED:
            self.unauthorized = True
        with Session(self.engine) as db:
            db.execute(
                update(SyncOutbox)
                .where(SyncOutbox.id == claim.id, SyncOutbox.status == "pending")
                .values(**values)
            )
            db.commit()
        log = logger.info if result.outcome is Outcome.ACK else logger.warning
        log("sync %s: %s (%s)", claim.idempotency_key, result.outcome, result.detail)
