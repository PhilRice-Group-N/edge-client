"""Atomic pair plus restart-safe outbox persistence operations."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from edge.storage.blob_store import BlobStore
from edge.storage.digests import canonical_sync_envelope, sync_payload_sha256
from edge.storage.models import CaptureSession, ImagePair, SyncOutbox

CAPTURE_SOURCES = frozenset({"dataset_replay", "legacy_rpi_noir", "pi5_conveyor_v2"})


def _as_utc(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return value.astimezone(UTC)


class CaptureRepository:
    def __init__(self, session: Session, blob_store: BlobStore) -> None:
        self.session = session
        self.blob_store = blob_store

    def create_session(
        self,
        capture_source: str,
        *,
        device_id: str | None = None,
        sample_id: str | None = None,
        cultivar_id: str | None = None,
        started_at: datetime | None = None,
        metadata: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> CaptureSession:
        if capture_source not in CAPTURE_SOURCES:
            raise ValueError(f"unsupported capture_source: {capture_source}")
        started_at = _as_utc(started_at, "started_at") if started_at else datetime.now(UTC)
        capture = CaptureSession(
            id=session_id or str(uuid4()),
            capture_source=capture_source,
            device_id=device_id,
            sample_id=sample_id,
            cultivar_id=cultivar_id,
            started_at=started_at,
            metadata_json=json.dumps(metadata, ensure_ascii=False, sort_keys=True)
            if metadata is not None
            else None,
        )
        self.session.add(capture)
        return capture

    def persist_pair(
        self,
        capture_session_id: str,
        rgb: bytes,
        nir: bytes,
        *,
        exposure: int,
        gain: int,
        illumination_state: str,
        qc_status: str,
        qc_flags: list[str],
        captured_at: datetime | None = None,
        metadata: dict[str, Any] | None = None,
        pair_id: str | None = None,
        before_commit: Callable[[], None] | None = None,
        after_commit: Callable[[], None] | None = None,
    ) -> ImagePair:
        if (
            isinstance(exposure, bool)
            or not isinstance(exposure, int)
            or isinstance(gain, bool)
            or not isinstance(gain, int)
            or exposure < 0
            or gain < 0
        ):
            raise ValueError("exposure and gain must be nonnegative integers")
        if not illumination_state or not qc_status:
            raise ValueError("illumination_state and qc_status are required")
        if any(not isinstance(flag, str) for flag in qc_flags):
            raise TypeError("qc_flags must contain strings")

        capture = self.session.get(CaptureSession, capture_session_id)
        if capture is None:
            raise ValueError(f"capture session not found: {capture_session_id}")

        captured_at = _as_utc(captured_at, "captured_at") if captured_at else datetime.now(UTC)
        rgb_digest = self.blob_store.digest(rgb)
        nir_digest = self.blob_store.digest(nir)
        pair = ImagePair(
            id=pair_id or str(uuid4()),
            session_id=capture_session_id,
            rgb_sha256=rgb_digest,
            nir_sha256=nir_digest,
            exposure=exposure,
            gain=gain,
            illumination_state=illumination_state,
            captured_at=captured_at,
            qc_status=qc_status,
            qc_flags_json=json.dumps(qc_flags, ensure_ascii=False, separators=(",", ":")),
            metadata_json=json.dumps(metadata, ensure_ascii=False, sort_keys=True)
            if metadata is not None
            else None,
            capture_session=capture,
        )
        envelope = {
            "event_type": "capture_pair_upload",
            "payload": {
                "capture_source": capture.capture_source,
                "captured_at": captured_at.isoformat(),
                "device_id": capture.device_id,
                "sample_id": capture.sample_id,
                "cultivar_id": capture.cultivar_id,
                "exposure": exposure,
                "gain": gain,
                "illumination_state": illumination_state,
                "qc_status": qc_status,
                "qc_flags": qc_flags,
                "metadata": metadata or {},
            },
            "assets": [
                {"role": "rgb", "sha256": rgb_digest},
                {"role": "nir", "sha256": nir_digest},
            ],
            "image_pair_id": pair.id,
            "run_id": None,
        }
        payload_json = canonical_sync_envelope(envelope)
        # Validate the entire envelope before durable blob I/O. The blob store
        # is still written and synced before this transaction can commit.
        if self.blob_store.put(rgb) != rgb_digest or self.blob_store.put(nir) != nir_digest:
            raise RuntimeError("blob store returned a digest different from the content digest")
        outbox = SyncOutbox(
            id=str(uuid4()),
            idempotency_key=str(uuid4()),
            payload_sha256=sync_payload_sha256(envelope),
            payload_json=payload_json,
            image_pair=pair,
            status="pending",
            retry_count=0,
            next_attempt_at=datetime.now(UTC),
        )
        try:
            self.session.add_all([pair, outbox])
            self.session.flush()
            if before_commit is not None:
                before_commit()
            # This commits pending session creation too, so the normal
            # create_session() -> persist_pair() sequence shares one transaction.
            self.session.commit()
        except BaseException:
            self.session.rollback()
            raise
        if after_commit is not None:
            after_commit()
        return pair


class OutboxRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def pending(self, limit: int = 100, *, now: datetime | None = None) -> list[SyncOutbox]:
        if limit < 1:
            raise ValueError("limit must be positive")
        due_time = _as_utc(now, "now") if now else datetime.now(UTC)
        statement = (
            select(SyncOutbox)
            .where(SyncOutbox.status == "pending", SyncOutbox.next_attempt_at <= due_time)
            .order_by(SyncOutbox.next_attempt_at, SyncOutbox.created_at, SyncOutbox.id)
            .limit(limit)
        )
        return list(self.session.scalars(statement))

    def defer_retry(
        self, entry: SyncOutbox, next_attempt_at: datetime, *, error: str | None = None
    ) -> None:
        next_attempt_at = _as_utc(next_attempt_at, "next_attempt_at")
        # Use a database-side increment so concurrent workers cannot both
        # overwrite the retry count from the same stale ORM snapshot.
        result = self.session.execute(
            update(SyncOutbox)
            .where(SyncOutbox.id == entry.id, SyncOutbox.status == "pending")
            .values(
                retry_count=SyncOutbox.retry_count + 1,
                next_attempt_at=next_attempt_at,
                last_error=error,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            self.session.rollback()
            raise ValueError("only pending outbox entries can be retried")
        self.session.commit()
        self.session.expire(entry)

    def mark_acknowledged_after_verified_commit(
        self, entry: SyncOutbox, *, acknowledged_at: datetime | None = None
    ) -> None:
        acknowledged_at = (
            _as_utc(acknowledged_at, "acknowledged_at") if acknowledged_at else datetime.now(UTC)
        )
        self._transition_pending(
            entry,
            status="acknowledged",
            acknowledged_at=acknowledged_at,
            last_error=None,
        )

    def quarantine_conflict(self, entry: SyncOutbox, *, reason: str) -> None:
        self._transition_pending(entry, status="quarantined_conflict", last_error=reason)

    def _transition_pending(self, entry: SyncOutbox, **values: Any) -> None:
        result = self.session.execute(
            update(SyncOutbox)
            .where(SyncOutbox.id == entry.id, SyncOutbox.status == "pending")
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            self.session.rollback()
            raise ValueError("only pending outbox entries can transition")
        self.session.commit()
        self.session.expire(entry)
